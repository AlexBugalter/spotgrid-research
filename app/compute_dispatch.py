"""Coordinator-thread result acceptance over local and LAN execution backends."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import queue
import threading
import time


class RegisteredBackend:
    """Recheck pause/removal between packets without interrupting accepted work."""
    def __init__(self,backend,registry,node):
        self.backend=backend;self.registry=registry;self.node=dict(node);self.capacity=backend.capacity
    def evaluate(self,*args,**kwargs):
        node=next((n for n in self.registry.list() if n['id']==self.node['id']),None)
        if node is None or not node['enabled']:
            raise RuntimeError('Сетевой узел приостановлен или удалён')
        return self.backend.evaluate(*args,**kwargs)
    def stats(self):
        return {**self.backend.stats(),'mode':'remote','name':self.node['name'],'id':self.node['id'],'url':self.node['url']}


class MixedPool:
    def __init__(self,backends):
        self.backends=list(backends)
        if not self.backends:raise ValueError('Нет доступных вычислительных исполнителей')
        self.capacity=sum(b.capacity for b in self.backends)
        self.failed=set();self._closed=False;self._evaluating=False;self._stop=None

    def __enter__(self):return self
    def __exit__(self,*_):self.close()
    def close(self):
        self._closed=True
        if self._stop:self._stop.set()

    def stats(self):
        nodes=[b.stats() for b in self.backends]
        for i,node in enumerate(nodes):
            if i in self.failed:node['state']='offline'
        return dict(mode='distributed',capacity=self.capacity,failed_backends=len(self.failed),
                    worker_pids=sorted({pid for n in nodes for pid in n.get('worker_pids',[])}),nodes=nodes)

    def evaluate(self,tasks,cancel=lambda:False,remaining_seconds=120,on_result=None):
        if self._closed or self._evaluating:raise RuntimeError('Диспетчер закрыт или уже выполняет пакет')
        tasks=list(tasks);pending=deque(tasks);accepted={};expected={t['id']:t for t in tasks}
        if len(expected)!=len(tasks):raise ValueError('Повторяющиеся задания в пакете')
        if remaining_seconds<=0 or cancel():return []
        deadline=time.monotonic()+remaining_seconds;events=queue.Queue();busy={}
        self._stop=threading.Event();self._evaluating=True
        threads=ThreadPoolExecutor(max_workers=len(self.backends),thread_name_prefix='spotgrid-node')

        def receive(row):
            task=expected.get(row.get('id'))
            if task is None or row.get('parameters')!=task['parameters']:
                raise RuntimeError('Узел вернул чужую комбинацию')
            old=accepted.get(row['id'])
            if old is not None:
                if old!=row:raise RuntimeError('Узлы вернули разные оценки одной комбинации')
                return
            accepted[row['id']]=row
            if on_result:on_result(row)

        def work(index,chunk):
            rows=[];error=None
            try:
                rows=self.backends[index].evaluate(chunk,cancel=self._stop.is_set,
                    remaining_seconds=max(0,deadline-time.monotonic()),
                    on_result=lambda row:events.put(('row',index,row)))
            except Exception as exc:
                rows=getattr(exc,'completed',[]);error=type(exc).__name__
            finally:events.put(('done',index,(rows,error)))

        def assign():
            for index,backend in enumerate(self.backends):
                if index in self.failed or index in busy or not pending or self._stop.is_set():continue
                chunk=[pending.popleft() for _ in range(min(backend.capacity,len(pending)))]
                busy[index]=chunk;threads.submit(work,index,chunk)

        try:
            assign()
            while busy or pending:
                if cancel() or time.monotonic()>=deadline:self._stop.set()
                if not busy:
                    if self._stop.is_set():break
                    raise RuntimeError('Все вычислительные узлы недоступны; завершённые оценки сохранены')
                try:kind,index,value=events.get(timeout=.05)
                except queue.Empty:continue
                if kind=='row':receive(value)
                else:
                    rows,error=value
                    for row in rows:receive(row)
                    chunk=busy.pop(index)
                    missing=[t for t in chunk if t['id'] not in accepted]
                    if error or (missing and not self._stop.is_set()):self.failed.add(index)
                    if not self._stop.is_set():pending.extendleft(reversed(missing))
                    assign()
        finally:
            self._stop.set()
            threads.shutdown(wait=True,cancel_futures=True)
            # Completions racing cancellation are real completed work; accept
            # them on the coordinator thread before returning to search/cache.
            while not events.empty():
                kind,index,value=events.get_nowait()
                if kind=='row':receive(value)
                else:
                    for row in value[0]:receive(row)
            self._evaluating=False
        return [accepted[t['id']] for t in tasks if t['id'] in accepted]
