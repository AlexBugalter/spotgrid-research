import math
import unittest
from unittest.mock import patch

from test_simulation import bars, config


class ZoneSequenceTests(unittest.TestCase):
    def source(self):
        return bars([(105, 110, 100, 105), (105, 111, 100, 108),
                     (108, 112, 102, 109), (109, 110, 101, 105),
                     (105, 116, 95, 110), (110, 120, 100, 115),
                     (115, 121, 104, 112), (112, 119, 100, 110)])

    def payload(self):
        return dict(settings=config(fee_pct=.1, taker_fee_pct=.2, slippage_bps=50),
                    start=0, end=480,
                    zones=[dict(start=0, end=240, lower=90, upper=130, intervals=4),
                           dict(start=240, end=480, lower=92, upper=132, intervals=4)])

    def calculate(self, payload):
        from app import zone_sequence
        source = self.source()
        normalized = payload['settings']
        manifest = dict(start=0, end=480, base_seconds=60, venue='bybit', symbol='ETHUSDT', bars=8)
        with patch.object(zone_sequence.experiments, 'prepare', return_value=(source, normalized, manifest)):
            return zone_sequence.calculate(None, payload)

    def test_both_policies_reconcile_equity_and_charge_transitions(self):
        result = self.calculate(self.payload())
        self.assertEqual(set(result['policies']), {'liquidate', 'carry'})
        self.assertEqual(len(result['zones']), 2)
        for name, policy in result['policies'].items():
            self.assertEqual(len(policy['stages']), 2)
            self.assertTrue(math.isclose(policy['metrics']['final_equity'],
                                         policy['metrics']['cash'] + policy['metrics']['base'] * 110,
                                         abs_tol=1e-6))
            self.assertTrue(math.isclose(policy['metrics']['total_pnl'],
                                         policy['metrics']['final_equity'] - 1000, abs_tol=1e-6))
            self.assertGreater(policy['metrics']['fees_quote'], 0)
            self.assertGreater(policy['metrics']['transition_cost_quote'], 0)
            self.assertEqual([e['zone'] for e in policy['equity']], [1]*4+[2]*4)
            self.assertTrue(all(t['policy'] == name for t in policy['trades']))
        self.assertTrue(any(t['kind'] == 'end' for t in result['policies']['liquidate']['trades']))
        self.assertTrue(any(t['kind'] == 'rebalance' for t in result['policies']['carry']['trades']))
        liquidate = result['policies']['liquidate']
        self.assertTrue(any(t['kind'] == 'initial' and t['zone'] == 2 for t in liquidate['trades']))
        self.assertGreater(liquidate['stages'][1]['transition_cost_quote'], 0,
                           'Повторная покупка при входе во вторую зону тоже должна считаться издержкой перехода')
        self.assertAlmostEqual(liquidate['metrics']['transition_cost_quote'],
                               sum(s['transition_cost_quote'] for s in liquidate['stages']))

    def test_overlap_and_malformed_zone_are_rejected(self):
        payload = self.payload()
        payload['zones'][1]['start'] = 180
        with self.assertRaisesRegex(ValueError, 'пересекаться'):
            self.calculate(payload)
        payload['zones'][1]['start'] = 240
        payload['zones'][1]['intervals'] = 3.5
        with self.assertRaisesRegex(ValueError, 'целым'):
            self.calculate(payload)

    def test_gap_revalues_carried_assets_without_trading(self):
        payload = self.payload()
        payload['zones'][0]['end'] = 180
        payload['zones'][1]['start'] = 300
        result = self.calculate(payload)
        for policy in result['policies'].values():
            first, second = policy['stages']
            self.assertAlmostEqual(second['opening_equity'] - first['final_equity'],
                                   second['gap_pnl'])
            self.assertAlmostEqual(policy['metrics']['total_pnl'],
                                   first['pnl'] + second['gap_pnl'] + second['pnl'])
            self.assertEqual([p['zone'] for p in policy['equity']], [1]*3+[2]*3)
            self.assertFalse(any(180 < t['t'] < 300 for t in policy['trades']))

    def test_liquidation_retries_accumulated_rounding_residual(self):
        from app import zone_sequence,simulation
        source=bars([(105,105,105,105)]*10)
        settings=config(fee_pct=.1,taker_fee_pct=.2,slippage_bps=50,quote_asset='USDT',base_asset='ETH',
                        quantity_step=.1,min_notional=5)
        payload=dict(settings=settings,zones=[dict(start=i*60,end=(i+1)*60,
                    lower=90,upper=130,intervals=4) for i in range(10)])
        manifest=dict(start=0,end=600,base_seconds=60,venue='bybit',symbol='ETHUSDT',bars=10)
        with patch.object(zone_sequence.experiments,'prepare',return_value=(source,settings,manifest)):
            policy=zone_sequence.calculate(None,payload)['policies']['liquidate']
        residual=[t for t in policy['trades'] if t['kind']=='dust_liquidation']
        self.assertTrue(residual,'Накопившийся продаваемый остаток должен быть ликвидирован')
        for stage in policy['stages'][:-1]:
            sellable=simulation.round_step(stage['dust_base'],settings['quantity_step'])
            self.assertTrue(sellable==0 or sellable*105*(1-.005)<settings['min_notional'])
            self.assertAlmostEqual(stage['final_equity'],stage['cash']+stage['base']*105)
            self.assertEqual(stage['fills'],sum(t['zone']==stage['zone'] for t in policy['trades']))
            self.assertEqual(stage['grid_metrics_scope'],'active_grid_only_excludes_residuals')
        self.assertGreater(policy['metrics']['transition_cost_quote'],sum(t['fee_quote'] for t in residual))
        self.assertAlmostEqual(policy['metrics']['final_equity'],policy['metrics']['cash']+105*policy['metrics']['base'])


if __name__ == '__main__':
    unittest.main()
