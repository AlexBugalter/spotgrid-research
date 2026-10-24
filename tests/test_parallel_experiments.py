import os
import unittest
from app import experiments
from test_simulation import bars,config


class ParallelExperimentTests(unittest.TestCase):
    def test_real_processes_preserve_candidate_metrics_for_all_search_modes(self):
        source=bars([(105,115,95,105),(105,120,99,110)]*600)
        ranges={'lower':{'min':90,'max':94,'step':1},'upper':{'min':125,'max':130,'step':1},
                'intervals':{'min':3,'max':5,'step':1}}
        for method in ('full','adaptive','genetic'):
            with self.subTest(method=method):
                opts=dict(method=method,max_trials=16,time_limit_seconds=30,population_size=6,seed=17)
                serial=experiments.optimize(source,config(),ranges,options={**opts,'workers':1})
                parallel=experiments.optimize(source,config(),ranges,options={**opts,'workers':2})
                self.assertEqual(serial['rows'],parallel['rows'])
                self.assertEqual(serial['best_id'],parallel['best_id'])
                pids=parallel['search']['execution']['worker_pids']
                self.assertGreaterEqual(len(pids),2)
                self.assertNotIn(os.getpid(),pids)

    def test_checkpoint_context_describes_training_partition_and_not_holdout(self):
        source=[dict(t=i*86400,seconds=86400,open=105,high=115,low=95,close=105,volume=100) for i in range(10)]
        ranges={'lower':{'min':90,'max':92,'step':1},'upper':{'min':130,'max':130,'step':1},
                'intervals':{'min':3,'max':4,'step':1}}
        saved=[]
        result=experiments.optimize(source,config(),ranges,holdout_pct=20,
            options=dict(method='full',max_trials=3,workers=2,time_limit_seconds=30),
            checkpoint=lambda rows,info,context:saved.append((list(rows),dict(info),dict(context))))
        self.assertTrue(saved)
        self.assertEqual(saved[-1][2]['training_end'],8*86400)
        self.assertEqual(saved[-1][2]['training_start'],0)
        self.assertIsNotNone(result['holdout_best']['metrics'])


if __name__=='__main__':unittest.main()
