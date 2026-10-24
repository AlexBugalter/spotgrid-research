import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch

from app import simulation
from app.research import Research
from test_simulation import bars,config


class ReportTests(unittest.TestCase):
    def test_statement_reconstructs_quote_cash_and_realized_profit(self):
        from app.reporting import _build_statement
        run=dict(config=dict(investment=100.,base_asset='BTC',quote_asset='USDT',symbol='BTCUSDT'),
                 trades=[dict(id='sim-1',t=60,side='BUY',quantity=1.,price=10.,kind='grid',
                              fee_asset='BTC',fee_amount=.001,fee_quote=.01,phase=1,cycle_id='c1'),
                         dict(id='sim-2',t=120,side='SELL',quantity=.999,price=12.,kind='grid',
                              fee_asset='USDT',fee_amount=.011988,fee_quote=.011988,phase=2,cycle_id='c1')],
                 metrics=dict(cash=101.976012,base=0.,realized_pnl=1.976012,fees_quote=.021988))
        rows,totals=_build_statement(run)
        self.assertEqual([row['row_type'] for row in rows],['initial','fill','fill','total'])
        self.assertAlmostEqual(rows[1]['balance'],90.)
        self.assertAlmostEqual(rows[2]['balance'],101.976012)
        self.assertAlmostEqual(rows[2]['profit'],1.976012)
        self.assertAlmostEqual(totals['realized_pnl'],1.976012)
        self.assertEqual(rows[1]['direction'],'in')
        self.assertEqual(rows[2]['direction'],'out')
        self.assertEqual(rows[0]['sequence'],1)
        self.assertEqual(rows[1]['sequence'],2)

    def test_statement_rejects_accounting_mismatch(self):
        from app.reporting import _build_statement
        run=dict(config=dict(investment=100.,base_asset='BTC',quote_asset='USDT',symbol='BTCUSDT'),
                 trades=[],metrics=dict(cash=99.,base=0.,realized_pnl=0.,fees_quote=0.))
        with self.assertRaisesRegex(ValueError,'сверк'):
            _build_statement(run)

    def test_new_report_exports_statement_without_changing_raw_csv(self):
        m=self.module();source,c,result=self.source()
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as target:
            research=Research(Mock(load=Mock(return_value=source)),Path(target)/'research')
            research.jobs[result['id']]=dict(id=result['id'],status='done')
            research.write(research.path(result['id']),result)
            meta=m.create(research,'6'*32,m.request(research,{'source_id':result['id']}))
            folder=Path(target)/'reports'/meta['id']
            self.assertTrue((folder/'statement.csv').is_file())
            self.assertTrue((folder/'summary.csv').is_file())
            summary_csv=(folder/'summary.csv').read_text(encoding='utf-8-sig').splitlines()
            self.assertEqual(summary_csv[0],'Раздел,Показатель,Значение,Единица')
            self.assertTrue(any('Качество истории' in line for line in summary_csv))
            self.assertEqual((folder/'trades.csv').read_text(encoding='utf-8-sig').splitlines()[0],
                             't,phase,side,quantity,price,kind,fee_amount,fee_asset,fee_quote')
            snapshot=json.loads((folder/'data.json').read_text(encoding='utf-8'))
            self.assertIn('summary',snapshot)
            self.assertTrue((folder/'statement-0000.json').is_file())
            report_js=(folder/'report.js').read_text(encoding='utf-8')
            report_css=(folder/'report.css').read_text(encoding='utf-8')
            self.assertIn('const REPORT_HELP=',report_js)
            self.assertIn('appendHelpLabel(label,metric.label,metric.key)',report_js)
            self.assertIn('.help-popup{',report_css)

    def test_trade_pages_preserve_every_execution_in_order(self):
        m=self.module();source=bars([(105,115,95,105)]*120);c=simulation.normalize(config())
        run=simulation.simulate(source,c)
        self.assertGreater(len(run['trades']),100)
        manifest=dict(venue=c['venue'],symbol=c['symbol'],start=0,end=len(source)*60,base_seconds=60,
                      candles_sha256=m.digest(source),code_sha256='test',bars=len(source),rules={})
        result=dict(run,id='7'*32,kind='simulation',manifest=manifest)
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as target:
            research=Research(Mock(load=Mock(return_value=source)),Path(target)/'research')
            research.jobs[result['id']]=dict(id=result['id'],status='done');research.write(research.path(result['id']),result)
            meta=m.create(research,'8'*32,m.request(research,{'source_id':result['id']}))
            folder=Path(target)/'reports'/meta['id'];snapshot=json.loads((folder/'data.json').read_text(encoding='utf-8'))
            recovered=[]
            for page in range(snapshot['trade_pages']):
                rows=json.loads((folder/f'trades-{page:04d}.json').read_text(encoding='utf-8'))
                self.assertLessEqual(len(rows),100);recovered.extend(rows)
            self.assertEqual(recovered,run['trades'])
            statement_rows=[]
            for page in range(snapshot['statement_pages']):
                rows=json.loads((folder/f'statement-{page:04d}.json').read_text(encoding='utf-8'))
                self.assertLessEqual(len(rows),101);statement_rows.extend(rows)
            self.assertEqual(statement_rows[0]['row_type'],'initial')
            self.assertEqual(sum(row['row_type']=='fill' for row in statement_rows),len(run['trades']))
            self.assertEqual(statement_rows[-1]['row_type'],'fill')

    def module(self):
        from app import reporting
        return reporting

    def source(self):
        source=bars([(105,115,95,105)]*4);c=simulation.normalize(config())
        run=simulation.simulate(source,c)
        digest=hashlib.sha256(json.dumps(source,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        manifest=dict(venue=c['venue'],symbol=c['symbol'],start=0,end=240,base_seconds=60,
                      candles_sha256=digest,code_sha256='historical-code',bars=4,rules={'historical_rules_verified':False})
        result=dict(run,id='1'*32,kind='simulation',manifest=manifest,created_at='test')
        return source,c,result

    def test_saved_simulation_report_preserves_settings_metrics_and_escapes_title(self):
        m=self.module();source,c,result=self.source()
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as target:
            research=Research(Mock(load=Mock(return_value=source)),Path(target)/'research')
            research.jobs[result['id']]=dict(id=result['id'],status='done')
            research.write(research.path(result['id']),result)
            payload=m.request(research,{'source_id':result['id'],'title':'<script>bad()</script>','interval':'1m'})
            meta=m.create(research,'2'*32,payload)
            folder=Path(target)/'reports'/meta['id']
            self.assertEqual(meta['metrics'],result['metrics'])
            self.assertEqual(json.loads((folder/'run.json').read_text(encoding='utf-8'))['config'],c)
            page=(folder/'index.html').read_text(encoding='utf-8')
            self.assertNotIn('<script>bad()</script>',page)
            self.assertIn('&lt;script&gt;',page)
            self.assertTrue((folder/'plotly.min.js').is_file())
            self.assertTrue((folder/'trades.csv').read_bytes().startswith(b'\xef\xbb\xbf'))

    def test_changed_source_data_blocks_report(self):
        m=self.module();source,c,result=self.source()
        source[0]['close']=104
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as target:
            research=Research(Mock(load=Mock(return_value=source)),Path(target)/'research')
            research.jobs[result['id']]=dict(id=result['id'],status='done');research.write(research.path(result['id']),result)
            with self.assertRaisesRegex(ValueError,'измен'):
                m.create(research,'2'*32,m.request(research,{'source_id':result['id']}))

    def test_selected_optimization_row_is_replayed_and_metrics_must_match(self):
        m=self.module();source,c,result=self.source()
        optimization=dict(id='3'*32,kind='optimization',settings=c,manifest=result['manifest'],rank_by='total_pnl',best_id=5,
                          training_start=0,training_end=240,holdout_pct=0,holdout_best=None,
                          rows=[dict(id=5,valid=True,parameters={k:c[k] for k in ('lower','upper','intervals')},metrics=result['metrics'])],
                          search={'method':'genetic','coverage_pct':.2,'exhaustive':False})
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as target:
            research=Research(Mock(load=Mock(return_value=source)),Path(target)/'research')
            research.jobs[optimization['id']]=dict(id=optimization['id'],status='done')
            research.write(research.path(optimization['id']),optimization)
            payload=m.request(research,{'source_id':optimization['id'],'row_id':5})
            with patch('app.experiments.prepare',return_value=(source,c,result['manifest'])):
                meta=m.create(research,'4'*32,payload)
            self.assertEqual(meta['selected_row_id'],5)
            self.assertTrue(meta['metrics_match'])
            self.assertEqual(meta['metrics'],result['metrics'])
            broken={**result,'metrics':{**result['metrics'],'total_pnl':999}}
            with patch('app.experiments.prepare',return_value=(source,c,result['manifest'])),patch('app.simulation.simulate',return_value=broken):
                with self.assertRaisesRegex(ValueError,'совпад'):
                    m.create(research,'5'*32,payload)
            self.assertFalse((Path(target)/'reports'/('5'*32)).exists())


if __name__=='__main__':unittest.main()
