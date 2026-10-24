import unittest
from unittest.mock import patch
from test_simulation import bars,config

from app import experiments


def ranges():
    return {'lower':{'min':80,'max':110,'step':1},
            'upper':{'min':120,'max':150,'step':1},
            'intervals':{'min':2,'max':101,'step':1}}


class SearchTests(unittest.TestCase):
    def run_search(self,options,**kwargs):
        from app import search
        source=bars([(105,115,95,105)]*3)
        def toy(data,settings,**kw):
            return {'metrics':{'total_pnl':100-abs(settings['lower']-99)-abs(settings['intervals']-20)}}
        with patch.object(experiments,'simulate',toy):
            return experiments.optimize(source,config(),ranges(),options=options,**kwargs)

    def test_large_space_bounded_unique_and_reproducible(self):
        options={'method':'adaptive','max_trials':50,'time_limit_seconds':30,'seed':42}
        a=self.run_search(options);b=self.run_search(options)
        self.assertEqual(a['search']['space_count'],96100)
        self.assertEqual(a['combinations'],50)
        self.assertEqual(a['rows'],b['rows'])
        self.assertEqual(len({r['id'] for r in a['rows']}),50)
        self.assertFalse(a['search']['exhaustive'])
        self.assertTrue(any(r['stage']=='local' for r in a['rows']))

    def test_continuation_reuses_completed_rows(self):
        options={'method':'adaptive','max_trials':30,'time_limit_seconds':30,'seed':42}
        a=self.run_search(options)
        b=self.run_search(options,prior_rows=a['rows'])
        self.assertEqual(b['combinations'],60)
        self.assertEqual(b['search']['reused'],30)
        self.assertEqual(b['rows'][:30],a['rows'])

    def test_cancel_keeps_completed_rows_as_incomplete(self):
        calls=[0]
        def cancel():
            calls[0]+=1
            return calls[0]>5
        a=self.run_search({'method':'full','max_trials':30,'time_limit_seconds':30},cancel=cancel)
        self.assertGreater(a['combinations'],0)
        self.assertEqual(a['search']['stop_reason'],'cancelled')
        self.assertFalse(a['search']['exhaustive'])

    def test_deadline_stops_even_within_a_candidate(self):
        from app import search
        tick=[0]
        def clock():
            tick[0]+=1
            return tick[0]*10
        with patch.object(search.time,'perf_counter',clock):
            a=self.run_search({'method':'adaptive','max_trials':100,'time_limit_seconds':30})
        self.assertEqual(a['search']['stop_reason'],'time_limit')
        self.assertLess(a['combinations'],100)

    def test_invalid_budget_is_rejected_before_work(self):
        from app import search
        for opts in ({'method':'unknown'},{'max_trials':0},{'time_limit_seconds':float('nan')},{'seed':1.5}):
            with self.assertRaises(ValueError):search.normalize_options(opts)

    def test_full_small_search_equals_old_exhaustive(self):
        source=bars([(105,115,95,105)]*3)
        space={'lower':{'min':90,'max':92,'step':1},'upper':{'min':130,'max':130,'step':1},'intervals':{'min':3,'max':4,'step':1}}
        a=experiments.optimize(source,config(),space)
        b=experiments.optimize(source,config(),space,options={'method':'full','max_trials':20,'time_limit_seconds':30})
        self.assertEqual([(x['id'],x['metrics']) for x in a['rows']],[(x['id'],x['metrics']) for x in b['rows']])
        self.assertTrue(b['search']['exhaustive'])
        self.assertEqual(a['best_id'],b['best_id'])

    def test_mixed_space_includes_optional_prices_and_boolean_states(self):
        from app import search
        mixed={'lower':{'min':90,'max':91,'step':1},'upper':{'min':130,'max':131,'step':1},
               'intervals':{'min':3,'max':4,'step':1},
               'trigger_price':{'min':105,'max':115,'step':10,'include_disabled':True},
               'take_profit':{'min':140,'max':150,'step':10,'include_disabled':False},
               'sell_all_on_stop':True}
        space=search.Space(mixed)
        self.assertEqual(space.keys,('lower','upper','intervals','trigger_price','take_profit','sell_all_on_stop'))
        self.assertEqual(space.count,2*2*2*3*2*2)
        samples=[space.parameters(i) for i in (0,1,space.count-1)]
        self.assertIsNone(samples[0]['trigger_price'])
        self.assertIn(samples[-1]['sell_all_on_stop'],(False,True))
        for index in (0,1,space.count//2,space.count-1):
            self.assertEqual(space.index(space.coords(index)),index)
            self.assertEqual(space.parameters(index),space.parameters(space.index(space.coords(index))))

    def test_unsupported_trailing_up_search_is_rejected(self):
        from app import search
        with self.assertRaisesRegex(ValueError,'Trailing Up'):
            search.Space({**ranges(),'trailing_up':True})

    def test_adaptive_search_visits_neighbors_on_optional_boolean_gene(self):
        source=bars([(105,115,95,105)]*3)
        mixed={'lower':{'min':90,'max':91,'step':1},'upper':{'min':130,'max':131,'step':1},
               'intervals':{'min':3,'max':4,'step':1},'sell_all_on_stop':True}
        def toy(data,settings,**kwargs):
            return {'metrics':{'total_pnl':int(settings['sell_all_on_stop'])}}
        with patch.object(experiments,'simulate',toy):
            result=experiments.optimize(source,config(),mixed,
                options={'method':'adaptive','max_trials':8,'time_limit_seconds':30,'seed':42})
        self.assertEqual(result['search']['space_count'],16)
        self.assertFalse(result['search']['exhaustive'])
        self.assertEqual({r['parameters']['sell_all_on_stop'] for r in result['rows']},{False,True})

    def test_refinement_reaches_a_peak_between_coarse_levels(self):
        source=bars([(105,115,95,105)]*3)
        space={'lower':{'min':90,'max':103.5,'step':1.5},'upper':{'min':112,'max':125.5,'step':1.5},
               'intervals':{'min':10,'max':50,'step':10}}
        def toy(data,c,**kwargs):
            return {'metrics':{'total_pnl':-abs(c['lower']-100.5)-abs(c['upper']-115)-abs(c['intervals']-20)}}
        with patch.object(experiments,'simulate',toy):
            a=experiments.optimize(source,config(),space,options={'method':'adaptive','max_trials':100,'time_limit_seconds':30})
        winner=next(x for x in a['rows'] if x['id']==a['best_id'])
        self.assertEqual(winner['metrics']['total_pnl'],0)
        self.assertEqual(winner['stage'],'local')

    def test_adaptive_selection_does_not_consult_holdout(self):
        source=[dict(t=i*86400,seconds=86400,open=105,high=115,low=95,close=105,volume=100) for i in range(10)]
        calls=[]
        def toy(data,c,**kwargs):
            calls.append(len(data))
            return {'metrics':{'total_pnl':c['intervals'] if len(data)==8 else -c['intervals']},
                    'start':data[0]['t'],'end':data[-1]['t']+86400}
        for method in ('adaptive','genetic'):
            calls.clear()
            with patch.object(experiments,'simulate',toy):
                a=experiments.optimize(source,config(),ranges(),holdout_pct=20,
                                       options={'method':method,'max_trials':30,'time_limit_seconds':30,'population_size':10})
            self.assertEqual(calls,[8]*30+[2])
            winner=next(x for x in a['rows'] if x['id']==a['best_id'])
            self.assertEqual(a['holdout_best']['metrics']['total_pnl'],-winner['metrics']['total_pnl'])


if __name__=='__main__':unittest.main()
