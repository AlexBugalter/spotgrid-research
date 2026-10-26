from pathlib import Path
import tempfile
import threading
import time
import unittest
from app.research import Research
from app.compute_agent import AgentService


class LiveComputeTests(unittest.TestCase):
    def test_monitor_does_not_change_serial_search_rows_or_selection(self):
        from app import experiments
        from test_simulation import bars,config
        source=bars([(105,115,95,105)]*40)
        ranges=dict(lower=dict(min=85,max=90,step=5),upper=dict(min=125,max=130,step=5),intervals=dict(min=4,max=6,step=2))
        for method in ('full','adaptive','genetic'):
            with self.subTest(method=method):
                options=dict(method=method,workers=1,max_trials=6,time_limit_seconds=30)
                expected=experiments.optimize(source,config(),ranges,options=options)
                providers=[]
                observed=experiments.optimize(source,config(),ranges,options=options,execution_monitor=providers.append)
                self.assertEqual(observed['rows'],expected['rows'])
                self.assertEqual(observed['best_id'],expected['best_id'])
                self.assertEqual(providers[0]()['workers'][0]['completed'],len(observed['rows']))

    def test_research_exposes_live_provider_and_keeps_final_summary(self):
        with tempfile.TemporaryDirectory() as folder:
            research=Research(None,Path(folder));jid='a'*32
            research.jobs[jid]=dict(id=jid,kind='optimization',status='running',symbol='BTCUSDT',created_at='2026-10-26')
            value=dict(mode='local',capacity=2,completed=0,workers=[dict(slot=1,state='running')])
            research.attach_execution(jid,lambda:dict(value))
            self.assertEqual(research.execution_snapshot()['execution']['completed'],0)
            value['completed']=4
            self.assertEqual(research.execution_snapshot()['execution']['completed'],4)
            research.freeze_execution(jid)
            research.jobs[jid]['status']='done';value['completed']=999
            final=research.execution_snapshot()
            self.assertEqual(final['execution']['completed'],4)
            self.assertEqual(final['job_status'],'done')

    def test_remote_status_uses_real_worker_states_instead_of_marking_every_slot_busy(self):
        with tempfile.TemporaryDirectory() as folder:
            service=AgentService(folder,'test-secret-for-monitoring',2)
            class Pool:
                def stats(self):return dict(workers=[dict(slot=1,pid=101,state='running'),dict(slot=2,pid=102,state='idle')],worker_pids=[101,102])
            service._pool=Pool();service.active='sample';service._live_attempt='sample'
            service.attempts['sample']=dict(status='running',rows=[],stats={},attempt='sample')
            states=[w['state'] for w in service.status()['workers']]
            self.assertEqual(states,['running','idle'])
            self.assertEqual(service.poll('sample')['stats']['workers'][0]['pid'],101)

    def test_remote_pool_receives_live_samples_before_first_result_and_preserves_metrics(self):
        from app.compute_agent import create_server
        from app.execution import Snapshot
        from app.remote_execution import RemotePool
        from test_simulation import bars,config
        with tempfile.TemporaryDirectory() as folder:
            service=AgentService(Path(folder)/'agent','test-secret-for-live-observations',1)
            http=create_server('127.0.0.1',0,service)
            server_thread=threading.Thread(target=http.serve_forever,daemon=True);server_thread.start()
            node=dict(url=f'http://127.0.0.1:{http.server_port}',token='test-secret-for-live-observations',slots=1)
            try:
                with Snapshot.create(bars([(105,115,95,105)]*90000),folder) as snapshot:
                    with RemotePool(node,snapshot.path,config()) as pool:
                        rows=[];errors=[]
                        def run():
                            try:rows.extend(pool.evaluate([dict(id=1,parameters={})]))
                            except Exception as exc:errors.append(exc)
                        thread=threading.Thread(target=run);thread.start();observed=False;states=set()
                        deadline=time.monotonic()+15
                        while thread.is_alive() and time.monotonic()<deadline:
                            snapshot=pool.stats();states.add(str([(w['state'],w['progress_pct']) for w in snapshot['workers']]))
                            if any(w['state']=='running' for w in snapshot['workers']):observed=True;break
                            time.sleep(.02)
                        thread.join(20)
                        self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
                        self.assertTrue(rows[0]['valid'],rows[0].get('error'))
                        self.assertTrue(observed,str((states,pool.stats())))
                        self.assertEqual(pool.stats()['workers'][0]['completed'],1)
            finally:
                http.shutdown();http.server_close();service.close();server_thread.join(3)


if __name__=='__main__':unittest.main()
