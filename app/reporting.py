"""Frozen local report for one explicitly selected simulation/candidate."""
import csv
from datetime import datetime,timezone
import hashlib
import html
import io
import json
import math
import re
import shutil
from pathlib import Path

from . import analytics,experiments,simulation

STATIC=Path(__file__).parent/'static'
INTERVALS={'1m':60,'5m':300,'15m':900,'30m':1800,'1h':3600,'4h':14400,'1d':86400}
STATEMENT_FIELDS=['row_type','t','sequence','symbol','type','direction','quantity','price','order_id','commission','commission_asset','swap','profit','balance','comment']


def digest(value):
    return hashlib.sha256(json.dumps(value,separators=(',',':'),allow_nan=False).encode()).hexdigest()


def _build_statement(run):
    """Reconstruct quote cash and realized PnL from the simulator's fills."""
    config=run['config'];metrics=run['metrics'];quote=config['quote_asset'];base=config['base_asset']
    investment=float(config['investment']);cash=investment;holding=0.;basis=0.;realized=0.;fees=0.
    rows=[dict(row_type='initial',t=run.get('start'),sequence=1,symbol=config['symbol'],type='balance',
               direction='',quantity=None,price=None,order_id='',commission=0.,commission_asset=quote,
               swap=0.,profit=0.,balance=cash,comment=f'Начальный баланс {investment:.12g} {quote}')]
    for sequence,trade in enumerate(run.get('trades',[]),1):
        side=trade.get('side');qty=float(trade['quantity']);price=float(trade['price'])
        fee=float(trade.get('fee_amount',0.));fee_quote=float(trade.get('fee_quote',0.));notional=qty*price
        before=realized
        if side=='BUY':
            cash-=notional
            if trade.get('fee_asset')==base:holding+=qty-fee
            elif trade.get('fee_asset')==quote:cash-=fee
            else:raise ValueError(f"Неизвестный актив комиссии исполнения {sequence}")
            basis+=notional
        elif side=='SELL':
            if qty>holding+1e-8:raise ValueError(f"Недостаточно базового актива при восстановлении исполнения {sequence}")
            allocated=basis*qty/holding if holding else 0.
            proceeds=notional-(fee if trade.get('fee_asset')==quote else 0.)
            if trade.get('fee_asset') not in (quote,base):raise ValueError(f"Неизвестный актив комиссии исполнения {sequence}")
            if trade.get('fee_asset')==base:
                holding-=qty+fee
            else:holding-=qty
            cash+=proceeds;basis=max(0.,basis-allocated);realized+=proceeds-allocated
        else:raise ValueError(f"Неизвестная сторона исполнения {sequence}")
        fees+=fee_quote
        rows.append(dict(row_type='fill',t=trade['t'],sequence=sequence+1,symbol=config['symbol'],type=side.lower(),
                         direction='in' if side=='BUY' else 'out',quantity=qty,price=price,
                         order_id=trade.get('id',f'sim-{sequence}'),commission=fee,
                         commission_asset=trade.get('fee_asset',''),swap=0.,profit=realized-before,balance=cash,
                         cycle_id=trade.get('cycle_id'),comment=f"{trade.get('kind','исполнение')}; фаза {trade.get('phase','—')}"))
    expected=dict(cash=float(metrics['cash']),base=float(metrics['base']),realized_pnl=float(metrics['realized_pnl']),fees_quote=float(metrics['fees_quote']))
    actual=dict(cash=cash,base=holding,realized_pnl=realized,fees_quote=fees)
    tolerance=max(1e-6,investment*1e-9)
    if any(not math.isclose(actual[key],expected[key],rel_tol=1e-9,abs_tol=tolerance) for key in expected):
        differences=', '.join(f'{key}: ведомость {actual[key]:.12g}, расчёт {expected[key]:.12g}'
                              for key in expected if not math.isclose(actual[key],expected[key],rel_tol=1e-9,abs_tol=tolerance))
        raise ValueError('Не сошлась сверка ведомости с бэктестом ('+differences+')')
    rows.append(dict(row_type='total',t=run.get('end'),sequence=None,symbol=config['symbol'],
                     type='total',direction='',quantity=None,price=None,order_id='',commission=fees,
                     commission_asset=f'{quote} экв.',swap=0.,profit=realized,balance=cash,
                     comment=f'Итог; остаток {holding:.12g} {base}'))
    return rows,actual


def _write_statement_csv(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=STATEMENT_FIELDS,extrasaction='ignore')
        writer.writeheader();writer.writerows(rows)


def _write_summary_csv(path,summary):
    with path.open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(['Раздел','Показатель','Значение','Единица'])
        for section in summary['sections']:
            for metric in section['metrics']:
                value=metric['value']
                writer.writerow([section['title'],metric['label'],'' if value is None else value,metric['unit']])


def root(research):return research.root.parent/'reports'


