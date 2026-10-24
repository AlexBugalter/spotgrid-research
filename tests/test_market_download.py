import json
import tempfile
import unittest
import urllib.error
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from app import market


class BinanceRecentFallbackTests(unittest.TestCase):
    def test_recent_missing_archive_falls_back_and_saves_only_closed_rows_idempotently(self):
        test_root = Path(__file__).resolve().parent
        now = datetime.now(timezone.utc).replace(hour=0, minute=2, second=30, microsecond=0)
        day_start = int(datetime.combine(now.date(), datetime.min.time(), timezone.utc).timestamp())
        payload = json.dumps([
            [day_start * 1000, '100', '101', '99', '100.5', '2'],
            [(day_start + 60) * 1000, '100.5', '102', '100', '101', '3'],
            [(day_start + 120) * 1000, '101', '103', '100', '102', '4'],
        ]).encode()

        def missing_archive(_store, _symbol, relative, _progress):
            raise urllib.error.HTTPError(relative, 404, 'not found', {}, None)

        with tempfile.TemporaryDirectory(dir=test_root) as folder:
            store = market.Store(Path(folder) / 'quotes.sqlite3')
            with patch.object(market, 'DATA', Path(folder)), \
                 patch.object(market, 'utc_now', return_value=now, create=True), \
                 patch.object(market, 'binance_zip', side_effect=missing_archive), \
                 patch.object(market, 'request', return_value=payload) as request:
                result = market.download(store, 'binance', 'BTCUSDT', day_start, day_start + 86400)
                again = market.download(store, 'binance', 'BTCUSDT', day_start, day_start + 86400)

            self.assertEqual(result['added'], 2)
            self.assertEqual(result['warnings'], [])
            self.assertEqual(again['added'], 0)
            self.assertEqual(len(store.load('binance', 'BTCUSDT', day_start, day_start + 86400)), 2)
            self.assertEqual(request.call_count, 2)


if __name__ == '__main__':
    unittest.main()
