"""A long selected period must stay visible while zoom reveals source candles."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import server
from app.market import Store
from app.research import Research


START = 1788220800  # 2026-09-01 00:00 UTC
MINUTES = 8 * 1440
END = START + MINUTES * 60


def sample_bars():
    return [dict(t=START + i * 60, open=100.0, high=101.0, low=99.0,
                 close=100.0, volume=1.0, seconds=60) for i in range(MINUTES)]


class ChartWindowTests(unittest.TestCase):
    def test_history_overview_covers_full_range_and_zoom_shows_minutes(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
            store = Store(Path(folder) / 'quotes.sqlite3')
            store.save('binance', 'BTCUSDT', sample_bars(), 'fixture', 'history-fixture')
            profile = server.symbols.new_profile('binance', dict(
                symbol='BTCUSDT', base_asset='BTC', quote_asset='USDT'))
            query = {'strategy': [profile['id']], 'start': [str(START)],
                     'end': [str(END)], 'interval': ['1m']}
            with (patch.object(server, 'STORE', store),
                  patch.object(server, 'PROFILES', [profile]),
                  patch.object(server, 'ORDER_CACHE', {profile['id']: []})):
                overview = server.view(query)
                zoom = server.view(query | {
                    'window_start': [str(START + 2 * 86400)],
                    'window_end': [str(START + 3 * 86400)],
                })
            self.assertEqual(overview['candles'][0]['t'], START)
            self.assertEqual(overview['candles'][-1]['t'] + overview['display_seconds'], END)
            self.assertLessEqual(len(overview['candles']), 7000)
            self.assertGreater(overview['display_seconds'], 60)
            self.assertEqual(zoom['display_seconds'], 60)
            self.assertEqual(len(zoom['candles']), 1440)
            self.assertEqual(zoom['candles'][0]['t'], START + 2 * 86400)
            self.assertEqual(zoom['candles'][-1]['t'], START + 3 * 86400 - 60)

    def test_saved_simulation_overview_and_zoom_cover_requested_window(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as folder:
            root = Path(folder)
            store = Store(root / 'quotes.sqlite3')
            store.save('binance', 'BTCUSDT', sample_bars(), 'fixture', 'simulation-fixture')
            research = Research(store, root / 'research')
            jid = 'a' * 32
            research.jobs[jid] = {'id': jid, 'status': 'done'}
            research.write(research.path(jid), {
                'kind': 'simulation',
                'manifest': {'venue': 'binance', 'symbol': 'BTCUSDT',
                             'start': START, 'end': END, 'base_seconds': 60},
                'equity': [], 'trades': [], 'levels': [], 'config': {'path': 'olhc'},
            })
            overview = research.chart(jid, 60)
            zoom = research.chart(jid, 60, window_start=START + 2 * 86400,
                                  window_end=START + 3 * 86400)
            self.assertEqual(overview['chart']['candles'][0]['t'], START)
            self.assertEqual(overview['chart']['candles'][-1]['t'] + overview['chart']['display_seconds'], END)
            self.assertEqual(zoom['chart']['display_seconds'], 60)
            self.assertEqual(len(zoom['chart']['candles']), 1440)


if __name__ == '__main__':
    unittest.main()