def folder(research,rid):
    if not re.fullmatch('[0-9a-f]{32}',rid):raise ValueError('Неизвестный отчёт')
    return root(research)/rid


def request(research,data):
    source=research.result(data['source_id'])
    if source['kind']=='zones':
        title=str(data.get('title') or 'Отчёт по цепочке торговых зон').strip()
        if not title or len(title)>160:raise ValueError('Название отчёта: от 1 до 160 символов')
        return dict(source_id=source['id'],source_sha256=digest(source),title=title,
                    settings=source['settings'],start=source['start'],end=source['end'],zone_report=True)
    if source['kind'] not in ('simulation','optimization'):raise ValueError('Для отчёта нужен бэктест или вариант оптимизации')
    interval=data.get('interval','15m')
    if interval not in INTERVALS:raise ValueError('Неизвестный период графика отчёта')
    row_id=data.get('row_id')
    if source['kind']=='optimization':
        row_id=source['best_id'] if row_id is None else int(row_id)
        if row_id is None:raise ValueError('У оптимизации нет допустимого выбранного результата')
        base=research.row_payload(source['id'],row_id)
    else:
        if row_id is not None:raise ValueError('Номер варианта указывается только для оптимизации')
        base=dict(settings=source['config'],start=source['start'],end=source['end'])
    title=str(data.get('title') or 'Отчёт по спотовой сетке').strip()
    if not title or len(title)>160:raise ValueError('Название отчёта: от 1 до 160 символов')
    return {**base,'source_id':source['id'],'source_sha256':digest(source),'row_id':row_id,'title':title,'interval':interval}


