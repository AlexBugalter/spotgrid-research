import importlib.util
import math
import unittest
import tempfile
from pathlib import Path


class MarketAnalyticsTests(unittest.TestCase):
    def modules(self):
        self.assertIsNotNone(importlib.util.find_spec('app'), 'Python application package is missing')
        self.assertIsNotNone(importlib.util.find_spec('app.market'), 'Market importer is not implemented yet')
        self.assertIsNotNone(importlib.util.find_spec('app.analytics'), 'Analytics is not implemented yet')
        from app import market, analytics
        return market, analytics

    def test_binance_microseconds_and_ohlc(self):
        m, _ = self.modules()
        rows = m.parse_csv('1735689600000000,10,12,9,11,5,1735689659999999,55,8,3,33,0\n', 60)
        self.assertEqual(rows[0]['t'], 1735689600)
        self.assertEqual(rows[0]['close'], 11)
        with self.assertRaises(ValueError):
            m.parse_csv('timestamp,open,high,low,close,volume\n1735689600,10,9,8,11,5\n', 60)

    def test_aggregate_preserves_ohlc_volume_and_rejects_upsampling(self):
        _, a = self.modules()
        bars = [dict(t=i*60, open=10+i, high=12+i, low=9+i, close=11+i, volume=2, seconds=60) for i in range(5)]
        result = a.aggregate(bars, 300)
        self.assertEqual(len(result), 1)
        self.assertEqual([result[0][k] for k in ['open','high','low','close','volume']], [10,16,9,15,10])
        with self.assertRaises(ValueError):
            a.aggregate(bars, 1)

    def test_volatility_does_not_bridge_gaps(self):
        _, a = self.modules()
        bars = [dict(t=t, close=p, seconds=60) for t,p in [(0,100),(60,101),(180,200),(240,200)]]
        result = a.volatility(bars, 'UTC')
        self.assertEqual(result['valid_returns'], 2)
        self.assertEqual(result['gap_count'], 1)
        self.assertAlmostEqual(result['sum_squared_returns'], math.log(1.01)**2)

    def test_equity_uses_only_past_fills_and_base_quote_fees(self):
        _, a = self.modules()
        bars = [dict(t=0,close=100,seconds=60), dict(t=60,close=120,seconds=60)]
        orders = [dict(t=30,side='BUY',quantity='1',price='100'), dict(t=100,side='SELL',quantity='.5',price='120')]
        points = a.equity(bars, orders, '300', '.001', 0)
        self.assertAlmostEqual(points[0]['value'], 299.9)
        self.assertAlmostEqual(points[1]['value'], 319.82)
        self.assertEqual(points[0]['fills_seen'], 1)
        self.assertEqual(points[1]['fills_seen'], 2)

    def test_day_rv_requires_full_coverage_and_seasonality_warns_short_history(self):
        _, a = self.modules()
        bars = [dict(t=i*60, close=100, seconds=60) for i in range(1441)]
        result = a.volatility(bars, 'UTC')
        self.assertEqual(result['valid_returns'], 1440)
        self.assertFalse(result['seasonality_supported'])
        self.assertTrue(result['coverage_warnings'])

    def test_return_ending_at_hour_boundary_belongs_to_finishing_hour(self):
        _, a = self.modules()
        bars = [dict(t=i*60,close=100,seconds=60) for i in range(-1,60)]
        result = a.volatility(bars,'UTC')
        self.assertEqual([(h['t'],h['count']) for h in result['hours']], [(0,60)])

    def test_store_is_idempotent_keeps_venues_separate_and_rejects_conflicts(self):
        m, _ = self.modules()
        bars=m.parse_csv('timestamp,open,high,low,close,volume\n0,10,12,9,11,5',60)
        test_root=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix='market-test-',dir=test_root) as folder:
            self.assertTrue(Path(folder).resolve().is_relative_to(test_root))
            store=m.Store(Path(folder)/'test.sqlite3')
            self.assertEqual(store.save('binance','ETHUSDT',bars,'test','a'),1)
            self.assertEqual(store.save('binance','ETHUSDT',bars,'test','a'),0)
            self.assertEqual(store.save('bybit','ETHUSDT',bars,'test','b'),1)
            conflict=[{**bars[0],'close':10.5}]
            with self.assertRaises(ValueError):
                store.save('binance','ETHUSDT',conflict,'test','c')
            self.assertEqual(store.load('binance','ETHUSDT',0,60)[0]['close'],11)
            self.assertEqual(len(store.catalog()),2)

    def test_regime_history_does_not_change_when_future_observations_are_added(self):
        _, a = self.modules()
        past=[dict(t=i*60,close=100*math.exp((i%2)*.0001),seconds=60) for i in range(-1,32*1440)]
        future=[dict(t=i*60,close=100*math.exp((i%2)*.04),seconds=60) for i in range(32*1440,34*1440)]
        before=a.volatility(past)
        after=a.volatility(past+future)
        self.assertEqual(before['days'],after['days'][:32])
        self.assertEqual(before['complete_days'],32)
        self.assertEqual(before['days'][-1]['regime'],'Обычная')

    def test_bybit_screenshot_does_not_invent_mode_or_executions(self):
        from app import evidence
        profile=next(p for p in evidence.profiles() if p['venue']=='bybit')
        self.assertIsNone(profile['mode'])
        self.assertIsNone(profile['start_utc'])
        self.assertEqual(profile['fee_pct'],'0.1')
        self.assertEqual(evidence.orders(profile),[])


if __name__ == '__main__':
    unittest.main()
