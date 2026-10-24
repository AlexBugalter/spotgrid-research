"""Reproducible bounded search; every candidate uses the unchanged simulator."""
import itertools
import math
import random
import time

from .simulation import Cancelled

CORE_KEYS=('lower','upper','intervals')
PRICE_KEYS=('trigger_price','take_profit','stop_loss')
OPTIONAL_KEYS=(*PRICE_KEYS,'sell_all_on_stop')
ALLOWED_KEYS=(*CORE_KEYS,*OPTIONAL_KEYS)
MAX_SPACE=500_000
MAX_ROWS=100_000


def normalize_options(options):
    source=options or {}
    if not isinstance(source,dict):raise ValueError('Некорректные настройки поиска')
    method=source.get('method','adaptive')
    if method not in ('adaptive','full','genetic'):raise ValueError('Неизвестный метод поиска')
    result={'method':method}
    for key,default,lo,hi in [('max_trials',1000,1,10000),('time_limit_seconds',120,1,1800),('seed',42,0,4294967295)]:
        try:value=float(source.get(key,default))
        except (TypeError,ValueError):raise ValueError('Некорректный бюджет поиска') from None
        if not math.isfinite(value) or value!=int(value) or not lo<=value<=hi:
            raise ValueError(f'{key}: нужно целое число от {lo} до {hi}')
        result[key]=int(value)
    if method=='genetic':
        try:
            population=float(source.get('population_size',40));mutation=float(source.get('mutation_rate',.2))
        except (TypeError,ValueError):raise ValueError('Некорректные параметры генетического поиска') from None
        if not math.isfinite(population) or population!=int(population) or not 4<=population<=200:
            raise ValueError('Размер популяции: целое число от 4 до 200')
        if not math.isfinite(mutation) or not 0<=mutation<=1:raise ValueError('Вероятность мутации: от 0 до 1')
        result.update(population_size=int(population),mutation_rate=mutation)
    workers=source.get('workers',1)
    if isinstance(workers,bool) or not isinstance(workers,int) or not 0<=workers<=61:
        raise ValueError('Число локальных агентов: целое от 0 (авто) до 61')
    use_remote=source.get('use_remote',False)
    if not isinstance(use_remote,bool):raise ValueError('use_remote должен быть логическим значением')
    use_local=source.get('use_local',True)
    if not isinstance(use_local,bool):raise ValueError('use_local должен быть логическим значением')
    if not use_local and not use_remote:raise ValueError('Включите локальных или сетевых агентов')
    result.update(workers=workers,use_remote=use_remote,use_local=use_local)
    return result


class Space:
    def __init__(self,ranges):
        from .experiments import values
        if not isinstance(ranges,dict):raise ValueError('Диапазоны поиска должны быть объектом')
        unknown=set(ranges)-set(ALLOWED_KEYS)-{'trailing_up'}
        if unknown:raise ValueError('Неизвестные параметры оптимизации: '+', '.join(sorted(unknown)))
        if ranges.get('trailing_up') not in (None,False):
            raise ValueError('Оптимизация Trailing Up недоступна: модель сдвига сетки ещё не подтверждена')
        missing=set(CORE_KEYS)-set(ranges)
        if missing:raise ValueError('Не заданы основные диапазоны: '+', '.join(sorted(missing)))
        self.keys=list(CORE_KEYS);self.parts=[]
        for key in CORE_KEYS:
            self.parts.append(values(ranges[key],key=='intervals'))
        for key in OPTIONAL_KEYS:
            spec=ranges.get(key)
            if spec is None:continue
            if key=='sell_all_on_stop':
                if spec is False:continue
                if spec is not True:raise ValueError('sell_all_on_stop должен быть логическим значением')
                self.keys.append(key);self.parts.append([False,True])
                continue
            if not isinstance(spec,dict) or set(spec)-{'min','max','step','include_disabled'}:
                raise ValueError(f'Некорректный диапазон {key}')
            include_disabled=spec.get('include_disabled',True)
            if not isinstance(include_disabled,bool):raise ValueError(f'{key}.include_disabled должен быть логическим значением')
            candidates=values(spec)
            self.keys.append(key);self.parts.append(([None] if include_disabled else [])+candidates)
        self.keys=tuple(self.keys)
        self.shape=tuple(map(len,self.parts));self.count=math.prod(self.shape)
        if self.count>MAX_SPACE:raise ValueError(f'Пространство больше {MAX_SPACE:,} комбинаций; сузьте диапазоны')

    def coords(self,index):
        if isinstance(index,bool) or not isinstance(index,int) or not 0<=index<self.count:
            raise ValueError('Индекс варианта вне пространства поиска')
        coordinates=[0]*len(self.shape)
        for dimension in range(len(self.shape)-1,-1,-1):
            index,coordinates[dimension]=divmod(index,self.shape[dimension])
        return tuple(coordinates)

    def index(self,coords):
        if len(coords)!=len(self.shape) or any(isinstance(value,bool) or not isinstance(value,int)
                                                or not 0<=value<self.shape[i] for i,value in enumerate(coords)):
            raise ValueError('Координаты варианта вне пространства поиска')
        index=0
        for value,size in zip(coords,self.shape):index=index*size+value
        return index

    def parameters(self,index):
        return {key:self.parts[d][i] for d,(key,i) in enumerate(zip(self.keys,self.coords(index)))}


