import unittest
from app import search


RANGES={'lower':{'min':90,'max':99,'step':1},'upper':{'min':120,'max':125,'step':1},
        'intervals':{'min':3,'max':8,'step':1}}


def score(parameters,stop):
    return {'metrics':{'total_pnl':-abs(parameters['lower']-95)-abs(parameters['intervals']-5)}}


class ParallelSearchTests(unittest.TestCase):
    def parallel(self,tasks,cancel,remaining_seconds,on_result=lambda row:None):
        result=[]
        for task in reversed(tasks):
            row={**task,'valid':True,'metrics':score(task['parameters'],cancel)['metrics'],'error':None}
            on_result(row);result.append(row)
        return result

    def run_search(self,method,parallel=False,**kwargs):
        options={'method':method,'max_trials':60,'time_limit_seconds':30,'seed':42,'population_size':10}
        options.update(kwargs.pop('options',{}))
        return search.evaluate(search.Space(RANGES),score,'total_pnl',True,options,lambda *a:None,
            lambda:False,batch_run=self.parallel if parallel else None,**kwargs)

    def test_completion_order_does_not_change_ids_scores_or_generations(self):
        for method in ('full','adaptive','genetic'):
            with self.subTest(method=method):
                serial,one=self.run_search(method)
                parallel,many=self.run_search(method,True)
                self.assertEqual(serial,parallel)
                self.assertEqual(len(parallel),60)
                self.assertEqual(len({r['id'] for r in parallel}),60)

    def test_genetic_checkpoint_continuation_preserves_rng_and_unfinished_generation(self):
        complete,_=self.run_search('genetic',True,options={'max_trials':60})
        first,info=self.run_search('genetic',True,options={'max_trials':13})
        self.assertEqual(len(first),13)
        continued,final=self.run_search('genetic',True,options={'max_trials':47},
                                       prior_rows=first,prior_state=info['state'])
        self.assertEqual(complete,continued)
        self.assertEqual(final['new_evaluated'],47)
        self.assertEqual(final['reused'],13)

    def test_checkpoints_contain_completed_unique_rows_only(self):
        snapshots=[]
        rows,_=self.run_search('genetic',True,checkpoint=lambda rows,info:snapshots.append((list(rows),dict(info))))
        self.assertTrue(snapshots)
        for saved,info in snapshots:
            self.assertEqual(len(saved),len({r['id'] for r in saved}))
            self.assertEqual(info['evaluated'],len(saved))
        self.assertEqual(snapshots[-1][0],rows)


if __name__=='__main__':unittest.main()
