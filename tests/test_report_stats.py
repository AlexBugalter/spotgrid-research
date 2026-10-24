import unittest

from app.report_stats import calculate


def run_fixture():
    trades=[]
    for cid,begin,end,pnl in [('c1',0,60,5.),('c2',60,180,-2.),('c3',180,240,0.)]:
        trades.extend([
            dict(id=f'{cid}-b',side='BUY',quantity=1.,price=10.,t=begin,phase=1,kind='grid',cycle_id=cid),
            dict(id=f'{cid}-s',side='SELL',quantity=1.,price=10.,t=end,phase=2,kind='grid',cycle_id=cid,
                 cycle_pnl=pnl,realized_pnl_delta=pnl),
        ])
    equity=[dict(t=t,value=value,cash=value,base=0.,drawdown=(value/105.-1)*100 if t>=60 else 0.)
            for t,value in [(0,100.),(60,105.),(120,98.),(180,110.)]]
    run=dict(config=dict(investment=100.,symbol='BTCUSDT',base_asset='BTC',quote_asset='USDT',base_seconds=60),start=0,end=240,
             trades=trades,equity=equity,metrics=dict(total_pnl=10.,max_drawdown_pct=6.67))
    bars=[dict(t=t,seconds=60) for t in (0,60,180)]
    statement=[dict(row_type='initial',t=0,profit=0.,balance=100.)]
    cash_after=[90.,105.,95.,103.,93.,103.]
    for trade,balance in zip(trades,cash_after):
        statement.append(dict(row_type='fill',t=trade['t'],profit=trade.get('realized_pnl_delta',0.),
                              balance=balance))
    return run,bars,statement


class ReportStatsTests(unittest.TestCase):
    def test_calculates_coverage_closed_cycles_drawdowns_and_streaks(self):
        run,bars,statement=run_fixture()
        result=calculate(run,bars,statement)
        self.assertEqual(result['raw']['coverage_pct'],75.)
        self.assertEqual(result['raw']['missing_bars'],1)
        self.assertEqual(result['raw']['completed_cycles'],3)
        self.assertEqual(result['raw']['winning_cycles'],1)
        self.assertEqual(result['raw']['losing_cycles'],1)
        self.assertEqual(result['raw']['gross_profit'],5.)
        self.assertEqual(result['raw']['gross_loss'],-2.)
        self.assertEqual(result['raw']['profit_factor'],2.5)
        self.assertEqual(result['raw']['balance_max_drawdown'],12.)
        self.assertEqual(result['raw']['equity_max_drawdown_pct'],6.67)
        self.assertEqual(result['raw']['best_cycle'],5.)
        self.assertEqual(result['raw']['worst_cycle'],-2.)
        self.assertEqual(result['raw']['max_win_streak'],1)
        self.assertEqual(result['raw']['average_win_streak'],1.)
        self.assertEqual(result['raw']['average_holding_seconds'],80.)

    def test_open_or_ambiguous_cycle_is_not_counted_as_closed_trade(self):
        run,bars,statement=run_fixture()
        run['trades']=run['trades'][:2]+[dict(id='open-b',side='BUY',quantity=1.,price=10.,t=200,cycle_id='open')]
        result=calculate(run,bars,statement)
        self.assertEqual(result['raw']['completed_cycles'],1)
        run['trades'].append(dict(id='open-s',side='SELL',quantity=1.,price=10.,t=220,cycle_id='open',cycle_pnl=1.))
        run['trades'].append(dict(id='open-s2',side='SELL',quantity=1.,price=10.,t=230,cycle_id='open',cycle_pnl=1.))
        result=calculate(run,bars,statement)
        self.assertIsNone(result['raw']['completed_cycles'])

    def test_short_equity_series_has_no_sharpe_and_inapplicable_mt5_metrics_are_unavailable(self):
        run,bars,statement=run_fixture();run['equity']=run['equity'][:1]
        result=calculate(run,bars,statement)
        self.assertIsNone(result['raw']['sharpe'])
        self.assertIsNone(result['raw']['ticks'])
        self.assertIsNone(result['raw']['margin_level'])
        self.assertIsNone(result['raw']['swap'])

    def test_legacy_grid_fills_without_pairing_ids_are_unavailable_not_zero(self):
        run,bars,statement=run_fixture()
        run['trades']=[dict(side='BUY',kind='grid',t=0),dict(side='SELL',kind='grid',t=60)]
        result=calculate(run,bars,statement)
        self.assertIsNone(result['raw']['completed_cycles'])


if __name__=='__main__':unittest.main()
