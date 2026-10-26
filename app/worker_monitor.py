"""Best-effort execution observations; never candidate fitness or search state."""
from functools import lru_cache
import math
import os
import platform
import queue
import threading
import time


@lru_cache(maxsize=1)
def hardware_info():
    processor=platform.processor() or platform.machine()
    memory=None
    if os.name=='nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
                processor=winreg.QueryValueEx(key,'ProcessorNameString')[0].strip()
        except OSError:
            pass
        try:
            import ctypes
            class Memory(ctypes.Structure):
                _fields_=[('length',ctypes.c_ulong),('load',ctypes.c_ulong)]+[(name,ctypes.c_ulonglong) for name in
                    ('physical','available','pagefile','available_pagefile','virtual','available_virtual','extended')]
            value=Memory();value.length=ctypes.sizeof(value)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(value)):
                memory=value.physical
        except (AttributeError,OSError):
            pass
    else:
        try:memory=os.sysconf('SC_PAGE_SIZE')*os.sysconf('SC_PHYS_PAGES')
        except (ValueError,OSError,AttributeError):pass
    return dict(hostname=platform.node(),processor=processor,memory_bytes=memory,
                logical_processors=os.cpu_count() or 1)


class WorkerLedger:
    def __init__(self):
        self.lock=threading.RLock()
        self.workers={}

    def new_generation(self):
        with self.lock:self.workers.clear()

    def observe(self,event):
        if type(event.get('pid')) is not int or event['pid']<=0:return
        phase=event.get('phase')
        if phase not in ('ready','start','progress','done','cancelled','error'):return
        with self.lock:
            pid=event['pid'];row=self.workers.get(pid)
            if row is None:
                row=dict(slot=len(self.workers)+1,pid=pid,state='idle',assigned=0,completed=0,
                         cancelled=0,failed=0,task_id=None,last_task_id=None,processed=0,total=0,
                         cpu_pct=None,_token=-1.,_clock=event['clock'],_cpu=event['cpu'],
                         _started=None,_elapsed=0.,_terminal=False)
                self.workers[pid]=row
            token=event.get('token',0.)
            if token<row['_token'] or (phase=='ready' and row['assigned']):return
            if phase=='start':
                if token==row['_token']:return
                row.update(state='running',task_id=event['task_id'],last_task_id=event['task_id'],
                           processed=0,total=event['total'],cpu_pct=None,_token=token,
                           _started=event['clock'],_elapsed=0.,_terminal=False)
                row['assigned']+=1
            elif phase!='ready' and (token!=row['_token'] or row['_terminal']):return
            dt=event['clock']-row['_clock']
            if phase!='start' and dt>=.05 and row['state']=='running':
                row['cpu_pct']=max(0.,min(100.,(event['cpu']-row['_cpu'])/dt*100))
            row.update(_clock=event['clock'],_cpu=event['cpu'],processed=event.get('processed',row['processed']),
                       total=event.get('total',row['total']))
            if row['_started'] is not None:row['_elapsed']=max(0.,event['clock']-row['_started'])
            if phase in ('done','cancelled','error'):
                row['_terminal']=True;row['task_id']=None;row['cpu_pct']=None
                row['state']='idle' if phase=='done' else phase
                row[{'done':'completed','cancelled':'cancelled','error':'failed'}[phase]]+=1

    def interrupt(self,state='cancelled',close=False):
        with self.lock:
            for row in self.workers.values():
                if row['state']=='running':
                    row['_elapsed']=max(row['_elapsed'],time.monotonic()-row['_started'])
                    row.update(state=state,cpu_pct=None,task_id=None,_terminal=True)
                    row['cancelled' if state=='cancelled' else 'failed']+=1
                elif close and row['state']=='idle':row['state']='stopped'

    def snapshot(self):
        clock=time.monotonic()
        with self.lock:
            rows=[]
            for row in self.workers.values():
                clean={k:v for k,v in row.items() if not k.startswith('_')}
                clean.update(progress_pct=max(0.,min(100.,row['processed']/row['total']*100)) if row['total'] else None,
                             elapsed_seconds=max(0.,clock-row['_started']) if row['state']=='running' else row['_elapsed'],
                             age_seconds=max(0.,clock-row['_clock']))
                rows.append(clean)
            return rows


class WorkerReporter:
    """Throttle progress to 2 Hz; a full telemetry channel must not stall work."""
    def __init__(self,sink,cpu_clock=time.process_time):
        self.sink=sink;self.cpu_clock=cpu_clock
        self.token=0;self.task_id=None;self.processed=self.total=0;self.last=0.

    def emit(self,phase):
        if self.sink is None:return
        clock=time.monotonic()
        event=dict(phase=phase,pid=os.getpid(),task_id=self.task_id,token=self.token,
                   clock=clock,cpu=self.cpu_clock(),processed=self.processed,total=self.total)
        try:
            if callable(self.sink):self.sink(event)
            else:self.sink.put_nowait(event)
        except (queue.Full,BrokenPipeError,EOFError,OSError,ValueError):
            pass
        self.last=clock

    def start(self,task_id,total):
        self.token+=1;self.task_id=task_id
        self.processed=0;self.total=total;self.emit('start')

    def progress(self,done,total):
        self.processed=done;self.total=total
        if done==total or time.monotonic()-self.last>=.5:self.emit('progress')


def remote_workers(value):
    """Whitelist bounded numeric observations from an untrusted LAN peer."""
    if not isinstance(value,list) or len(value)>61:raise ValueError('Invalid worker observations')
    result=[];slots=set();pids=set()
    for item in value:
        if not isinstance(item,dict):raise ValueError('Invalid worker observation')
        slot=item.get('slot');pid=item.get('pid');state=item.get('state')
        if (type(slot) is not int or not 1<=slot<=61 or slot in slots or type(pid) is not int or
                pid<=0 or pid in pids or state not in ('idle','running','stopped','cancelled','error')):
            raise ValueError('Invalid worker identity or state')
        slots.add(slot);pids.add(pid);row=dict(slot=slot,pid=pid,state=state)
        for field in ('assigned','completed','cancelled','failed','processed','total'):
            number=item.get(field,0)
            if type(number) is not int or number<0:raise ValueError('Invalid worker counter')
            row[field]=number
        for field in ('task_id','last_task_id'):
            number=item.get(field)
            if number is not None and (type(number) is not int or number<0):raise ValueError('Invalid worker task')
            row[field]=number
        for field in ('progress_pct','cpu_pct','elapsed_seconds','age_seconds'):
            number=item.get(field)
            if number is not None and (type(number) not in (int,float) or not math.isfinite(number) or number<0 or
                                      (field.endswith('_pct') and number>100)):
                raise ValueError('Invalid worker measurement')
            row[field]=number
        result.append(row)
    return result


def remote_hardware(value):
    if not isinstance(value,dict):return {}
    result={k:value[k][:200] for k in ('hostname','processor') if isinstance(value.get(k),str)}
    for key in ('memory_bytes','logical_processors'):
        if type(value.get(key)) is int and value[key]>0:result[key]=value[key]
    return result
