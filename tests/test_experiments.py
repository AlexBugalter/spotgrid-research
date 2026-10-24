import unittest
from unittest.mock import patch

from test_simulation import config,bars


class ExperimentTests(unittest.TestCase):
    def module(self):
        from app import experiments
        return experiments

    def test_decimal_ranges_are_inclusive_without_float_drift(self):
        m=self.module()
        self.assertEqual(m.values({'min':'.1','max':'.3','step':'.1'}),[.1,.2,.3])
        self.assertEqual(m.values({'min':2,'max':7,'step':2},True),[2,4,6])
        for spec in ({'min':1,'max':2,'step':0},{'min':2,'max':1,'step':1}):
            with self.assertRaises(ValueError):m.values(spec)

    def test_missing_minutes_and_incomplete_boundaries_are_rejected(self):
        m=self.module()
        source=bars([(105,105,105,105)]*3)
        self.assertEqual(m.check_coverage(source,0,180),60)
        with self.assertRaises(ValueError):m.check_coverage(source[:2],0,180)
        with self.assertRaises(ValueError):m.check_coverage(source[::2],0,180)

    def test_optimizer_matches_individual_run_and_keeps_invalid_rows(self):
        m=self.module()
        source=bars([(105,115,95,105)]*4)
        result=m.optimize(source,config(),{'lower':{'min':90,'max':140,'step':50},'upper':{'min':130,'max':130,'step':1},'intervals':{'min':3,'max':4,'step':1}})
        valid=[r for r in result['rows'] if r['valid']]
        self.assertEqual(len(result['rows']),4)
        self.assertEqual(len(valid),2)
        winner=next(r for r in valid if r['id']==result['best_id'])
        from app.simulation import simulate
        repeated=simulate(source,{**config(),**winner['parameters']})
        self.assertEqual(winner['metrics'],repeated['metrics'])

    def test_exhaustive_grid_optimizes_optional_settings_without_mutating_fixed_values(self):
        m=self.module();source=bars([(105,115,95,105)]*4);settings=config()
        ranges={'lower':{'min':90,'max':90,'step':1},'upper':{'min':130,'max':130,'step':1},
                'intervals':{'min':3,'max':3,'step':1},
                'trigger_price':{'min':110,'max':110,'step':1,'include_disabled':True},
                'take_profit':{'min':140,'max':150,'step':10,'include_disabled':False},
                'sell_all_on_stop':True}
        result=m.optimize(source,settings,ranges)
        self.assertEqual(result['combinations'],8)
        self.assertNotIn('trigger_price',settings)
        self.assertNotIn('take_profit',settings)
        self.assertEqual({row['parameters']['trigger_price'] for row in result['rows']},{None,110.0})
        self.assertEqual({row['parameters']['take_profit'] for row in result['rows']},{140.0,150.0})
        self.assertEqual({row['parameters']['sell_all_on_stop'] for row in result['rows']},{False,True})

    def test_optional_price_axis_adds_disabled_candidate_and_respects_space_limit(self):
        m=self.module()
        core={'lower':{'min':90,'max':90,'step':1},'upper':{'min':130,'max':130,'step':1},
              'intervals':{'min':3,'max':3,'step':1}}
        self.assertEqual(m.parameter_grid({**core,'stop_loss':{'min':70,'max':70,'step':1}}),[
            {'lower':90.0,'upper':130.0,'intervals':3,'stop_loss':None},
            {'lower':90.0,'upper':130.0,'intervals':3,'stop_loss':70.0}])

    def test_holdout_is_not_used_to_choose_winner(self):
        m=self.module()
        source=[dict(t=i*86400,seconds=86400,open=105,high=115,low=95,close=105,volume=100) for i in range(10)]
        def toy(data,settings,**kwargs):
            n=settings['intervals']; pnl=(10-n) if len(data)>2 else n*100
            return {'metrics':{'total_pnl':pnl},'config':settings,'start':data[0]['t'],'end':data[-1]['t']+86400}
        ranges={'lower':{'min':90,'max':90,'step':1},'upper':{'min':130,'max':130,'step':1},'intervals':{'min':3,'max':4,'step':1}}
        with patch.object(m,'simulate',toy):
            result=m.optimize(source,config(),ranges,holdout_pct=20)
        winner=next(r for r in result['rows'] if r['id']==result['best_id'])
        self.assertEqual(winner['parameters']['intervals'],3)
        self.assertEqual(result['holdout_best']['metrics']['total_pnl'],300)
        self.assertEqual(result['training_end'],8*86400)

    def test_excessive_search_is_rejected_before_running(self):
        m=self.module()
        ranges={k:{'min':1,'max':100,'step':1} for k in ('lower','upper','intervals')}
        with self.assertRaises(ValueError):m.parameter_grid(ranges)

    def test_holdout_failure_keeps_training_winner_and_does_not_select_another(self):
        m=self.module()
        source=[dict(t=i*86400,seconds=86400,open=105,high=115,low=95,close=105,volume=100) for i in range(10)]
        def toy(data,settings,**kwargs):
            if len(data)==2:raise ValueError('Недопустимый старт на проверочной части')
            return {'metrics':{'total_pnl':10-settings['intervals']}}
        ranges={'lower':{'min':90,'max':90,'step':1},'upper':{'min':130,'max':130,'step':1},'intervals':{'min':3,'max':4,'step':1}}
        with patch.object(m,'simulate',toy):
            result=m.optimize(source,config(),ranges,holdout_pct=20)
        self.assertEqual(result['best_id'],1)
        self.assertIn('error',result['holdout_best'])


if __name__=='__main__':unittest.main()
