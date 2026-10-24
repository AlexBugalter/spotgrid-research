import unittest
from pathlib import Path


ROOT=Path(__file__).resolve().parents[1]


class SyntheticPathUiTests(unittest.TestCase):
    def test_execution_path_selector_offers_synthetic_ohlc(self):
        html=(ROOT/'app'/'static'/'index.html').read_text(encoding='utf-8')
        self.assertIn('<option value="synthetic">Синтетический путь OHLC · 48 подотрезков</option>',html)
        self.assertIn('исполнения эквивалентны OLHC в текущем движке',html)
        self.assertIn('фактические тики он не восстанавливает',html)

    def test_saved_html_report_labels_synthetic_path(self):
        javascript=(ROOT/'app'/'static'/'report.js').read_text(encoding='utf-8')
        self.assertIn("synthetic:'Синтетический OHLC · 48 подотрезков'",javascript)

    def test_simulation_chart_note_identifies_synthetic_path(self):
        import tempfile

        from app import simulation
        from app.research import Research
        from test_simulation import bars,config

        source=bars([(105,115,95,108)])
        settings=simulation.normalize(config(path='synthetic'))
        result=simulation.simulate(source,settings)
        job_id='a'*32

        class Store:
            def load(self,*args,**kwargs):
                return source

        with tempfile.TemporaryDirectory() as folder:
            research=Research(Store(),Path(folder)/'research')
            research.jobs[job_id]={'id':job_id,'status':'done'}
            research.write(research.path(job_id),{
                **result,'id':job_id,'kind':'simulation',
                'manifest':{'venue':'bybit','symbol':'ETHUSDT','start':0,'end':60,'base_seconds':60},
            })
            chart=research.chart(job_id,60)
        self.assertIn('синтетический OHLC (48 линейных подотрезков)',chart['chart']['equity_note'])


if __name__=='__main__':
    unittest.main()
