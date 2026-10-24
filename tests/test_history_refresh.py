import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app import server
from app.market import Store


class HistoryRefreshTests(unittest.TestCase):
    def test_refresh_ignores_chart_end_and_starts_at_oldest_internal_gap(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(dir=root) as folder:
            store = Store(Path(folder) / 'quotes.sqlite3')
            start = int(datetime(2026, 10, 15, tzinfo=timezone.utc).timestamp())
            times = (start, start + 60, start + 5 * 86400)
            bars = [dict(t=t, open=100, high=101, low=99, close=100, volume=1, seconds=60)
                    for t in times]
            store.save('binance', 'BTCUSDT', bars, 'fixture', 'history-refresh-fixture')
            now = datetime.fromtimestamp(start + 6 * 86400 + 37, timezone.utc)
            with patch.object(server, 'STORE', store), patch.object(server.market, 'utc_now', return_value=now):
                window = server.history_refresh_window('binance', 'BTCUSDT')

            self.assertEqual(store.first_gap('binance', 'BTCUSDT'), start + 120)
            self.assertEqual(window, (start + 120, start + 6 * 86400, False))

    def test_refresh_without_history_requests_the_last_24_hours(self):
        root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(dir=root) as folder:
            store = Store(Path(folder) / 'quotes.sqlite3')
            now = datetime(2026, 10, 23, 12, 34, 56, tzinfo=timezone.utc)
            with patch.object(server, 'STORE', store), patch.object(server.market, 'utc_now', return_value=now):
                start, end, older_gap = server.history_refresh_window('binance', 'BTCUSDT')
            self.assertEqual(end, int(now.timestamp() // 60 * 60))
            self.assertEqual(end - start, 86400)
            self.assertFalse(older_gap)


if __name__ == '__main__':
    unittest.main()
