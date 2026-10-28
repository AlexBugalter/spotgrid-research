"""Local persisted research jobs, cancellation and chart projections."""
import csv
import io
import json
import hashlib
import re
import threading
import uuid
import time
from datetime import datetime,timezone

from . import analytics,experiments,market,simulation,search,reporting,zone_sequence


def now():
    return datetime.now(timezone.utc).isoformat()


class Research:
    def __init__(self,store,root=None):
        self.store=store;self.root=root or market.DATA/'research'
        self.root.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock();self.jobs={};self.cancel_flags={}
        self._execution_live={};self._execution_last=None
        identity_path=self.root/'engine-identities.json'
        self.engine_identities=json.loads(identity_path.read_text(encoding='utf-8')) if identity_path.is_file() else {}
        for path in self.root.glob('*.meta.json'):
            job=json.loads(path.read_text(encoding='utf-8'))
            self.jobs[job['id']]=job

    def recover(self):
        with self.lock:
            for job in self.jobs.values():
                if job['status']=='running':
                    if self.restore_checkpoint(job['id']):continue
                    job.update(status='interrupted',message='Сервер был перезапущен; запустите исследование заново')
                    self.write(self.path(job['id'],'.meta.json'),job)

    def restore_checkpoint(self,jid,message='Восстановлены завершённые оценки после прерывания'):
        checkpoint=self.path(jid,'.checkpoint.json')
        if not checkpoint.is_file():return False
        try:
            result=json.loads(checkpoint.read_text(encoding='utf-8'))
            rows=result['rows']
            if (result.get('id')!=jid or result.get('kind')!='optimization' or not isinstance(rows,list)
                    or len({r['id'] for r in rows})!=len(rows) or not rows):return False
            result['search'].update(stop_reason='interrupted',exhaustive=False,evaluated=len(rows),running=0)
            result.update(combinations=len(rows),valid_count=sum(r['valid'] for r in rows),holdout_skipped=True)
            valid=[r for r in rows if r['valid']]
            result['best_id']=min(valid,key=lambda r:((-1 if experiments.SORTS[result['rank_by']] else 1)*
                                           r['metrics'][result['rank_by']],r['id']))['id'] if valid else None
            self.write(self.path(jid),result)
            self.update(jid,status='done',done=result['search'].get('new_evaluated',len(rows)),
                        total=result['search'].get('target',len(rows)),message=message,
                        best_id=result['best_id'],continuation_key=result.get('continuation_key'))
            checkpoint.unlink(missing_ok=True)
            return True
        except (ValueError,KeyError,TypeError,OSError):return False

    def path(self,jid,suffix='.json'):
        if not re.fullmatch('[0-9a-f]{32}',jid):raise ValueError('Неизвестное исследование')
        return self.root/(jid+suffix)

    def write(self,path,value):
        temporary=path.with_suffix(path.suffix+'.tmp')
        with temporary.open('w',encoding='utf-8',newline='\n') as target:
            json.dump(value,target,ensure_ascii=False,allow_nan=False,separators=(',',':'))
        temporary.replace(path)

    def listing(self):
        with self.lock:
            return sorted([dict(x) for x in self.jobs.values()],key=lambda j:j['created_at'],reverse=True)[:100]

    def attach_execution(self,jid,provider):
        with self.lock:self._execution_live[jid]=provider

    def execution_snapshot(self):
        with self.lock:
            if self._execution_live:
                jid,provider=next(reversed(self._execution_live.items()))
                saved=None
            elif self._execution_last:
                jid,saved=self._execution_last;provider=None
            else:return None
            job=dict(self.jobs.get(jid,{}))
        if not job:return None
        execution=provider() if provider is not None else saved
        return dict(job_id=jid,job_status=job.get('status'),symbol=job.get('symbol'),
                    created_at=job.get('created_at'),sampled_at=time.time(),
                    execution=json.loads(json.dumps(execution,allow_nan=False)))

    def freeze_execution(self,jid):
        with self.lock:provider=self._execution_live.get(jid)
        if provider is None:return
        snapshot=json.loads(json.dumps(provider(),allow_nan=False))
        with self.lock:
            self._execution_live.pop(jid,None)
            self._execution_last=(jid,snapshot)

    def get(self,jid):
        self.path(jid)
        with self.lock:
            if jid not in self.jobs:raise ValueError('Исследование не найдено')
            return dict(self.jobs[jid])

    def delete(self,jid):
        """Remove one non-running research record and its own persisted files."""
        result_path=self.path(jid)
        meta_path=self.path(jid,'.meta.json')
        with self.lock:
            job=self.jobs.get(jid)
            if job is None:raise ValueError('Исследование не найдено')
            if job.get('status')=='running':raise ValueError('Исследование выполняется; удаление запрещено')
            result_path.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
            result_path.with_suffix(result_path.suffix+'.tmp').unlink(missing_ok=True)
            meta_path.with_suffix(meta_path.suffix+'.tmp').unlink(missing_ok=True)
            self.path(jid,'.checkpoint.json').unlink(missing_ok=True)
            self.path(jid,'.checkpoint.json.tmp').unlink(missing_ok=True)
            removed=self.jobs.pop(jid)
            self.cancel_flags.pop(jid,None)
            return dict(id=jid,kind=removed.get('kind'),status=removed.get('status'))
    def cancel(self,jid):
        job=self.get(jid)
        with self.lock:
            if job['status']=='running':
                self.cancel_flags[jid].set()
                self.jobs[jid]['message']='Отмена запрошена…'
        return self.get(jid)

    def start(self,kind,payload):
        if kind not in ('simulation','optimization','zones','report'):raise ValueError('Неизвестный тип исследования')
        if kind=='report':payload=reporting.request(self,payload)
        if kind in ('simulation','optimization','zones') and payload.get('settings',{}).get('trailing_up'):
            raise ValueError('Trailing Up пока нельзя рассчитать: модель сдвига сетки для выбранной биржи не подтверждена')
        # Validate potentially huge searches before starting any worker.
        if kind=='optimization':
            search.Space(payload.get('ranges',{}))
            search.normalize_options(payload.get('search'))
        with self.lock:
            if any(j['status']=='running' for j in self.jobs.values()):
                raise ValueError('Другое исследование уже выполняется. Дождитесь завершения или отмените его')
            jid=uuid.uuid4().hex;flag=threading.Event()
            job=dict(id=jid,kind=kind,status='running',created_at=now(),updated_at=now(),message='Проверка полного покрытия периода…',
                     search_method=search.normalize_options(payload.get('search'))['method'] if kind=='optimization' else None,
                     done=0,total=1,venue=payload['settings']['venue'],symbol=payload['settings']['symbol'],
                     start=payload['start'],end=payload['end'])
            if kind=='zones':
                job['input']=dict(settings=payload['settings'],zones=payload['zones'])
            self.jobs[jid]=job;self.cancel_flags[jid]=flag
            self.write(self.path(jid,'.meta.json'),job)
        threading.Thread(target=self.run,args=(jid,payload),daemon=True).start()
        return self.get(jid)

    def update(self,jid,**changes):
        with self.lock:
            self.jobs[jid].update(updated_at=now(),**changes)
            if changes.get('status'):
                self.write(self.path(jid,'.meta.json'),self.jobs[jid])

    def continuation_key(self,manifest,settings,ranges,rank_by,holdout_pct,options):
        """Identity of evaluations that can safely be reused across search runs.

        Trial/time budgets are intentionally omitted: they describe the new work
        requested in this run, while all inputs that affect candidate fitness stay
        in the identity.
        """
        engine=manifest.get('evaluation_sha256') or self.engine_identities.get(manifest.get('code_sha256'),manifest.get('code_sha256'))
        space=search.Space(ranges)
        identity={
            'manifest':{key:manifest.get(key) for key in
                        ('venue','symbol','start','end','base_seconds','candles_sha256','model','rules')},
            'settings':settings,'ranges':{'keys':space.keys,'parts':space.parts},'rank_by':rank_by,'holdout_pct':float(holdout_pct),
            'search':{key:options[key] for key in ('method','seed')},
        }
        identity['manifest'].update(engine_sha256=engine,evaluation_protocol=manifest.get('evaluation_protocol',1))
        if options['method']=='genetic':
            identity['search'].update(population_size=options['population_size'],
                                      mutation_rate=options['mutation_rate'])
        return hashlib.sha256(json.dumps(identity,sort_keys=True,separators=(',',':'),
                                          ensure_ascii=False,allow_nan=False).encode('utf-8')).hexdigest()

    def compatible_previous(self,manifest,settings,payload,options):
        rank_by=payload.get('rank_by','total_pnl');holdout_pct=payload.get('holdout_pct',0)
        key=self.continuation_key(manifest,settings,payload['ranges'],rank_by,holdout_pct,options)
        with self.lock:
            candidates=sorted((dict(job) for job in self.jobs.values()
                               if job.get('kind')=='optimization' and job.get('status')=='done'),
                              key=lambda job:(job.get('created_at',''),job.get('id','')),reverse=True)
        for job in candidates:
            if job.get('continuation_version')==2 and job.get('continuation_key') and job['continuation_key']!=key:continue
            if any(job.get(field) is not None and job[field]!=manifest.get(field)
                   for field in ('venue','symbol')):continue
            try:
                if any(job.get(field) is not None and market.timestamp(job[field])!=manifest.get(field)
                       for field in ('start','end')):continue
            except (TypeError,ValueError):continue
            if job.get('search_method') and job['search_method']!=options['method']:continue
            try:previous=self.result(job['id'])
            except (ValueError,OSError,json.JSONDecodeError):continue
            if previous.get('kind')!='optimization' or not previous.get('search'):continue
            previous_key=previous.get('continuation_key')
            if previous.get('continuation_version')!=2 or previous_key is None:
                previous_key=self.continuation_key(previous.get('manifest',{}),previous.get('settings',{}),
                    previous.get('ranges',{}),previous.get('rank_by','total_pnl'),previous.get('holdout_pct',0),
                    search.normalize_options(previous['search']))
            if previous_key==key:
                return previous
        return None

    def run(self,jid,payload):
        try:
            if self.jobs[jid]['kind']=='report':
                result=reporting.create(self,jid,payload,self.cancel_flags[jid].is_set,
                                        lambda message:self.update(jid,message=message))
                self.write(self.path(jid),{**result,'kind':'report'})
                self.update(jid,status='done',done=1,total=1,message='Отчёт сохранён',report_id=jid,report_url=result['report_url'])
                return
            if self.jobs[jid]['kind']=='zones':
                flag=self.cancel_flags[jid]
                def zone_progress(done,total):
                    self.update(jid,done=done,total=total,
                                message=f'Цепочка зон: обработано {done:,} из {total:,} свечей для двух способов перехода')
                result=zone_sequence.calculate(self.store,payload,cancel=flag.is_set,progress=zone_progress)
                if flag.is_set():raise simulation.Cancelled('Расчёт зон отменён')
                result.update(id=jid,created_at=self.jobs[jid]['created_at'])
                self.write(self.path(jid),result)
                self.update(jid,status='done',done=self.jobs[jid]['total'],
                            message='Оба способа перехода рассчитаны',
                            summary={mode:data['metrics'] for mode,data in result['policies'].items()})
                return
            bars,settings,manifest=experiments.prepare(self.store,payload)
            flag=self.cancel_flags[jid]
            if flag.is_set():raise simulation.Cancelled('Исследование отменено')
            if self.jobs[jid]['kind']=='simulation':
                def progress(done,total):
                    self.update(jid,done=done,total=total,
                                message=f'Расчёт: обработано {done:,} из {total:,} исходных свечей')
                self.update(jid,done=0,total=len(bars),message=f'Расчёт начат: 0 из {len(bars):,} исходных свечей')
                result=simulation.simulate(bars,settings,cancel=flag.is_set,progress=progress)
            else:
                options=search.normalize_options(payload.get('search'));prior=[];prior_state=None
                resume_from=payload.get('resume_from')
                if resume_from:
                    previous=self.result(resume_from)
                    if previous.get('kind')!='optimization' or not previous.get('search'):
                        raise ValueError('Этот результат нельзя продолжить; запустите новый поиск')
                    previous_key=previous.get('continuation_key') if previous.get('continuation_version')==2 and previous.get('continuation_key') else self.continuation_key(
                        previous['manifest'],previous['settings'],previous['ranges'],previous.get('rank_by','total_pnl'),
                        previous.get('holdout_pct',0),search.normalize_options(previous['search']))
                    requested_key=self.continuation_key(manifest,settings,payload['ranges'],payload.get('rank_by','total_pnl'),
                                                        payload.get('holdout_pct',0),options)
                    if previous_key!=requested_key:
                        raise ValueError('Изменились данные, код или параметры; сохранённые оценки нельзя смешивать с новым поиском')
                    prior=previous['rows']
                    prior_state=previous['search'].get('state')
                else:
                    previous=self.compatible_previous(manifest,settings,payload,options)
                    if previous:
                        resume_from=previous['id'];prior=previous['rows']
                        prior_state=previous['search'].get('state')
                        if len(prior)>=min(search.Space(payload['ranges']).count,search.MAX_ROWS):
                            raise ValueError('Совместимый поиск уже проверил все доступные варианты; измените диапазон или настройки поиска')
                def progress(done,total):
                    self.update(jid,done=done,total=total,message=f'Проверено {done} из {total} комбинаций')
                def status(info):
                    self.update(jid,search={**self.get(jid).get('search',{}),**info})
                last_checkpoint=[0.]
                def checkpoint(rows,info,context):
                    stamp=time.monotonic()
                    if not rows or (not info.get('checkpoint_final') and stamp-last_checkpoint[0]<2):return
                    last_checkpoint[0]=stamp
                    saved={**context,'id':jid,'kind':'optimization','rows':rows,'manifest':manifest,
                           'continuation_version':2,
                           'created_at':self.jobs[jid]['created_at'],
                           'search':{k:v for k,v in info.items() if k!='checkpoint_final'},
                           'continuation_key':self.continuation_key(manifest,settings,payload['ranges'],
                               payload.get('rank_by','total_pnl'),payload.get('holdout_pct',0),options)}
                    if resume_from:saved['resume_from']=resume_from
                    self.write(self.path(jid,'.checkpoint.json'),saved)
                result=experiments.optimize(bars,settings,payload['ranges'],payload.get('rank_by','total_pnl'),
                                            payload.get('holdout_pct',0),progress,flag.is_set,options,prior,status,
                                            prior_state=prior_state,checkpoint=checkpoint,
                                            execution_monitor=lambda provider:self.attach_execution(jid,provider))
                if resume_from:result['resume_from']=resume_from
                result['continuation_key']=self.continuation_key(manifest,settings,payload['ranges'],
                    payload.get('rank_by','total_pnl'),payload.get('holdout_pct',0),options)
                result['continuation_version']=2
            if flag.is_set() and self.jobs[jid]['kind']=='simulation':raise simulation.Cancelled('Исследование отменено')
            result.update(id=jid,kind=self.jobs[jid]['kind'],manifest=manifest,created_at=self.jobs[jid]['created_at'])
            if payload.get('parent_optimization'):
                result.update(parent_optimization=payload['parent_optimization'],parent_row=payload['parent_row'])
            self.write(self.path(jid),result)
            self.path(jid,'.checkpoint.json').unlink(missing_ok=True)
            partial=result.get('search') and not result['search']['exhaustive']
            self.update(jid,status='done',done=self.jobs[jid]['done'] if partial else self.jobs[jid]['total'],
                        message='Частичный поиск сохранён; можно продолжить' if partial else 'Расчёт завершён',
                        summary=result.get('metrics'),best_id=result.get('best_id'),
                        continuation_key=result.get('continuation_key'),continuation_version=result.get('continuation_version'))
        except simulation.Cancelled as exc:
            self.update(jid,status='cancelled',message=str(exc)+'; неполные результаты не выданы за полный расчёт')
        except (ValueError,KeyError,TypeError) as exc:
            if self.restore_checkpoint(jid,'Поиск прерван; завершённые оценки сохранены: '+str(exc)):return
            self.update(jid,status='error',message=str(exc))
        except Exception as exc:
            import traceback
            traceback.print_exc()
            if self.restore_checkpoint(jid,'Ошибка исполнителя; завершённые оценки сохранены: '+str(exc)):return
            self.update(jid,status='error',message='Ошибка расчёта: '+str(exc))
        finally:
            self.freeze_execution(jid)

    def result(self,jid):
        job=self.get(jid)
        if job['status']!='done':raise ValueError('Исследование ещё не завершено: '+job['message'])
        return json.loads(self.path(jid).read_text(encoding='utf-8'))

    def chart(self,jid,seconds,compact=False,window_start=None,window_end=None):
        result=self.result(jid)
        if result['kind']=='zones':
            def presentation(data):
                if compact:return {k:v for k,v in data.items() if k not in ('trades','equity')}
                equity=data['equity'];stride=max(1,(len(equity)+4999)//5000)
                return {**data,'equity':equity[::stride]+([equity[-1]] if equity and (len(equity)-1)%stride else []),
                        'trades':data['trades'][:5000],
                        'equity_display_points':min(5001,len(equity)),
                        'trades_display_count':min(5000,len(data['trades'])),
                        'trades_total':len(data['trades'])}
            return {k:v for k,v in result.items() if k!='policies'}|{'policies':{
                mode:presentation(data) for mode,data in result['policies'].items()}}
        if result['kind']!='simulation':
            if compact:
                best=next((r for r in result['rows'] if r['id']==result['best_id']),None)
                return {k:v for k,v in result.items() if k!='rows'}|{'best_row':best,'rows_remote':True}
            return result
        manifest=result['manifest'];base=manifest['base_seconds']
        if seconds<base or seconds%base:raise ValueError('Период графика мельче исходных свечей расчёта')
        left,right=analytics.chart_window(manifest['start'],manifest['end'],window_start,window_end)
        bars=self.store.load(manifest['venue'],manifest['symbol'],left,right,base,max_rows=None)
        display,display_seconds=analytics.chart_candles(bars,seconds)
        buckets={}
        for point in result['equity']:
            if left<=point['t']<=right:
                buckets[(point['t']-1)//display_seconds]=point
        events=[dict(**t,type='Limit' if t['kind']=='grid' else 'Market',ordered_quantity=t['quantity'],
                     limit_price=t['price'],status='Симуляция',source_line=None,simulated=True)
                for t in result['trades'] if left<=t['t']<right]
        chart=dict(candles=display,orders=events,equity=list(buckets.values()),levels=result['levels'],
                   base_seconds=base,display_seconds=display_seconds,requested_seconds=seconds,
                   aggregated=display_seconds>seconds,start=manifest['start'],end=manifest['end'],
                   window_start=left,window_end=right,clipped=False,
                   equity_note=f"Симуляция {simulation.VERSION} · { {'olhc':'O→L→H→C','ohlc':'O→H→L→C','synthetic':'синтетический OHLC (48 линейных подотрезков)'}[result['config']['path']] } · идентичность бирже не подтверждена")
        return {k:v for k,v in result.items() if k not in ('trades','equity')}|{'chart':chart}

    def rows(self,jid,sort='total_pnl',direction=-1,offset=0,valid_only=False):
        result=self.result(jid)
        if result['kind']!='optimization':raise ValueError('Это не оптимизация')
        if sort not in {*experiments.SORTS,*search.ALLOWED_KEYS} or direction not in (-1,1) or offset<0:
            raise ValueError('Некорректная сортировка или страница')
        rows=[r for r in result['rows'] if not valid_only or r['valid']]
        def key(row):
            if not row['valid']:return (True,0,0,row['id'])
            if sort in experiments.SORTS:value=row['metrics'][sort]
            else:value=row['parameters'].get(sort,result.get('settings',{}).get(sort))
            if value is None:return (False,1 if direction<0 else 0,0,row['id'])
            return (False,0 if direction<0 else 1,
                    (int(value) if isinstance(value,bool) else float(value))*direction,row['id'])
        rows.sort(key=key)
        return dict(rows=rows[offset:offset+25],total=len(rows),offset=offset)

    def row_payload(self,jid,row_id):
        result=self.result(jid)
        if result['kind']!='optimization':raise ValueError('Это не оптимизация')
        row=next((r for r in result['rows'] if r['id']==row_id),None)
        if row is None or not row['valid']:raise ValueError('У этой комбинации нет допустимого результата')
        m=result['manifest']
        source=self.store.load(m['venue'],m['symbol'],m['start'],m['end'],m['base_seconds'])
        digest=lambda bars:hashlib.sha256(json.dumps(bars,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        if digest(source)!=m['candles_sha256']:
            raise ValueError('Данные изменились после оптимизации; выполните новый перебор')
        training=[b for b in source if result['training_start']<=b['t']<result['training_end']]
        return dict(settings={**result['settings'],**row['parameters']},start=result['training_start'],
                    end=result['training_end'],parent_optimization=jid,parent_row=row_id,
                    force_base=m['base_seconds'],expected_data_sha256=digest(training))

    def export(self,jid):
        result=self.result(jid);stream=io.StringIO(newline='');writer=csv.writer(stream)
        if result['kind']=='optimization':
            fields=['total_pnl','return_pct','max_drawdown_pct','realized_pnl','fees_quote','cycles','final_equity']
            parameters=['lower','upper','intervals']+[key for key in search.OPTIONAL_KEYS
                        if any(key in row.get('parameters',{}) for row in result['rows'])]
            writer.writerow(['id','valid',*parameters,*fields,'error'])
            for row in result['rows']:
                writer.writerow([row['id'],row['valid'],*[row.get('parameters',{}).get(k) for k in parameters],
                                 *[(row['metrics'] or {}).get(k) for k in fields],row['error']])
        elif result['kind']=='zones':
            fields=['policy','zone','t','phase','side','quantity','price','kind','fee_amount','fee_asset','fee_quote']
            writer.writerow(fields)
            for mode in ('liquidate','carry'):
                for row in result['policies'][mode]['trades']:
                    writer.writerow([row.get(k) for k in fields])
        else:
            fields=['t','phase','side','quantity','price','kind','fee_amount','fee_asset','fee_quote']
            writer.writerow(fields)
            for row in result['trades']:writer.writerow([row[k] for k in fields])
        return ('\ufeff'+stream.getvalue()).encode('utf-8')