def evaluate(space,run,rank_by,descending,options,progress,cancel,prior_rows=None,status=lambda info:None,
             batch_run=None,prior_state=None,checkpoint=lambda rows,info:None):
    """Select deterministically, dispatch independent evaluations, accept once.

    The same generation/stage barriers are used in serial and parallel modes.
    Completion order therefore never changes selection when the trial budget is
    fixed and time is sufficient. Only the coordinator mutates rows/seen/RNG.
    """
    opts=normalize_options(options);rows=list(prior_rows or [])
    if len(rows)>MAX_ROWS:raise ValueError('Слишком много сохранённых вариантов')
    seen=set()
    for row in rows:
        index=row['id']-1
        if index in seen or not 0<=index<space.count or row['parameters']!=space.parameters(index):
            raise ValueError('Сохранённые варианты не соответствуют диапазонам поиска')
        seen.add(index)
    reused=len(rows);budget=min(opts['max_trials'],space.count-reused,MAX_ROWS-reused)
    if budget<=0:raise ValueError('Все варианты уже проверены или достигнут предел 100 000 сохранённых строк')
    started=time.perf_counter();deadline=started+opts['time_limit_seconds'];reason='trial_limit'
    rng=random.Random(opts['seed']+reused);generation=None;running=0
    state=dict(prior_state or {})
    capacity=max(1,getattr(getattr(batch_run,'__self__',None),'capacity',1))
    width=min(128,capacity*2)

    def stopped():return cancel() or time.perf_counter()>=deadline

    def info(stage):
        elapsed=max(0.,time.perf_counter()-started);done=len(rows)-reused
        avg=elapsed/done if done else None
        result=dict(**opts,stage=stage,generation=generation,elapsed_seconds=elapsed,new_done=done,
                    reused=reused,space_count=space.count,evaluated=len(rows),new_evaluated=done,target=budget,
                    running=running,capacity=capacity,passes_per_minute=done/elapsed*60 if elapsed else 0,
                    estimated_remaining_seconds=min(max(0.,deadline-time.perf_counter()),avg*(budget-done)) if avg else None,
                    estimated_full_seconds=avg*(space.count-reused) if avg else None,
                    coverage_pct=len(rows)/space.count*100,exhaustive=len(rows)==space.count,
                    stop_reason=reason,generations=(generation+1) if generation is not None else None,
                    algorithm={'genetic':'genetic-elitist-batched-v2','full':'exhaustive-index-v1',
                               'adaptive':'coarse-random-neighbors-v2'}[opts['method']])
        if state:
            result['state']={**state,'pending':[i for i in state.get('pending',[]) if i not in seen]}
        return result

    def emit(stage):
        value=info(stage);status(value);return value

    def visit_many(indices,stage,target=None):
        nonlocal running
        target=budget if target is None else min(target,budget)
        selected=[];reserved=set()
        for index in indices:
            if index in seen or index in reserved:continue
            if len(rows)-reused+len(selected)>=target:break
            reserved.add(index);selected.append(index)
        for offset in range(0,len(selected),width):
            if stopped():raise Cancelled('Поиск остановлен')
            tasks=[dict(id=i+1,parameters=space.parameters(i),stage=stage) for i in selected[offset:offset+width]]
            if generation is not None:
                for task in tasks:task['generation']=generation
            expected={t['id']:t for t in tasks};completed={};prefix=len(rows);running=len(tasks);emit(stage)
            def accept(row):
                nonlocal running
                task=expected.get(row.get('id'))
                if task is None or row.get('parameters')!=task['parameters'] or not isinstance(row.get('valid'),bool):
                    raise RuntimeError('Исполнитель вернул результат другого задания')
                canonical={**task,'valid':row['valid'],'metrics':row.get('metrics'),'error':row.get('error')}
                if canonical['valid']:
                    metrics=canonical['metrics']
                    if (not isinstance(metrics,dict) or rank_by not in metrics
                            or isinstance(metrics[rank_by],bool) or not math.isfinite(metrics[rank_by])):
                        raise RuntimeError('Исполнитель вернул некорректные метрики')
                if task['id'] in completed:
                    if completed[task['id']]!=canonical:raise RuntimeError('Противоречивые ответы одного задания')
                    return
                completed[task['id']]=canonical;seen.add(task['id']-1)
                rows[prefix:]=[completed[t['id']] for t in tasks if t['id'] in completed]
                running=len(tasks)-len(completed);progress(len(rows)-reused,budget)
                value=emit(stage);checkpoint(rows,value)
            if batch_run is None:
                for task in tasks:
                    if stopped():raise Cancelled('Поиск остановлен')
                    try:
                        result=run(task['parameters'],stopped)
                    except ValueError as exc:
                        row={**task,'valid':False,'metrics':None,'error':str(exc)}
                    else:row={**task,'valid':True,'metrics':result['metrics'],'error':None}
                    accept(row)
            else:
                results=batch_run(tasks,cancel,remaining_seconds=max(0.,deadline-time.perf_counter()),on_result=accept)
                for row in results:accept(row)
                if len(completed)!=len(tasks):
                    if stopped():raise Cancelled('Поиск остановлен')
                    raise RuntimeError('Исполнитель не завершил выданные задания')
            running=0

    stage={'adaptive':'global','full':'full','genetic':'genetic'}[opts['method']]
    try:
        emit(stage)
        if opts['method']=='genetic':
            from . import genetic
            def fitness(row):
                score=(-1 if descending else 1)*row['metrics'][rank_by] if row['valid'] else 0
                return (not row['valid'],score,row['id'])
            for indices,generation in genetic.batches(space,rows,seen,rng,opts['population_size'],opts['mutation_rate'],fitness,stopped,state):
                visit_many(indices,'genetic')
                if len(rows)-reused>=budget:break
            if stopped() and len(rows)-reused<budget:raise Cancelled('Поиск остановлен')
        elif opts['method']=='full' or budget==space.count-reused:
            visit_many(range(space.count),'full')
        else:
            broad=max(1,int(budget*.6))
            width_axes=max(2,int((broad/2)**(1/max(1,len(space.shape)))))
            axes=[sorted({round(j*(n-1)/(min(n,width_axes)-1)) for j in range(min(n,width_axes))}) if n>1 else [0]
                  for n in space.shape]
            anchors=[space.index(c) for c in itertools.product(*axes)]
            anchors.append(space.index(tuple(n//2 for n in space.shape)))
            visit_many(itertools.chain(anchors,rng.sample(range(space.count),min(space.count,broad+reused+16))),
                       'global',broad)
            radii=sorted({1,*[max(1,n//divisor) for n in space.shape for divisor in (4,8,16,32)]},reverse=True)
            local_start=len(rows)-reused
            for scale,radius in enumerate(radii):
                stage_limit=local_start+math.ceil((budget-local_start)*(scale+1)/len(radii))
                valid=sorted((r for r in rows if r['valid']),key=fitness_key(rank_by,descending))[:12]
                neighbors=[]
                for winner in valid:
                    coordinates=space.coords(winner['id']-1)
                    for dimension in range(len(space.shape)):
                        for sign in (-1,1):
                            neighbor=list(coordinates);neighbor[dimension]+=sign*radius
                            if 0<=neighbor[dimension]<space.shape[dimension]:neighbors.append(space.index(neighbor))
                visit_many(neighbors,'local',stage_limit)
                if len(rows)-reused>=budget:break
            offset=rng.randrange(space.count)
            stride=rng.randrange(1,space.count)
            while math.gcd(stride,space.count)!=1:stride=(stride+1)%space.count or 1
            visit_many(((offset+j*stride)%space.count for j in range(space.count)),'global_fill')
    except Cancelled:
        reason='cancelled' if cancel() else 'time_limit'
    except Exception:
        running=0
        checkpoint(rows,{**info(stage),'stop_reason':'interrupted','checkpoint_final':True})
        raise
    if len(rows)==space.count:reason='exhausted'
    running=0
    result=emit(stage)
    checkpoint(rows,{**result,'checkpoint_final':True})
    return rows,result


def fitness_key(rank_by,descending):
    return lambda row:((-1 if descending else 1)*row['metrics'][rank_by],row['id'])
