import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class HistoryRefreshUITests(unittest.TestCase):
    def test_refresh_action_is_separate_from_chart_date_range(self):
        html = (ROOT / 'app' / 'static' / 'index.html').read_text(encoding='utf-8')
        script = (ROOT / 'app' / 'static' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('id="refreshHistory"', html)
        self.assertIn('Подкачать до последней закрытой свечи', html)
        self.assertIn("api('/api/refresh-history',{venue:p.venue,symbol:p.symbol})", script)
        refresh = script.split('async function refreshHistory()', 1)[1].split('\n', 1)[0]
        self.assertNotIn("$('start')", refresh)
        self.assertNotIn("$('end')", refresh)


if __name__ == '__main__':
    unittest.main()
