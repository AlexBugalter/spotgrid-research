import unittest
from unittest.mock import patch

from app import server


class EmptyStore:
    def catalog(self):
        return []

    def load(self, *args):
        return []


class ViewValidationTests(unittest.TestCase):
    def test_invalid_fees_are_rejected_even_without_candles_or_executions(self):
        with patch.object(server,'STORE',EmptyStore()):
            for profile in ('test-btc-profile','test-bybit-profile'):
                for fee in ('NaN','Infinity','-0.1','5','oops'):
                    with self.subTest(profile=profile,fee=fee):
                        with self.assertRaises(ValueError):
                            server.view({'strategy':[profile],'fee':[fee]})


if __name__=='__main__':
    unittest.main()
