import unittest
from unittest.mock import patch

from pydantic import ValidationError

from app.mcp_server import BotSettings,ZoneRequest,run_zones


def valid_settings(**changes):
    values=dict(venue='binance',symbol='BTCUSDT',lower=60000.,upper=70000.,intervals=10,
                investment=300.,mode='arithmetic',path='synthetic')
    values.update(changes)
    return values


class McpPathTests(unittest.TestCase):
    def test_bot_settings_accepts_synthetic_path(self):
        settings=BotSettings(**valid_settings())
        self.assertEqual(settings.path,'synthetic')

    def test_bot_settings_rejects_unknown_path(self):
        with self.assertRaises(ValidationError):
            BotSettings(**valid_settings(path='random'))

    def test_zone_tool_sends_sorted_utc_span_and_both_policies_request(self):
        request=ZoneRequest(settings=BotSettings(**valid_settings()),zones=[
            dict(start='2026-10-19',end='2026-10-20',lower=62000.,upper=72000.,intervals=8),
            dict(start='2026-10-18',end='2026-10-19',lower=60000.,upper=70000.,intervals=10)])
        with patch('app.mcp_server.client.call',return_value={'id':'a'*32}) as call:
            result=run_zones(request)
        self.assertEqual(result['id'],'a'*32)
        path,payload=call.call_args.args
        self.assertEqual(path,'/api/research/zones')
        self.assertEqual((payload['start'],payload['end']),('2026-10-18','2026-10-20'))
        self.assertEqual(len(payload['zones']),2)


if __name__=='__main__':
    unittest.main()