def create(research,rid,payload,cancel=lambda:False,progress=lambda message:None):
    source=research.result(payload['source_id'])
    if digest(source)!=payload['source_sha256']:raise ValueError('Сохранённый результат изменился перед созданием отчёта')
    if source['kind']=='zones':
        from . import zone_reporting
        return zone_reporting.create(research,rid,payload,source,cancel,progress)
    selected=None;matched=None
    if source['kind']=='optimization':
        progress('Повтор выбранного варианта со сделками и эквити…')
        bars,settings,manifest=experiments.prepare(research.store,payload)
        run=simulation.simulate(bars,settings,cancel=cancel)
        selected=next(r for r in source['rows'] if r['id']==payload['row_id'])
        mismatches=[k for k,v in selected['metrics'].items() if k not in run['metrics'] or
                    not math.isclose(v,run['metrics'][k],rel_tol=1e-10,abs_tol=1e-12)]
        if mismatches:raise ValueError('Метрики повторного бэктеста не совпадают с выбранной строкой: '+', '.join(mismatches[:5]))
        matched=True;run.update(manifest=manifest,kind='simulation')
    else:
        run=source;manifest=run['manifest']
        bars=research.store.load(manifest['venue'],manifest['symbol'],manifest['start'],manifest['end'],manifest['base_seconds'],max_rows=None)
        if digest(bars)!=manifest['candles_sha256']:raise ValueError('Исходные котировки изменились; график отчёта нельзя смешивать с прежним расчётом')
    statement,statement_totals=_build_statement(run)
    from . import report_stats
    summary=report_stats.calculate(run,bars,statement)
    if cancel():raise simulation.Cancelled('Создание отчёта отменено')
    progress('Подготовка страницы, графиков и экспорта…')
    seconds=max(INTERVALS[payload['interval']],manifest['base_seconds'])
    while len(bars)*manifest['base_seconds']/seconds>5000:seconds*=2
    candles=analytics.aggregate(bars,seconds)
    # Preserve first/last and both equity extremes in each downsampling bucket.
    equity=run['equity'];stride=max(1,math.ceil(len(equity)/4000));points=[]
    for i in range(0,len(equity),stride):
        chunk=equity[i:i+stride]
        indexes=sorted({0,len(chunk)-1,min(range(len(chunk)),key=lambda j:chunk[j]['value']),max(range(len(chunk)),key=lambda j:chunk[j]['value'])})
        points.extend(chunk[j] for j in indexes)
    groups={}
    for trade in run['trades']:
        key=(int(trade['t']//seconds*seconds),trade['side']);item=groups.setdefault(key,dict(t=key[0],side=key[1],quantity=0.,notional=0.,count=0))
        item['quantity']+=trade['quantity'];item['notional']+=trade['price']*trade['quantity'];item['count']+=1
    markers=[{**g,'price':g['notional']/g['quantity']} for g in groups.values() if g['quantity']]
    selection=None
    if selected:
        selection=dict(source_id=source['id'],row_id=selected['id'],rank_by=source['rank_by'],
                       ranges=source.get('ranges'),training_start=source.get('training_start'),training_end=source.get('training_end'),
                       holdout_pct=source.get('holdout_pct'),actual_holdout_pct=source.get('actual_holdout_pct'),
                       was_launch_winner=selected['id']==source['best_id'],search=source.get('search'),
                       holdout=source.get('holdout_best') if selected['id']==source['best_id'] else None,
                       holdout_note='Проверка относится только к лидеру запуска.' if selected['id']==source['best_id'] else 'Проверочный результат этой строки отсутствует; показатели лидера к ней не относятся.')
    chart=dict(candles=candles,equity=points,markers=markers,levels=run['levels'],seconds=seconds,
               note='Эквити на закрытиях свечей. Максимальная просадка модели учитывает также внутрисвечной путь. Маркеры объединены по стороне и свече графика; полный журнал в CSV.')
    meta=dict(id=rid,title=payload['title'],created_at=datetime.now(timezone.utc).isoformat(),source_id=source['id'],
              source_kind=source['kind'],selected_row_id=payload['row_id'],metrics=run['metrics'],metrics_match=matched,
              venue=run['config']['venue'],symbol=run['config']['symbol'],start=run['start'],end=run['end'],
              report_url=f'/reports/{rid}/index.html',json_url=f'/reports/{rid}/run.json',csv_url=f'/reports/{rid}/trades.csv',
              statement_url=f'/reports/{rid}/statement.csv',summary_url=f'/reports/{rid}/summary.csv')
    snapshot=dict(meta=meta,config=run['config'],metrics=run['metrics'],manifest=manifest,selection=selection,
                  original_manifest=source['manifest'],source_sha256=payload['source_sha256'],status=run['status'],
                  identity_verified=False,warnings=run['warnings'],chart=chart,trades_count=len(run['trades']),
                  trade_pages=max(1,math.ceil(len(run['trades'])/100)),
                  statement_pages=max(1,math.ceil(len(run['trades'])/100)),statement_fill_count=len(run['trades']),
                  statement_start=statement[0],statement_count=len(statement),statement_totals=statement_totals,
                  summary=summary)
    final=folder(research,rid)
    if final.exists():raise ValueError('Отчёт с этим ID уже существует')
    staging=final.parent/('.tmp-'+rid);staging.mkdir(parents=True,exist_ok=False)
    research.write(staging/'meta.json',meta);research.write(staging/'data.json',snapshot)
    research.write(staging/'run.json',{**run,'report':snapshot})
    fields=['t','phase','side','quantity','price','kind','fee_amount','fee_asset','fee_quote']
    with (staging/'trades.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.writer(stream);writer.writerow(fields)
        for trade in run['trades']:writer.writerow([trade.get(k) for k in fields])
    _write_statement_csv(staging/'statement.csv',statement)
    _write_summary_csv(staging/'summary.csv',summary)
    for page in range(snapshot['trade_pages']):
        if cancel():raise simulation.Cancelled('Создание отчёта отменено')
        research.write(staging/f'trades-{page:04d}.json',run['trades'][page*100:(page+1)*100])
        statement_page=statement[page*100+1:(page+1)*100+1]
        if page==snapshot['statement_pages']-1 and statement_page and statement_page[-1]['row_type']=='total':
            statement_page=statement_page[:-1]
        if page==0:statement_page=[statement[0],*statement_page]
        research.write(staging/f'statement-{page:04d}.json',statement_page)
    for name in ('report.js','report.css'):shutil.copyfile(STATIC/name,staging/name)
    shutil.copyfile(STATIC/'vendor'/'plotly-3.1.0.min.js',staging/'plotly.min.js')
    shutil.copyfile(STATIC/'vendor'/'LICENSE-Plotly.txt',staging/'LICENSE-Plotly.txt')
    template=(STATIC/'report.html').read_text(encoding='utf-8')
    (staging/'index.html').write_text(template.replace('__TITLE__',html.escape(payload['title'])),encoding='utf-8')
    if cancel():raise simulation.Cancelled('Создание отчёта отменено')
    staging.rename(final)
    return meta


def delete(research,rid):
    """Remove exactly one frozen report folder; its source research remains independent."""
    target=folder(research,rid)
    with research.lock:
        job=research.jobs.get(rid)
        if job and job.get('kind')=='report' and job.get('status')=='running':
            raise ValueError('Создание отчёта выполняется; удаление запрещено')
        root_path=root(research)
        if target.parent.resolve()!=root_path.resolve() or target.is_symlink() or not target.is_dir():
            raise ValueError('Отчёт не найден')
        meta_path=target/'meta.json'
        if not meta_path.is_file():raise ValueError('Отчёт не найден')
        meta=json.loads(meta_path.read_text(encoding='utf-8'))
        shutil.rmtree(target)
        return dict(id=rid,title=meta.get('title',''),source_id=meta.get('source_id'))

def listing(research):
    result=[]
    for path in root(research).glob('*/meta.json'):
        if re.fullmatch('[0-9a-f]{32}',path.parent.name):result.append(json.loads(path.read_text(encoding='utf-8')))
    return sorted(result,key=lambda r:r['created_at'],reverse=True)

