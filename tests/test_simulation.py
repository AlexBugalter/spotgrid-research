import unittest
from unittest.mock import patch


def bars(prices):
    return [dict(t=i*60,seconds=60,open=o,high=h,low=l,close=c,volume=100)
            for i,(o,h,l,c) in enumerate(prices)]


def config(**changes):
    return {**dict(venue='bybit',symbol='ETHUSDT',lower=90,upper=130,intervals=4,
                investment=1000,mode='arithmetic',fee_pct=0,taker_fee_pct=0,
                price_tick=.01,quantity_step=.000001,min_notional=0,path='olhc',
                reserve_pct=0),**changes}


class SimulationTests(unittest.TestCase):
    def engine(self):
        from app import simulation
        return simulation

    def test_initial_empty_level_and_neighbor_replacement(self):
        r=self.engine().simulate(bars([(105,105,100,100),(100,110,100,110)]),config())
        grid=[t for t in r['trades'] if t['kind']=='grid']
        self.assertEqual([(t['side'],t['price']) for t in grid],[('BUY',100),('SELL',110)])
        self.assertEqual(r['metrics']['cycles'],1)
        self.assertEqual(grid[0]['cycle_id'],grid[1]['cycle_id'])
        self.assertAlmostEqual(grid[1]['cycle_pnl'],grid[1]['realized_pnl_delta'])
        self.assertIn('max_drawdown_abs',r['metrics'])
        self.assertGreaterEqual(r['metrics']['max_drawdown_abs'],0.)

    def test_bybit_sell_is_net_and_balance_equals_cash_plus_base(self):
        c=config();c.update(fee_pct=.1,taker_fee_pct=.1)
        r=self.engine().simulate(bars([(105,105,100,100),(100,110,100,110)]),c)
        buy,sell=[t for t in r['trades'] if t['kind']=='grid']
        self.assertLess(sell['quantity'],buy['quantity'])
        m=r['metrics'];self.assertAlmostEqual(m['final_equity'],m['cash']+m['base']*110,places=8)
        self.assertAlmostEqual(m['total_pnl'],m['realized_pnl']+m['unrealized_pnl'],places=7)
        self.assertGreater(m['fees_quote'],0)

    def test_binance_fixed_quantity_and_no_negative_assets(self):
        c=config();c.update(venue='binance',fee_pct=.1,taker_fee_pct=.1,base_reserve_orders=1,reserve_pct=1)
        r=self.engine().simulate(bars([(105,105,100,100),(100,110,100,110)]),c)
        buy,sell=[t for t in r['trades'] if t['kind']=='grid']
        self.assertEqual(buy['quantity'],sell['quantity'])
        self.assertTrue(all(p['cash']>=-1e-8 and p['base']>=-1e-8 for p in r['equity']))

    def test_path_is_explicit_and_can_change_trade_sequence(self):
        source=bars([(105,115,95,105)])
        first=self.engine().simulate(source,config())
        second=self.engine().simulate(source,config(path='ohlc'))
        self.assertNotEqual([(t['side'],t['price']) for t in first['trades']],
                            [(t['side'],t['price']) for t in second['trades']])

    def test_synthetic_path_is_deterministic_and_visits_ohlc_points(self):
        build=self.engine().synthetic_ohlc_path
        path=build(105,115,95,108)
        self.assertEqual(len(path),49)
        self.assertEqual([path[i] for i in (0,16,32,48)],[105,95,115,108])
        self.assertEqual(path,build(105,115,95,108))

    def test_synthetic_path_has_same_grid_fills_as_continuous_olhc(self):
        source=bars([(105,115,95,108),(108,122,98,111),(111,119,91,100)])
        synthetic=self.engine().simulate(source,config(path='synthetic'))
        olhc=self.engine().simulate(source,config(path='olhc'))
        for key in ('trades','metrics','levels','status','equity'):
            self.assertEqual(synthetic[key],olhc[key],key)
        self.assertTrue(any('исполнения эквивалентны OLHC в текущем движке' in warning for warning in synthetic['warnings']))

    def test_synthetic_path_coalesces_linear_subsegments_before_grid_execution(self):
        engine=self.engine();calls=[];original=engine.Grid.segment
        def count_segments(grid,*args,**kwargs):
            calls.append(1)
            return original(grid,*args,**kwargs)
        with patch.object(engine.Grid,'segment',count_segments):
            engine.simulate(bars([(105,115,95,108)]),config(path='synthetic'))
        self.assertEqual(len(calls),4)  # one setup check and the three OHLC legs

    def test_stop_preempts_same_price_grid_and_freezes_orders(self):
        c=config(stop_loss=100,sell_all_on_stop=True)
        r=self.engine().simulate(bars([(105,105,95,95),(95,130,90,130)]),c)
        self.assertEqual(r['status'],'stop_loss')
        self.assertFalse(any(t['kind']=='grid' for t in r['trades']))
        self.assertGreaterEqual(r['metrics']['base'],0)
        self.assertLess(r['metrics']['base'],c['quantity_step'])

    def test_no_future_bars_affect_already_observed_equity(self):
        source=bars([(105,105,100,100),(100,110,100,110),(110,125,90,120)])
        before=self.engine().simulate(source[:2],config())
        after=self.engine().simulate(source,config())
        self.assertEqual(before['equity'],after['equity'][:2])

    def test_liquidation_cost_and_zero_volume(self):
        c=config();c.update(fee_pct=.1,taker_fee_pct=.2,end_mode='liquidate')
        source=bars([(105,105,105,105),(105,110,95,105)])
        source[1]['volume']=0
        r=self.engine().simulate(source,c)
        self.assertFalse(any(t['kind']=='grid' for t in r['trades']))
        self.assertLess(r['metrics']['final_equity'],1000)

    def test_unsupported_controls_are_rejected_instead_of_ignored(self):
        with self.assertRaises(ValueError):
            self.engine().simulate(bars([(105,105,105,105)]),config(trailing_up=True))
        c=config();c['mode']='geometric'
        with self.assertRaises(ValueError):
            self.engine().simulate(bars([(105,105,105,105)]),c)

    def test_binance_fee_buffer_is_replenished_without_double_spending(self):
        c=config(venue='binance',fee_pct=.1,taker_fee_pct=.1,reserve_pct=1,base_reserve_orders=1)
        r=self.engine().simulate(bars([(105,115,95,105)]*700),c)
        self.assertGreater(r['metrics']['reserve_refills'],0)
        self.assertEqual(r['metrics']['blocked_orders'],0)
        self.assertTrue(all(p['cash']>=-1e-8 and p['base']>=-1e-8 for p in r['equity']))

    def test_waiting_trigger_does_not_buy_before_price_reaches_it(self):
        r=self.engine().simulate(bars([(105,108,103,106),(106,108,99,105)]),config(trigger_price=100))
        self.assertEqual(r['equity'][0]['value'],1000)
        self.assertEqual(r['activation_time'],60)
        self.assertTrue(all(t['t']>=60 for t in r['trades']))

    def test_non_usdt_pair_keeps_quote_currency_and_small_values(self):
        c=config(symbol='ETHBTC',base_asset='ETH',quote_asset='BTC',investment=.1,lower=.03,upper=.05,
                 intervals=4,price_tick=.000001,quantity_step=.0001,min_notional=.0001,fee_pct=.1,taker_fee_pct=.1)
        source=bars([(.038,.038,.035,.035),(.035,.04,.035,.04)])
        r=self.engine().simulate(source,c)
        sells=[t for t in r['trades'] if t['side']=='SELL']
        self.assertTrue(sells)
        self.assertTrue(all(t['fee_asset']=='BTC' for t in sells))
        self.assertEqual(r['config']['quote_asset'],'BTC')
        self.assertLess(r['metrics']['final_equity'],1)
        self.assertAlmostEqual(r['metrics']['cash']+r['metrics']['base']*.04,r['metrics']['final_equity'],places=10)

    def test_bybit_native_grid_count_limit_is_200(self):
        with self.assertRaises(ValueError):
            self.engine().simulate(bars([(105,105,105,105)]),config(intervals=201))


if __name__=='__main__':
    unittest.main()
