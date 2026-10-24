import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import market


class BybitRetryTests(unittest.TestCase):
    def test_transient_server_response_is_logged_and_retried(self):
        root=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix='retry-test-',dir=root) as folder:
            self.assertTrue(Path(folder).resolve().is_relative_to(root))
            bad=json.dumps({'retCode':10016,'retMsg':'internal error'}).encode()
            good=json.dumps({'retCode':0,'result':{'list':[]}}).encode()
            with patch.object(market,'DATA',Path(folder)),patch.object(market,'request',side_effect=[bad,good]) as request,patch('time.sleep'):
                _,body=market.bybit_page('https://api.bybit.com/test')
            self.assertEqual(body['retCode'],0)
            self.assertEqual(request.call_count,2)
            self.assertEqual(len(list((Path(folder)/'raw/bybit/errors').glob('*.json'))),1)

    def test_invalid_parameters_are_not_retried(self):
        root=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix='retry-test-',dir=root) as folder:
            self.assertTrue(Path(folder).resolve().is_relative_to(root))
            bad=json.dumps({'retCode':10001,'retMsg':'invalid symbol'}).encode()
            with patch.object(market,'DATA',Path(folder)),patch.object(market,'request',return_value=bad) as request,patch('time.sleep'):
                with self.assertRaises(ValueError):market.bybit_page('https://api.bybit.com/test')
            self.assertEqual(request.call_count,1)

    def test_retries_stop_after_three_failed_responses(self):
        root=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(prefix='retry-test-',dir=root) as folder:
            self.assertTrue(Path(folder).resolve().is_relative_to(root))
            bad=json.dumps({'retCode':10016,'retMsg':'internal error'}).encode()
            with patch.object(market,'DATA',Path(folder)),patch.object(market,'request',return_value=bad) as request,patch('time.sleep'):
                with self.assertRaises(ValueError):market.bybit_page('https://api.bybit.com/test')
            self.assertEqual(request.call_count,3)


if __name__=='__main__':unittest.main()
