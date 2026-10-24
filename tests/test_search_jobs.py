import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from app import experiments,simulation
from app.research import Research
from test_simulation import bars,config


class JobTests(unittest.TestCase):
    def setup_job(self,research,jid):
        research.jobs[jid]=dict(id=jid,kind='optimization',status='running',created_at='test',done=0,total=1)
        research.cancel_flags[jid]=threading.Event()

    def test_stop_and_resume_persist_rows_and_reject_changed_data(self):
        source=bars([(105,115,95,105)]*3);settings=simulation.normalize(config())
        manifest=dict(candles_sha256='unchanged',code_sha256='unchanged',start=0,end=180,base_seconds=60)
        ranges={'lower':{'min':90,'max':95,'step':1},'upper':{'min':130,'max':130,'step':1},'intervals':{'min':3,'max':4,'step':1}}
        payload=dict(settings=settings,start=0,end=180,ranges=ranges,search=dict(method='full',max_trials=2,time_limit_seconds=30))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as target:
            research=Research(None,Path(target));first='1'*32;second='2'*32;third='3'*32
            with patch.object(experiments,'prepare',return_value=(source,settings,manifest)):
                self.setup_job(research,first);research.run(first,payload)
                result=research.result(first)
                self.assertEqual(result['combinations'],2)
                self.assertFalse(result['search']['exhaustive'])
                self.assertEqual(research.chart(first,60,compact=True)['best_row']['id'],result['best_id'])
                self.assertNotIn('rows',research.chart(first,60,compact=True))
                self.assertEqual(len(research.rows(first)['rows']),2)
                self.setup_job(research,second);research.run(second,{**payload,'resume_from':first})
                resumed=research.result(second)
                self.assertEqual(resumed['search']['reused'],2)
                self.assertEqual(resumed['combinations'],4)
                self.assertEqual(resumed['rows'][:2],result['rows'])
            with patch.object(experiments,'prepare',return_value=(source,settings,{**manifest,'candles_sha256':'changed'})):
                self.setup_job(research,third);research.run(third,{**payload,'resume_from':first})
                self.assertEqual(research.get(third)['status'],'error')
                self.assertIn('Изменились',research.get(third)['message'])
            self.assertTrue(json.loads((Path(target)/(first+'.json')).read_text(encoding='utf-8'))['rows'])

    def test_repeated_identical_genetic_request_automatically_accumulates_new_variants(self):
        source=bars([(105,115,95,105)]*3);settings=simulation.normalize(config())
        manifest=dict(venue='binance',symbol='BTCUSDT',candles_sha256='same-candles',code_sha256='same-code',
                      model=simulation.VERSION,rules={},start=0,end=180,base_seconds=60)
        ranges={'lower':{'min':90,'max':95,'step':1},'upper':{'min':130,'max':130,'step':1},
                'intervals':{'min':3,'max':4,'step':1}}
        payload=dict(settings=settings,start=0,end=180,ranges=ranges,rank_by='total_pnl',holdout_pct=0,
                     search=dict(method='genetic',max_trials=2,time_limit_seconds=30,seed=7,
                                 population_size=4,mutation_rate=.2))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as target:
            research=Research(None,Path(target));first='a'*32;second='b'*32;third='c'*32
            with patch.object(experiments,'prepare',return_value=(source,settings,manifest)):
                self.setup_job(research,first);research.run(first,payload)
                first_result=research.result(first)
                self.setup_job(research,second);research.run(second,payload)
                second_result=research.result(second)
                self.setup_job(research,third);research.run(third,payload)
                third_result=research.result(third)
            self.assertEqual(first_result['search']['new_evaluated'],2)
            self.assertEqual(research.get(first)['continuation_key'],first_result['continuation_key'])
            self.assertEqual(second_result['search']['reused'],2)
            self.assertEqual(second_result['search']['new_evaluated'],2)
            self.assertEqual(second_result['resume_from'],first)
            self.assertEqual(third_result['search']['reused'],4)
            self.assertEqual(third_result['search']['new_evaluated'],2)
            self.assertEqual(third_result['resume_from'],second)
            ids=[row['id'] for row in third_result['rows']]
            self.assertEqual(len(ids),len(set(ids)))
            self.assertEqual(len(ids),6)

    def test_legacy_result_continues_only_with_verified_engine_identity_mapping(self):
        source=bars([(105,115,95,105)]*3);settings=simulation.normalize(config())
        manifest=dict(venue='binance',symbol='BTCUSDT',candles_sha256='same-candles',code_sha256='old-code',
                      model=simulation.VERSION,rules={},start=0,end=180,base_seconds=60)
        ranges={'lower':{'min':90,'max':95,'step':1},'upper':{'min':130,'max':130,'step':1},
                'intervals':{'min':3,'max':4,'step':1}}
        payload=dict(settings=settings,start=0,end=180,ranges=ranges,rank_by='total_pnl',holdout_pct=0,
                     search=dict(method='genetic',max_trials=2,time_limit_seconds=30,seed=7,
                                 population_size=4,mutation_rate=.2))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as target:
            research=Research(None,Path(target));first='d'*32;second='e'*32
            research.write(Path(target)/'engine-identities.json',{'old-code':'same-engine'})
            with patch.object(experiments,'prepare',return_value=(source,settings,manifest)):
                self.setup_job(research,first);research.run(first,payload)
            old=research.result(first);old.pop('continuation_key');old.pop('continuation_version',None)
            research.write(research.path(first),old)
            legacy_meta=research.get(first);legacy_meta.pop('continuation_key',None)
            research.write(research.path(first,'.meta.json'),legacy_meta)
            research=Research(None,Path(target))
            changed_hash={**manifest,'code_sha256':'new-coordinator-code','evaluation_sha256':'same-engine'}
            with patch.object(experiments,'prepare',return_value=(source,settings,changed_hash)):
                self.setup_job(research,second);research.run(second,payload)
            continued=research.result(second)
            self.assertEqual(continued['search']['reused'],2)
            self.assertEqual(continued['resume_from'],first)

    def test_cancel_during_simulation_preserves_already_completed_variants(self):
        source=bars([(105,115,95,105)]*3);settings=simulation.normalize(config())
        ranges={'lower':{'min':90,'max':95,'step':1},'upper':{'min':130,'max':130,'step':1},'intervals':{'min':3,'max':4,'step':1}}
        payload=dict(settings=settings,start=0,end=180,ranges=ranges,search={'method':'full','max_trials':10})
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as target:
            research=Research(None,Path(target));jid='4'*32;self.setup_job(research,jid);calls=[0]
            original=experiments.simulate
            def stop(data,settings,**kwargs):
                calls[0]+=1
                if calls[0]==3:
                    research.cancel_flags[jid].set()
                    raise simulation.Cancelled('stop')
                return original(data,settings,**kwargs)
            with patch.object(experiments,'prepare',return_value=(source,settings,{})),patch.object(experiments,'simulate',stop):
                research.run(jid,payload)
            result=research.result(jid)
            self.assertEqual(result['combinations'],2)
            self.assertEqual(result['search']['stop_reason'],'cancelled')
            self.assertEqual(research.get(jid)['done'],2)

    def test_changed_genetic_parameters_cannot_reuse_previous_fitness(self):
        source=bars([(105,115,95,105)]*3);settings=simulation.normalize(config())
        manifest=dict(candles_sha256='same',code_sha256='same',start=0,end=180,base_seconds=60)
        ranges={'lower':{'min':90,'max':95,'step':1},'upper':{'min':130,'max':130,'step':1},'intervals':{'min':3,'max':4,'step':1}}
        payload=dict(settings=settings,start=0,end=180,ranges=ranges,
                     search=dict(method='genetic',max_trials=2,population_size=4,mutation_rate=.2))
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as target:
            research=Research(None,Path(target));first='5'*32;second='6'*32
            with patch.object(experiments,'prepare',return_value=(source,settings,manifest)):
                self.setup_job(research,first);research.run(first,payload)
                self.setup_job(research,second)
                research.run(second,{**payload,'resume_from':first,'search':{**payload['search'],'mutation_rate':.4}})
            self.assertEqual(research.get(second)['status'],'error')
            self.assertIn('Изменились',research.get(second)['message'])

    def test_optional_range_change_cannot_resume_cached_candidates(self):
        source=bars([(105,115,95,105)]*3);settings=simulation.normalize(config())
        manifest=dict(candles_sha256='same',code_sha256='same',start=0,end=180,base_seconds=60)
        ranges={'lower':{'min':90,'max':90,'step':1},'upper':{'min':130,'max':130,'step':1},
                'intervals':{'min':3,'max':3,'step':1},'sell_all_on_stop':True}
        payload=dict(settings=settings,start=0,end=180,ranges=ranges,
                     search={'method':'full','max_trials':1,'time_limit_seconds':30})
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as target:
            research=Research(None,Path(target));first='7'*32;second='8'*32
            with patch.object(experiments,'prepare',return_value=(source,settings,manifest)):
                self.setup_job(research,first);research.run(first,payload)
                self.setup_job(research,second)
                research.run(second,{**payload,'ranges':{**ranges,'sell_all_on_stop':False},'resume_from':first})
            self.assertEqual(research.get(second)['status'],'error')
            self.assertIn('Изменились',research.get(second)['message'])

    def test_optional_parameters_can_be_sorted_and_exported(self):
        import csv
        import io
        jid='9'*32
        result={'id':jid,'kind':'optimization','settings':{'lower':90,'upper':130,'intervals':3},
                'ranges':{'lower':{},'upper':{},'intervals':{},'take_profit':{'min':140,'max':150,'step':10}},
                'rows':[{'id':1,'valid':True,'parameters':{'lower':90,'upper':130,'intervals':3,'take_profit':None},
                         'metrics':{'total_pnl':1},'error':None},
                        {'id':2,'valid':True,'parameters':{'lower':90,'upper':130,'intervals':3,'take_profit':150},
                         'metrics':{'total_pnl':2},'error':None}]}
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as target:
            research=Research(None,Path(target));research.jobs[jid]={'id':jid,'status':'done'}
            research.write(research.path(jid),result)
            sorted_rows=research.rows(jid,sort='take_profit',direction=-1)['rows']
            self.assertEqual([row['id'] for row in sorted_rows],[2,1])
            exported=list(csv.DictReader(io.StringIO(research.export(jid).decode('utf-8-sig'))))
            self.assertIn('take_profit',exported[0])
            self.assertEqual(exported[0]['take_profit'],'')
            self.assertEqual(exported[1]['take_profit'],'150')

    def test_trailing_up_is_rejected_before_job_is_queued(self):
        ranges={'lower':{'min':90,'max':90,'step':1},'upper':{'min':130,'max':130,'step':1},
                'intervals':{'min':3,'max':3,'step':1}}
        payload={'settings':{**config(),'trailing_up':True},'start':0,'end':180,'ranges':ranges,
                 'search':{'method':'full','max_trials':1}}
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as target:
            research=Research(None,Path(target))
            with self.assertRaisesRegex(ValueError,'Trailing Up'):
                research.start('optimization',payload)
            self.assertEqual(research.jobs,{})


if __name__=='__main__':unittest.main()
