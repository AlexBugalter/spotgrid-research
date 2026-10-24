import unittest


class SymbolTests(unittest.TestCase):
    def test_binance_uses_explicit_base_quote_and_active_spot_status(self):
        from app import symbols
        item=dict(symbol='ETHBTC',baseAsset='ETH',quoteAsset='BTC',status='TRADING',isSpotTradingAllowed=True,
                  filters=[{'filterType':'PRICE_FILTER','tickSize':'.000001'},
                           {'filterType':'LOT_SIZE','stepSize':'.0001'},
                           {'filterType':'NOTIONAL','minNotional':'.0001'}])
        result=symbols.parse_catalog('binance',{'symbols':[item,{**item,'symbol':'OLDBTC','status':'BREAK'}]})
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['quote_asset'],'BTC')
        self.assertEqual(result[0]['base_asset'],'ETH')

    def test_bybit_requires_spot_trading_status_and_preserves_precision(self):
        from app import symbols
        item=dict(symbol='SOLUSDC',baseCoin='SOL',quoteCoin='USDC',status='Trading',
                  priceFilter={'tickSize':'.001'},lotSizeFilter={'basePrecision':'.00001','minOrderAmt':'5'})
        result=symbols.parse_catalog('bybit',{'retCode':0,'result':{'list':[item]}})
        self.assertEqual(result[0]['base_asset'],'SOL')
        self.assertEqual(result[0]['quote_asset'],'USDC')
        self.assertEqual(result[0]['rules']['quantity_step'],'.00001')

    def test_new_pair_has_no_invented_investment_or_snapshot(self):
        from app import symbols
        p=symbols.new_profile('binance',dict(symbol='SOLUSDC',base_asset='SOL',quote_asset='USDC'))
        self.assertTrue(p['custom'])
        self.assertIsNone(p['investment'])
        self.assertIsNone(p['approximate_equity'])
        self.assertIsNone(p['start_utc'])


if __name__=='__main__':unittest.main()
