"""Identified inputs and exhaustive in-sample parameter experiments."""
import hashlib
import json
import math
import time
import os
from contextlib import ExitStack
from bisect import bisect_left
from decimal import Decimal as D, InvalidOperation

from . import market,simulation,symbols
from .simulation import simulate,Cancelled

SORTS={'total_pnl':True,'return_pct':True,'max_drawdown_pct':False,'realized_pnl':True,
       'grid_profit_model':True,'fees_quote':False,'cycles':True,'final_equity':True}
MAX_COMBINATIONS=500
MAX_WORK=40_000_000


def check_coverage(bars,start,end):
    if not bars:
        raise ValueError('Нет котировок в периоде исследования')
    step=bars[0]['seconds']
    expected=(end-start)//step
    if (end<=start or start%step or end%step or bars[0]['t']!=start or bars[-1]['t']+step!=end
            or len(bars)!=expected or any(b['seconds']!=step or b['t']!=start+i*step or not b.get('complete',True) for i,b in enumerate(bars))):
        raise ValueError('Период исследования покрыт не полностью: загрузите недостающие котировки или сузьте даты')
    return step


def prepare(store,data):
    settings=dict(data['settings'])
    venue,symbol=settings['venue'],settings['symbol']
    market.validate(venue,symbol)
    start,end=market.timestamp(data['start']),market.timestamp(data['end'])
    if end<=start:
        raise ValueError('Конец исследования должен быть позже начала')
    choices=sorted(c['seconds'] for c in store.catalog() if c['venue']==venue and c['symbol']==symbol and c['seconds']<=60
                   and (not data.get('force_base') or c['seconds']==int(data['force_base'])))
    bars=None; errors=[]
    for base in choices:
        candidate=store.load(venue,symbol,start,end,base,max_rows=None)
        try:
            check_coverage(candidate,start,end)
        except ValueError as exc:
            errors.append(str(exc));continue
        bars=candidate;break
    if bars is None:
        raise ValueError(errors[-1] if errors else 'Нужны минутные или секундные котировки выбранной биржи за весь период')
    instrument=symbols.instrument(venue,symbol)
    path=market.DATA/'rules'/f'{venue}-{symbol}.json'
    if not path.is_file():
        raise ValueError('Нет снимка биржевых фильтров для этой пары')
    rules=json.loads(path.read_text(encoding='utf-8'))
    settings=simulation.normalize({**settings,**rules['rules'],
                                   'base_asset':instrument['base_asset'],'quote_asset':instrument['quote_asset']})
    digest=hashlib.sha256(json.dumps(bars,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    if data.get('expected_data_sha256') and digest!=data['expected_data_sha256']:
        raise ValueError('Исходные котировки изменились; повторите оптимизацию на текущих данных')
    code=hashlib.sha256()
    # The coordinator does not change candidate fitness. Keep it out of this
    # fingerprint so orchestration fixes do not invalidate saved evaluations.
    for name in ('simulation.py','experiments.py','search.py','genetic.py'):
        file=market.ROOT/'app'/name
        if file.is_file():code.update(file.read_bytes())
    manifest=dict(venue=venue,symbol=symbol,start=start,end=end,base_seconds=bars[0]['seconds'],
                  bars=len(bars),candles_sha256=digest,code_sha256=code.hexdigest(),rules=rules,
                  evaluation_sha256=hashlib.sha256((market.ROOT/'app'/'simulation.py').read_bytes()).hexdigest(),
                  evaluation_protocol=1,
                  source='Local immutable OHLCV archive',model=simulation.VERSION)
    return bars,settings,manifest


def values(spec,integer=False):
    try:
        lo,hi,step=(D(str(spec[k])) for k in ('min','max','step'))
    except (InvalidOperation,KeyError,TypeError) as exc:
        raise ValueError('Укажите от / до / шаг для каждого параметра') from exc
    if not all(x.is_finite() and math.isfinite(float(x)) for x in (lo,hi,step)) or step<=0 or hi<lo:
        raise ValueError('Диапазон: до >= от, шаг > 0, только конечные числа')
    if integer and any(x!=x.to_integral_value() for x in (lo,hi,step)):
        raise ValueError('Число сеток и его шаг должны быть целыми')
    count=int((hi-lo)//step)+1
    if count>1000:
        raise ValueError('Слишком много значений одного параметра')
    return [int(lo+i*step) if integer else float(lo+i*step) for i in range(count)]


def parameter_grid(ranges):
    from . import search
    space=search.Space(ranges)
    if space.count>MAX_COMBINATIONS:
        raise ValueError(f'Комбинаций {space.count}; максимум {MAX_COMBINATIONS}. Увеличьте шаг или сузьте диапазоны')
    return [space.parameters(index) for index in range(space.count)]


def optimize(bars,settings,ranges,rank_by='total_pnl',holdout_pct=0,progress=lambda done,total:None,cancel=lambda:False,
             options=None,prior_rows=None,status=lambda info:None,prior_state=None,checkpoint=None,execution_monitor=None):
    if rank_by not in SORTS:
        raise ValueError('Неизвестный критерий оптимизации')
    from . import search
    combinations=parameter_grid(ranges) if options is None else None
    space=search.Space(ranges) if options is not None else None
    if combinations is not None and len(combinations)*len(bars)>MAX_WORK:
        raise ValueError('Слишком большая задача: уменьшите период или число комбинаций (лимит 40 млн свеча×вариант)')
    holdout_pct=simulation.number(holdout_pct,'Проверочная часть',0,40)
    train,holdout=bars,[]
    if holdout_pct:
        # A midnight split can be represented by the existing calendar inputs.
        cutoff=int((bars[0]['t']+(bars[-1]['t']+bars[-1]['seconds']-bars[0]['t'])*(1-holdout_pct/100))//86400*86400)
        split=bisect_left([b['t'] for b in bars],cutoff)
        train,holdout=bars[:split],bars[split:]
        if not train or not holdout or cutoff<=bars[0]['t']:
            raise ValueError('Для проверочного отрезка нужен период хотя бы в несколько полных дней')
    rows=[];search_info=None
    if options is not None:
        controls=search.normalize_options(options)
        context=dict(settings=settings,ranges=ranges,rank_by=rank_by,holdout_pct=holdout_pct,
                     actual_holdout_pct=len(holdout)/len(bars)*100,training_start=train[0]['t'],
                     training_end=train[-1]['t']+train[-1]['seconds'],holdout_best=None,
                     holdout_skipped=bool(holdout),selection='in_sample_only',
                     note='Накопленные оценки на обучающем периоде; проверочный отрезок не используется для отбора.')
        def save(rows,info):
            if checkpoint is not None:checkpoint(rows,info,context)
        with ExitStack() as resources:
            backend=None;backends=[]
            if controls['workers']!=1 or controls['use_remote'] or not controls['use_local']:
                from .execution import Snapshot,LocalPool
                snapshot=resources.enter_context(Snapshot.create(train))
                if controls['use_local']:
                    workers=controls['workers'] or min(8,max(1,(os.cpu_count() or 2)-2))
                    backends.append(resources.enter_context(LocalPool(snapshot.path,settings,workers)))
                if controls['use_remote']:
                    from .compute_registry import Registry
                    from .remote_execution import RemotePool
                    from .compute_dispatch import RegisteredBackend
                    registry=Registry();nodes=registry.enabled_nodes()
                    if not nodes:raise ValueError('Нет включённых сетевых агентов; добавьте узел во вкладке «Агенты»')
                    for node in nodes:
                        pool=resources.enter_context(RemotePool(node,snapshot.path,settings))
                        backends.append(RegisteredBackend(pool,registry,node))
                if len(backends)==1:backend=backends[0]
                else:
                    from .compute_dispatch import MixedPool
                    backend=resources.enter_context(MixedPool(backends))
            if backend is None and execution_monitor is not None:
                from .execution import InlinePool
                backend=resources.enter_context(InlinePool(train,settings,evaluator=simulate))
            if execution_monitor is not None:execution_monitor(backend.stats)
            rows,search_info=search.evaluate(space,lambda p,stop:simulate(train,{**settings,**p},details=False,cancel=stop),
                                            rank_by,SORTS[rank_by],controls,progress,cancel,prior_rows,status,
                                            batch_run=backend.evaluate if backend else None,prior_state=prior_state,checkpoint=save)
            search_info['execution']=backend.stats() if backend else dict(mode='serial',capacity=1,worker_pids=[])
    else:
        for index,parameters in enumerate(combinations):
            if cancel():raise Cancelled('Оптимизация отменена')
            try:
                run=simulate(train,{**settings,**parameters},details=False,cancel=cancel)
                row=dict(id=index+1,parameters=parameters,valid=True,metrics=run['metrics'],error=None)
            except ValueError as exc:
                row=dict(id=index+1,parameters=parameters,valid=False,metrics=None,error=str(exc))
            rows.append(row);progress(index+1,len(combinations))
    valid=[r for r in rows if r['valid']]
    best=sorted(valid,key=lambda r:(-r['metrics'][rank_by] if SORTS[rank_by] else r['metrics'][rank_by],r['id']))[0] if valid else None
    holdout_best=None
    holdout_skipped=bool(holdout and search_info and search_info['stop_reason'] in ('cancelled','time_limit'))
    if best and holdout and not holdout_skipped:
        try:
            status({'stage':'holdout'})
            deadline=time.perf_counter()+max(0,search_info['time_limit_seconds']-search_info['elapsed_seconds']) if search_info else None
            holdout_best=simulate(holdout,{**settings,**best['parameters']},details=False,
                                  cancel=lambda:cancel() or (deadline is not None and time.perf_counter()>=deadline))
        except (ValueError,Cancelled) as exc:
            holdout_best=dict(error=str(exc),metrics=None,start=holdout[0]['t'],end=holdout[-1]['t']+holdout[-1]['seconds'])
    return dict(rows=rows,best_id=best['id'] if best else None,rank_by=rank_by,ranges=ranges,search=search_info,
                holdout_skipped=holdout_skipped,
                combinations=len(rows),valid_count=len(valid),settings=settings,holdout_pct=holdout_pct,
                actual_holdout_pct=len(holdout)/len(bars)*100,
                training_start=train[0]['t'],training_end=train[-1]['t']+train[-1]['seconds'],
                holdout_best=holdout_best,selection='in_sample_only',
                note='Лучший в выбранной обучающей выборке; не прогноз. Проверочная часть не участвует в выборе.' if holdout else
                     'Исследовательский перебор на всей выборке. Независимая проверка не выполнялась.')
