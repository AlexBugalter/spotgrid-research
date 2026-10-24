import random
import unittest
from unittest.mock import patch

from app import experiments,search
from test_simulation import bars,config


class GeneticTests(unittest.TestCase):
    def space(self):
        return {'lower':dict(min=80,max=110,step=1),'upper':dict(min=120,max=150,step=1),
                'intervals':dict(min=2,max=101,step=1)}

    def run_search(self,**changes):
        options=dict(method='genetic',max_trials=160,time_limit_seconds=30,seed=42,population_size=20,mutation_rate=.2)
        options.update(changes)
        def toy(data,c,**kwargs):
            return {'metrics':{'total_pnl':100-abs(c['lower']-99)-abs(c['upper']-127)-abs(c['intervals']-20)}}
        with patch.object(experiments,'simulate',toy):
            return experiments.optimize(bars([(105,115,95,105)]*3),config(),self.space(),options=options)

    def test_genetic_is_reproducible_and_has_unique_discrete_candidates(self):
        a=self.run_search();b=self.run_search()
        self.assertEqual(a['rows'],b['rows'])
        self.assertEqual(len(a['rows']),160)
        self.assertEqual(len({row['id'] for row in a['rows']}),160)
        self.assertGreater(max(row['generation'] for row in a['rows']),1)
        self.assertEqual(a['search']['method'],'genetic')
        self.assertFalse(a['search']['exhaustive'])
        self.assertGreater(max(r['metrics']['total_pnl'] for r in a['rows']),
                           max(r['metrics']['total_pnl'] for r in a['rows'] if r['generation']==0))
        self.assertTrue(all(row['parameters']==search.Space(self.space()).parameters(row['id']-1) for row in a['rows']))

    def test_crossover_inherits_genes_and_mutation_stays_in_domain(self):
        from app import genetic
        rng=random.Random(42);left=(1,2,3);right=(9,8,7)
        for _ in range(20):
            child=genetic.child(left,right,(10,10,10),0,rng)
            self.assertTrue(all(value in (a,b) for value,a,b in zip(child,left,right)))
        offspring=[genetic.child(left,left,(10,10,10),1,rng) for _ in range(20)]
        self.assertTrue(any(c!=left for c in offspring))
        self.assertTrue(all(0<=x<10 for c in offspring for x in c))

    def test_zero_mutation_does_not_loop_forever_and_all_invalid_remains_safe(self):
        a=self.run_search(mutation_rate=0)
        self.assertEqual(len(a['rows']),160)
        def invalid(*args,**kwargs):raise ValueError('invalid')
        with patch.object(experiments,'simulate',invalid):
            a=experiments.optimize(bars([(105,115,95,105)]*3),config(),self.space(),
                                  options={'method':'genetic','max_trials':80,'population_size':10})
        self.assertEqual(a['valid_count'],0)
        self.assertIsNone(a['best_id'])
        self.assertEqual(a['combinations'],80)

    def test_invalid_genetic_settings_are_rejected(self):
        for extra in ({'population_size':0},{'population_size':2.5},{'mutation_rate':-1},{'mutation_rate':float('nan')}):
            with self.assertRaises(ValueError):search.normalize_options({'method':'genetic',**extra})

    def test_resume_reuses_fitness_and_advances_generations(self):
        a=self.run_search(max_trials=50)
        def toy(data,c,**kwargs):return {'metrics':{'total_pnl':-abs(c['lower']-99)}}
        with patch.object(experiments,'simulate',toy):
            b=experiments.optimize(bars([(105,115,95,105)]*3),config(),self.space(),prior_rows=a['rows'],
                                  options={'method':'genetic','max_trials':30,'population_size':20})
        self.assertEqual(b['combinations'],80)
        self.assertEqual(b['rows'][:50],a['rows'])
        self.assertEqual(b['search']['reused'],50)

    def test_genetic_search_mutates_and_returns_optional_boolean_setting(self):
        ranges={'lower':dict(min=90,max=90,step=1),'upper':dict(min=130,max=130,step=1),
                'intervals':dict(min=3,max=3,step=1),'sell_all_on_stop':True}
        def toy(data,settings,**kwargs):
            return {'metrics':{'total_pnl':1 if settings['sell_all_on_stop'] else 0}}
        with patch.object(experiments,'simulate',toy):
            result=experiments.optimize(bars([(105,115,95,105)]*3),config(),ranges,
                options={'method':'genetic','max_trials':2,'time_limit_seconds':30,'population_size':4,'seed':3})
        self.assertEqual(result['search']['space_count'],2)
        self.assertEqual({row['parameters']['sell_all_on_stop'] for row in result['rows']},{False,True})


if __name__=='__main__':unittest.main()
