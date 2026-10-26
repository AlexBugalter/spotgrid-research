import tempfile
import queue
import threading
import time
import unittest

from app.worker_monitor import WorkerLedger


class WorkerMonitorTests(unittest.TestCase):
    def test_rapid_passes_remain_distinct_when_system_clock_has_coarse_resolution(self):
        from unittest.mock import patch
        from app.worker_monitor import WorkerReporter
        ledger=WorkerLedger();reporter=WorkerReporter(ledger.observe,cpu_clock=lambda:0.)
        with patch('app.worker_monitor.time.monotonic',return_value=10.):
            for task in range(20):
                reporter.start(task,100);reporter.emit('done')
            worker=ledger.snapshot()[0]
        self.assertEqual((worker['assigned'],worker['completed']),(20,20))

    def test_two_stats_readers_cannot_reorder_start_and_done_messages(self):
        from app.execution import LocalPool
        pool=LocalPool('not-used',{},1);pool._telemetry=queue.Queue()
        pool._telemetry.put(self.event('start',10,2));pool._telemetry.put(self.event('done',11,3))
        entered=threading.Event();release=threading.Event();second_done=threading.Event()
        observe=pool._ledger.observe
        def stalled(event):
            if event['phase']=='start':entered.set();release.wait(2)
            observe(event)
        pool._ledger.observe=stalled
        first=threading.Thread(target=pool._drain_telemetry);first.start()
        self.assertTrue(entered.wait(2))
        def second_reader():pool._drain_telemetry();second_done.set()
        second=threading.Thread(target=second_reader);second.start()
        second_done.wait(.1);release.set();first.join(2);second.join(2)
        worker=pool._ledger.snapshot()[0]
        self.assertEqual((worker['state'],worker['assigned'],worker['completed']),('idle',1,1))

    def test_unknown_remote_sample_age_remains_unknown(self):
        from types import SimpleNamespace
        from app.remote_execution import RemotePool
        from app.worker_monitor import remote_workers
        pool=RemotePool.__new__(RemotePool)
        pool._stats=dict(workers=remote_workers([dict(slot=1,pid=101,state='running',cpu_pct=99)]))
        pool._workers_at=pool._contact_at=time.monotonic()
        pool.client=SimpleNamespace(sent_bytes=0,received_bytes=0)
        self.assertIsNone(pool.stats()['workers'][0]['age_seconds'])

    def test_remote_measurements_are_whitelisted_and_nonfinite_values_rejected(self):
        from app.worker_monitor import remote_workers
        data=[dict(slot=1,pid=101,state='running',cpu_pct=50,token='never-expose-this')]
        self.assertNotIn('token',remote_workers(data)[0])
        data[0]['cpu_pct']=float('nan')
        with self.assertRaises(ValueError):remote_workers(data)
        with self.assertRaises(ValueError):remote_workers('bad')
    def event(self, phase, clock, cpu, token=1, **extra):
        return dict(phase=phase, pid=101, task_id=7, token=token, clock=clock,
                    cpu=cpu, stamp=1000+clock, processed=0, total=100, **extra)

    def test_progress_cpu_and_counters_are_observed_separately_from_results(self):
        ledger=WorkerLedger()
        ledger.observe(self.event('start',10,2))
        event=self.event('progress',12,3);event['processed']=50
        ledger.observe(event)
        worker=ledger.snapshot()[0]
        self.assertEqual((worker['state'],worker['assigned'],worker['completed']),('running',1,0))
        self.assertEqual(worker['progress_pct'],50)
        self.assertAlmostEqual(worker['cpu_pct'],50)
        ledger.observe(self.event('done',14,4))
        worker=ledger.snapshot()[0]
        self.assertEqual((worker['state'],worker['completed']),('idle',1))
        self.assertIsNone(worker['cpu_pct'])
        self.assertEqual(worker['last_task_id'],7)

    def test_late_events_cannot_resurrect_an_old_pass_and_cancel_is_not_completion(self):
        ledger=WorkerLedger()
        ledger.observe(self.event('start',10,2))
        ledger.observe(self.event('done',11,3))
        ledger.observe(self.event('start',12,3,token=2))
        ledger.observe(self.event('progress',11,3,token=1))
        ledger.interrupt('cancelled')
        worker=ledger.snapshot()[0]
        self.assertEqual((worker['assigned'],worker['completed'],worker['cancelled']),(2,1,1))
        self.assertEqual(worker['state'],'cancelled')

    def test_real_spawned_workers_publish_progress_before_any_candidate_completes(self):
        from app.execution import LocalPool,Snapshot
        from test_simulation import bars,config
        source=bars([(105,115,95,105)]*120000)
        tasks=[dict(id=i+1,parameters={}) for i in range(4)]
        with tempfile.TemporaryDirectory() as folder, Snapshot.create(source,folder) as snapshot:
            with LocalPool(snapshot.path,config(),2) as pool:
                result=[];errors=[]
                def run():
                    try:result.extend(pool.evaluate(tasks))
                    except Exception as exc:errors.append(exc)
                thread=threading.Thread(target=run);thread.start()
                observed=False;deadline=time.monotonic()+12
                while thread.is_alive() and time.monotonic()<deadline:
                    workers=pool.stats().get('workers',[])
                    if any(w['state']=='running' and w['progress_pct']<100 for w in workers):
                        observed=True;break
                    time.sleep(.02)
                thread.join(20)
                self.assertFalse(thread.is_alive())
                self.assertEqual(errors,[])
                self.assertTrue(observed,str((pool.stats()['workers'],[(r['valid'],r['error']) for r in result])))
                self.assertEqual(len(result),4)
                self.assertEqual(sum(w['completed'] for w in pool.stats()['workers']),4)


if __name__=='__main__':unittest.main()
