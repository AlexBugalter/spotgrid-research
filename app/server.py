"""Local-only research UI. Start with python -m app.server."""
import argparse
import hashlib
import json
import mimetypes
import socket
import threading
import traceback
import uuid
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from decimal import Decimal, InvalidOperation

from . import analytics, evidence, market, research, symbols, reporting, cleanup
from .service_lock import ServiceLock
from .compute_registry import Registry

STATIC=Path(__file__).parent/'static'
STORE=market.Store()
RESEARCH=research.Research(STORE)
COMPUTE_REGISTRY=Registry()
JOBS={}
JOB_LOCK=threading.Lock()
PROFILES=evidence.profiles()+symbols.saved_profiles()
if not any(profile.get('venue')=='binance' for profile in PROFILES):
    PROFILES.append(symbols.new_profile('binance',dict(symbol='BTCUSDT',base_asset='BTC',quote_asset='USDT')))
PAIR_LOCK=threading.Lock()
ORDER_CACHE={p['id']:evidence.orders(p) for p in PROFILES}
INTERVALS={'1s':1,'1m':60,'5m':300,'15m':900,'30m':1800,'1h':3600,'4h':14400,'1d':86400}


def history_refresh_window(venue,symbol,now=None):
    market.validate(venue,symbol)
    now=now or market.utc_now()
    end=int(now.timestamp()//60*60)
    coverage=next((c for c in STORE.catalog() if c['venue']==venue and c['symbol']==symbol and c['seconds']==60),None)
    start=max(0,end-86400) if coverage is None else max(coverage['start'],coverage['end']-3*86400)
    gap=STORE.first_gap(venue,symbol,60) if coverage else None
    if gap is not None:
        start=min(start,gap)
    # Existing downloads are capped at one year. Keep refresh bounded to the
    # same window while reporting when an older hole cannot be repaired here.
    earliest=max(0,end-366*86400)
    historical_gap_outside_window=gap is not None and gap<earliest
    start=max(start,earliest)
    return start,end,historical_gap_outside_window


def queue_history_download(venue,symbol,start,end,refresh=False):
    market.validate(venue,symbol)
    if not 0<end-start<=366*86400:
        raise ValueError('Одна загрузка: до года. Несколько загрузок накапливают историю.')
    with JOB_LOCK:
        if any(j['status']=='running' for j in JOBS.values()):
            raise ValueError('Загрузка уже выполняется')
        jid=uuid.uuid4().hex
        label='Обновление хвоста' if refresh else 'Загрузка истории'
        interval=f"{datetime.fromtimestamp(start,timezone.utc).strftime('%Y-%m-%d %H:%M')} — {datetime.fromtimestamp(end,timezone.utc).strftime('%Y-%m-%d %H:%M')} UTC"
        JOBS[jid]={'id':jid,'status':'running','message':f'{label} · {interval} · подготовка','venue':venue,'symbol':symbol,
                   'start':start,'end':end,'refresh':refresh}
    def run():
        def progress(message):
            with JOB_LOCK:
                JOBS[jid]['message']=message
        try:
            result=market.download(STORE,venue,symbol,start,end,progress)
            with JOB_LOCK:
                label='Обновлено' if refresh else 'Добавлено'
                JOBS[jid].update(status='partial' if result['warnings'] else 'done',result=result,
                                 message=f"{label} {result['added']} свечей · {interval}")
        except Exception as exc:
            with JOB_LOCK:
                JOBS[jid].update(status='error',message=str(exc))
    threading.Thread(target=run,daemon=True).start()
    return {'id':jid,'start':start,'end':end,'refresh':refresh}


class LocalHTTPServer(ThreadingHTTPServer):
    # Windows SO_REUSEADDR can let two servers bind the same listening port.
    allow_reuse_address=not hasattr(socket,'SO_EXCLUSIVEADDRUSE')

    def server_bind(self):
        if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
        super().server_bind()


def fee_rate(value):
    try:
        rate=Decimal(str(value))/100
    except InvalidOperation as exc:
        raise ValueError('Комиссия должна быть числом от 0 до 5% (не включая 5%)') from exc
    if not rate.is_finite() or not Decimal(0)<=rate<Decimal('.05'):
        raise ValueError('Комиссия должна быть числом от 0 до 5% (не включая 5%)')
    return rate


def select(query):
    pid=query.get('strategy',[PROFILES[0]['id']])[0]
    p=next((p for p in PROFILES if p['id']==pid),None)
    if p is None:
        raise ValueError('Неизвестная стратегия')
    start=market.timestamp(query.get('start',['2026-09-22'])[0])
    end=market.timestamp(query.get('end',['2026-10-21'])[0])
    if end<=start:
        raise ValueError('Конец диапазона должен быть позже начала')
    return p,start,end


def view(query):
    p,start,end=select(query)
    window_start = market.timestamp(query['window_start'][0]) if 'window_start' in query else None
    window_end = market.timestamp(query['window_end'][0]) if 'window_end' in query else None
    left,right=analytics.chart_window(start,end,window_start,window_end)
    fee=query.get('fee',['0.1'])[0]
    rate=fee_rate(fee)
    interval=query.get('interval',['15m'])[0]
    seconds=INTERVALS.get(interval)
    if seconds is None:
        raise ValueError('Неизвестный период свечей')
    available=[c for c in STORE.catalog() if c['venue']==p['venue'] and c['symbol']==p['symbol'] and c['seconds']<=seconds]
    base=min((c['seconds'] for c in available),default=60)
    bars=STORE.load(p['venue'],p['symbol'],left,right,base,max_rows=None)
    display,display_seconds=analytics.chart_candles(bars,seconds)
    all_orders=ORDER_CACHE[p['id']]
    fills=[r for r in all_orders if float(r['quantity'])>0]
    events=[r for r in all_orders if left<=r['t']<right]
    equity=[]
    if p['start_utc'] is not None and display:
        equity_bars=[b for b in display if b['t']+b['seconds']<=p['export_end_utc']]
        equity=analytics.equity(equity_bars,fills,p['investment'],rate,p['start_utc'])
    equity_note=('Для этой пары нет эталонных исполнений. Для моделирования задайте параметры и нажмите «Рассчитать».'
                 if p.get('custom') else
                 'Для эквити Bybit нужна история исполнений: на скриншоте есть только контрольный баланс.'
                 if p['venue']=='bybit' else
                 'Оценка по исполненным ордерам CSV, комиссия '+fee+'%. Переводы и возвраты не учтены; до времени экспорта. '+p['identity'])
    return dict(profile=p,candles=display,orders=events,equity=equity,base_seconds=base,
                display_seconds=display_seconds,requested_seconds=seconds,aggregated=display_seconds>seconds,
                source=f"{p['venue'].capitalize()} Spot · локальный архив",clipped=False,
                start=start,end=end,window_start=left,window_end=right,interval=interval,
                catalog=STORE.catalog(),first_price=bars[0]['open'] if bars else None,
                equity_note=equity_note,
                empty='Импортируйте котировки выбранной биржи. Маркеры показывают только реальные исполнения из CSV.' if not bars else None)


class Handler(BaseHTTPRequestHandler):
    server_version='SpotGridLocal/0.1'

    def log_message(self, fmt, *args):
        pass

    def allowed_host(self):
        return self.headers.get('Host') in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')

    def send(self, code, data, content_type='application/json; charset=utf-8',filename=None):
        payload=json.dumps(data,ensure_ascii=False,allow_nan=False).encode() if not isinstance(data,bytes) else data
        self.send_response(code)
        self.send_header('Content-Type',content_type)
        self.send_header('Content-Length',str(len(payload)))
        if filename:
            self.send_header('Content-Disposition',f'attachment; filename="{filename}"')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Cache-Control','public, max-age=3600' if self.path.startswith('/vendor/') else 'no-store')
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if not self.allowed_host():
            self.send(403,{'error':'Local host only'})
            return
        parsed=urlparse(self.path)
        query=parse_qs(parsed.query)
        try:
            if parsed.path=='/api/bootstrap':
                self.send(200,dict(profiles=PROFILES,catalog=STORE.catalog(),version='0.5.0',workspace=str(market.ROOT),
                                   capabilities={'reports':True,'agent_api':True,'parallel_compute':True},snapshot='2026-10-20 / 21'))
            elif parsed.path=='/api/compute/agents':
                from .worker_monitor import hardware_info
                active=next((j for j in RESEARCH.listing() if j['status']=='running' and j['kind']=='optimization'),None)
                self.send(200,dict(local=dict(logical_processors=os.cpu_count() or 1,
                    recommended_workers=min(8,max(1,(os.cpu_count() or 2)-2)),hardware=hardware_info()),
                    nodes=COMPUTE_REGISTRY.list(),active=active,monitor=RESEARCH.execution_snapshot()))
            elif parsed.path=='/api/reports':
                rid=query.get('id',[None])[0]
                if rid:
                    path=reporting.folder(RESEARCH,rid)/'meta.json'
                    if not path.is_file():self.send(404,{'error':'Отчёт не найден'})
                    else:self.send(200,json.loads(path.read_text(encoding='utf-8')))
                else:self.send(200,reporting.listing(RESEARCH))
            elif parsed.path.startswith('/reports/'):
                parts=parsed.path.strip('/').split('/')
                if len(parts)!=3:raise ValueError('Неизвестный файл отчёта')
                folder=reporting.folder(RESEARCH,parts[1]);name=parts[2]
                if not (name in {'index.html','data.json','meta.json','run.json','trades.csv','statement.csv','summary.csv','report.js','report.css','zone_report.js','zone_report.css','plotly.min.js','LICENSE-Plotly.txt'} or
                        __import__('re').fullmatch(r'(?:trades|statement)-\d{4,8}\.json',name)):
                    raise ValueError('Неизвестный файл отчёта')
                # Serve shared report assets from the current app version so existing frozen reports get UI fixes.
                path=(STATIC/name if name in ('report.js','report.css') else folder/name)
                if not path.is_file():self.send(404,{'error':'Файл отчёта не найден'})
                else:
                    mime={'.html':'text/html','.json':'application/json','.js':'application/javascript','.css':'text/css','.csv':'text/csv','.txt':'text/plain'}[path.suffix]
                    self.send(200,path.read_bytes(),mime+'; charset=utf-8',name if name in ('run.json','trades.csv','statement.csv','summary.csv') else None)
            elif parsed.path=='/api/research/jobs':
                self.send(200,RESEARCH.listing())
            elif parsed.path=='/api/markets':
                self.send(200,symbols.catalog(query.get('venue',['binance'])[0]))
            elif parsed.path=='/api/research/job':
                self.send(200,RESEARCH.get(query.get('id',[''])[0]))
            elif parsed.path=='/api/research/summary':
                result=RESEARCH.result(query.get('id',[''])[0])
                if result['kind']=='optimization':
                    self.send(200,{k:v for k,v in result.items() if k!='rows'}|
                              {'best_row':next((r for r in result['rows'] if r['id']==result['best_id']),None)})
                else:self.send(200,{k:v for k,v in result.items() if k not in ('trades','equity')})
            elif parsed.path=='/api/research/trades':
                result=RESEARCH.result(query.get('id',[''])[0])
                if result['kind']!='simulation':raise ValueError('Нужен отдельный бэктест выбранного варианта')
                offset=int(query.get('offset',['0'])[0]);limit=int(query.get('limit',['100'])[0])
                if offset<0 or not 1<=limit<=200:raise ValueError('Страница сделок: offset >= 0, limit 1–200')
                self.send(200,dict(rows=result['trades'][offset:offset+limit],total=len(result['trades']),offset=offset))
            elif parsed.path=='/api/research/result':
                interval=query.get('interval',['15m'])[0]
                if interval not in INTERVALS:raise ValueError('Неизвестный период')
                window_start=market.timestamp(query['window_start'][0]) if 'window_start' in query else None
                window_end=market.timestamp(query['window_end'][0]) if 'window_end' in query else None
                self.send(200,RESEARCH.chart(query.get('id',[''])[0],INTERVALS[interval],query.get('compact',['0'])[0]=='1',
                                             window_start=window_start,window_end=window_end))
            elif parsed.path=='/api/research/rows':
                self.send(200,RESEARCH.rows(query.get('id',[''])[0],query.get('sort',['total_pnl'])[0],
                                          int(query.get('direction',['-1'])[0]),int(query.get('offset',['0'])[0]),
                                          query.get('valid_only',['0'])[0]=='1'))
            elif parsed.path=='/api/research/export':
                jid=query.get('id',[''])[0]
                if query.get('format',['csv'])[0]=='json':
                    payload=json.dumps(RESEARCH.result(jid),ensure_ascii=False,allow_nan=False).encode('utf-8')
                    self.send(200,payload,filename=jid+'.json')
                else:
                    self.send(200,RESEARCH.export(jid),'text/csv; charset=utf-8',jid+'.csv')
            elif parsed.path=='/api/view':
                self.send(200,view(query))
            elif parsed.path=='/api/volatility':
                p,start,end=select(query)
                bars=STORE.load(p['venue'],p['symbol'],start-60,end,60)
                if not bars:
                    seconds=min((x['seconds'] for x in STORE.catalog() if x['venue']==p['venue'] and x['symbol']==p['symbol']),default=60)
                    if seconds==1:
                        bars=analytics.aggregate(STORE.load(p['venue'],p['symbol'],start-60,end,1),60)
                self.send(200,analytics.volatility(bars,query.get('timezone',['UTC'])[0]))
            elif parsed.path=='/api/jobs':
                with JOB_LOCK:
                    self.send(200,list(JOBS.values()))
            else:
                relative='index.html' if parsed.path=='/' else parsed.path.lstrip('/')
                path=(STATIC/relative).resolve()
                if not path.is_relative_to(STATIC.resolve()) or not path.is_file():
                    self.send(404,{'error':'Not found'})
                else:
                    mime=mimetypes.guess_type(str(path))[0] or 'application/octet-stream'
                    if path.suffix=='.js':
                        mime='application/javascript'
                    self.send(200,path.read_bytes(),mime+('; charset=utf-8' if path.suffix in ('.html','.css','.js') else ''))
        except (ValueError,KeyError) as exc:
            self.send(400,{'error':str(exc)})
        except Exception:
            traceback.print_exc()
            self.send(500,{'error':'Ошибка сервера; подробности в терминале'})

    def do_POST(self):
        origin=self.headers.get('Origin')
        if not self.allowed_host() or (origin and origin not in (f'http://127.0.0.1:{self.server.server_port}',f'http://localhost:{self.server.server_port}')):
            self.send(403,{'error':'Запись разрешена только из локального интерфейса'})
            return
        try:
            length=int(self.headers.get('Content-Length','0'))
            content_type=self.headers.get('Content-Type','').split(';')[0].strip().lower()
            parsed=urlparse(self.path)
            if parsed.path=='/api/import' and content_type=='application/zip':
                if length<1 or length>market.MAX_IMPORT_FILE_BYTES:
                    raise ValueError('ZIP-архив больше 60 MB или пуст')
                payload=self.rfile.read(length)
                if len(payload)!=length:
                    raise ValueError('Загрузка ZIP-архива завершилась не полностью')
                query=parse_qs(parsed.query,strict_parsing=True)
                venue=query.get('venue',[''])[0]
                symbol=query.get('symbol',[''])[0]
                seconds=int(query.get('seconds',['60'])[0])
                name=query.get('name',['quotes.zip'])[0]
                self.send(200,market.import_quote_file(STORE,venue,symbol,name,payload,seconds))
                return
            if length<1 or length>80_000_000 or self.headers.get('Content-Type','').split(';')[0]!='application/json':
                raise ValueError('Требуется JSON не больше 80 MB')
            data=json.loads(self.rfile.read(length))
            if self.path=='/api/compute/agents/add':
                self.send(200,COMPUTE_REGISTRY.add(data))
            elif self.path=='/api/compute/agents/update':
                self.send(200,COMPUTE_REGISTRY.update(data['id'],data))
            elif self.path=='/api/compute/agents/delete':
                self.send(200,COMPUTE_REGISTRY.delete(data['id']))
            elif self.path=='/api/compute/agents/probe':
                self.send(200,COMPUTE_REGISTRY.probe(data['id']))
            elif self.path=='/api/markets/refresh':
                self.send(200,symbols.catalog(data['venue'],True))
            elif self.path=='/api/pairs':
                venue,symbol=data['venue'],str(data['symbol']).upper()
                item=symbols.instrument(venue,symbol)
                with PAIR_LOCK:
                    profile=next((p for p in PROFILES if p['venue']==venue and p['symbol']==symbol),None)
                    if profile is None:
                        profile=symbols.new_profile(venue,item);PROFILES.append(profile)
                        ORDER_CACHE[profile['id']]=[];symbols.save_profiles(PROFILES)
                self.send(200,profile)
            elif self.path=='/api/research/delete':
                self.send(200,{'deleted':True,'item':RESEARCH.delete(data['id'])})
            elif self.path=='/api/reports/delete':
                self.send(200,{'deleted':True,'item':reporting.delete(RESEARCH,data['id'])})
            elif self.path=='/api/logs/clear':
                self.send(200,cleanup.clear_logs(market.DATA/'logs'))
            elif self.path=='/api/research/simulate':
                self.send(202,RESEARCH.start('simulation',data))
            elif self.path=='/api/research/zones':
                self.send(202,RESEARCH.start('zones',data))
            elif self.path=='/api/research/optimize':
                self.send(202,RESEARCH.start('optimization',data))
            elif self.path=='/api/research/cancel':
                self.send(200,RESEARCH.cancel(data['id']))
            elif self.path=='/api/research/open':
                payload=RESEARCH.row_payload(data['id'],int(data['row']))
                self.send(202,RESEARCH.start('simulation',payload))
            elif self.path=='/api/reports/create':
                self.send(202,RESEARCH.start('report',data))
            elif self.path=='/api/import':
                if 'zip_base64' in data:
                    import base64
                    try:payload=base64.b64decode(data['zip_base64'],validate=True)
                    except (ValueError,TypeError) as exc:raise ValueError('ZIP передан в неверном формате') from exc
                    name=data.get('name','quotes.zip')
                else:
                    if not isinstance(data.get('text'),str):raise ValueError('Нет содержимого CSV/ZIP-файла')
                    payload=data['text'].encode('utf-8')
                    name=data.get('name','import.csv')
                self.send(200,market.import_quote_file(STORE,data['venue'],data['symbol'],name,payload,
                                                        int(data.get('seconds',60))))
            elif self.path=='/api/download':
                venue,symbol=data['venue'],data['symbol']
                start,end=market.timestamp(data['start']),market.timestamp(data['end'])
                self.send(202,queue_history_download(venue,symbol,start,end))
            elif self.path=='/api/refresh-history':
                venue,symbol=data['venue'],data['symbol']
                start,end,older_gap=history_refresh_window(venue,symbol)
                job=queue_history_download(venue,symbol,start,end,refresh=True)
                job['older_gap_outside_window']=older_gap
                self.send(202,job)
            elif self.path=='/api/settings':
                lower,upper,investment=float(data['lower']),float(data['upper']),float(data['investment'])
                grids=int(data['intervals'])
                fee_rate(data.get('fee_pct','0.1'))
                import math
                if not all(math.isfinite(x) for x in (lower,upper,investment)) or not 0<lower<upper or investment<=0 or not 2<=grids<=500 or grids!=float(data['intervals']):
                    raise ValueError('Проверьте диапазон, капитал и число сеток')
                target=market.DATA/'user_settings.json'
                target.parent.mkdir(exist_ok=True)
                target.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
                self.send(200,{'saved':True,'message':'Настройки сохранены. Предпросмотр не запускает backtest.'})
            else:
                self.send(404,{'error':'Not found'})
        except (ValueError,KeyError,TypeError) as exc:
            self.send(400,{'error':str(exc)})
        except Exception:
            traceback.print_exc()
            self.send(500,{'error':'Ошибка записи. Подробности в терминале.'})


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=8766)
    parser.add_argument('--open',action='store_true',help='Open the local interface in the default browser')
    args=parser.parse_args()
    with ServiceLock(market.DATA/'service.lock'):
        server=LocalHTTPServer(('127.0.0.1',args.port),Handler)
        try:
            RESEARCH.recover()
            print(f'Spot Grid Research: http://127.0.0.1:{args.port}',flush=True)
            if args.open:
                import webbrowser
                webbrowser.open(f'http://127.0.0.1:{args.port}')
            server.serve_forever()
        finally:server.server_close()


if __name__=='__main__':
    main()

