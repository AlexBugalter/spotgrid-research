import unittest

from pydantic import ValidationError

from app.mcp_server import BotSettings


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


if __name__=='__main__':
    unittest.main()
