import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from app import experiments,simulation
from app.research import Research
from test_simulation import bars,config


class CheckpointRecoveryTests(unittest.TestCase):
    def test_infrastructure_failure_flushes_recent_completed_rows_before_recovery(self):
        settings=simulation.normalize(config());source=bars([(105,115,95,105)]*3)
        payload=dict(settings=settings,start=0,end=180,ranges={
            'lower':{'min':90,'max':93,'step':1},'upper':{'min':130,'max':130,'step':1},
            'intervals':{'min':3,'max':3,'step':1}},search=dict(method='full',max_trials=4,workers=1))
        calls=[0];original=experiments.simulate
        def fail_after_two(data,settings,**kw):
            calls[0]+=1
            if calls[0]==3:raise RuntimeError('Executor disconnected after two accepted rows')
            return original(data,settings,**kw)
        with tempfile.TemporaryDirectory() as folder:
            research=Research(None,Path(folder));jid='d'*32
            research.jobs[jid]=dict(id=jid,kind='optimization',status='running',created_at='test',done=0,total=4)
            research.cancel_flags[jid]=threading.Event()
            with patch.object(experiments,'prepare',return_value=(source,settings,{})),patch.object(experiments,'simulate',fail_after_two):
                research.run(jid,payload)
            saved=research.result(jid)
            self.assertEqual(len(saved['rows']),2)
            self.assertEqual(saved['search']['stop_reason'],'interrupted')

    def test_interrupted_job_recovers_only_checkpointed_complete_evaluations(self):
        jid='f'*32
        with tempfile.TemporaryDirectory() as folder:
            research=Research(None,Path(folder))
            meta=dict(id=jid,kind='optimization',status='running',created_at='test',done=0,total=20)
            research.write(research.path(jid,'.meta.json'),meta)
            result=dict(id=jid,kind='optimization',rows=[dict(id=1,parameters={},valid=True,
                metrics={'total_pnl':3},error=None)],manifest={},settings={},ranges={},rank_by='total_pnl',
                search=dict(method='genetic',evaluated=1,new_evaluated=1,reused=0,space_count=20,
                            state={'version':1,'pending':[1,2]}),holdout_best=None)
            research.write(research.path(jid,'.checkpoint.json'),result)
            restarted=Research(None,Path(folder));restarted.recover()
            self.assertEqual(restarted.get(jid)['status'],'done')
            saved=restarted.result(jid)
            self.assertEqual(saved['rows'],result['rows'])
            self.assertEqual(saved['search']['stop_reason'],'interrupted')
            self.assertFalse(saved['search']['exhaustive'])
            self.assertEqual(saved['combinations'],1)
            self.assertFalse(restarted.path(jid,'.checkpoint.json').exists())

    def test_invalid_checkpoint_does_not_fabricate_finished_result(self):
        jid='e'*32
        with tempfile.TemporaryDirectory() as folder:
            research=Research(None,Path(folder))
            research.write(research.path(jid,'.meta.json'),dict(id=jid,kind='optimization',status='running',created_at='test'))
            research.path(jid,'.checkpoint.json').write_text('{broken',encoding='utf-8')
            restarted=Research(None,Path(folder));restarted.recover()
            self.assertEqual(restarted.get(jid)['status'],'interrupted')
            self.assertFalse(restarted.path(jid).exists())

    def test_real_job_checkpoints_and_resumes_generation_state(self):
        settings=simulation.normalize(config());source=bars([(105,115,95,105)]*3)
        payload=dict(settings=settings,start=0,end=180,
                     ranges={'lower':{'min':90,'max':99,'step':1},'upper':{'min':130,'max':130,'step':1},
                             'intervals':{'min':3,'max':6,'step':1}},
                     search=dict(method='genetic',population_size=6,max_trials=7,workers=1,time_limit_seconds=30))
        manifest=dict(start=0,end=180,base_seconds=60,candles_sha256='same',code_sha256='same')
        with tempfile.TemporaryDirectory() as folder:
            research=Research(None,Path(folder))
            with patch.object(experiments,'prepare',return_value=(source,settings,manifest)):
                for jid in ('a'*32,'b'*32):
                    research.jobs[jid]=dict(id=jid,kind='optimization',status='running',created_at=jid,done=0,total=7)
                    research.cancel_flags[jid]=threading.Event()
                    research.run(jid,payload)
            first=research.result('a'*32);second=research.result('b'*32)
            self.assertEqual(second['search']['reused'],7)
            direct=experiments.optimize(source,settings,payload['ranges'],options={**payload['search'],'max_trials':14})
            self.assertEqual(second['rows'],direct['rows'])
            self.assertFalse(research.path('b'*32,'.checkpoint.json').exists())


if __name__=='__main__':unittest.main()
