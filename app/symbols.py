"""Public active spot instruments and user-selected research pairs."""
import hashlib
import json
from datetime import datetime,timezone

from . import market

URLS={'binance':'https://api.binance.com/api/v3/exchangeInfo',
      'bybit':'https://api.bybit.com/v5/market/instruments-info?category=spot&limit=1000'}


def parse_catalog(venue,body):
    result=[]
    if venue=='binance':
        for item in body['symbols']:
            if item['status']!='TRADING' or not item.get('isSpotTradingAllowed',False):continue
            filters={f['filterType']:f for f in item['filters']}
            rule=dict(price_tick=filters['PRICE_FILTER']['tickSize'],quantity_step=filters['LOT_SIZE']['stepSize'],
                      min_notional=filters.get('NOTIONAL',filters.get('MIN_NOTIONAL',{})).get('minNotional','0'))
            result.append(dict(symbol=item['symbol'],base_asset=item['baseAsset'],quote_asset=item['quoteAsset'],rules=rule))
    elif venue=='bybit':
        if body.get('retCode')!=0:raise ValueError(body.get('retMsg','Ошибка каталога Bybit'))
        for item in body['result']['list']:
            if item.get('status')!='Trading':continue
            rule=dict(price_tick=item['priceFilter']['tickSize'],quantity_step=item['lotSizeFilter']['basePrecision'],
                      min_notional=item['lotSizeFilter']['minOrderAmt'])
            result.append(dict(symbol=item['symbol'],base_asset=item['baseCoin'],quote_asset=item['quoteCoin'],rules=rule))
    else:raise ValueError('Неизвестная биржа')
    return sorted(result,key=lambda x:(x['quote_asset']!='USDT',x['quote_asset'],x['symbol']))


def catalog(venue,refresh=False):
    if venue not in URLS:raise ValueError('Неизвестная биржа')
    folder=market.DATA/'markets';folder.mkdir(parents=True,exist_ok=True)
    file=folder/(venue+'.json')
    if refresh or not file.is_file():
        raw=market.request(URLS[venue]);pairs=parse_catalog(venue,json.loads(raw))
        if not pairs:raise ValueError('Биржа вернула пустой каталог spot-пар')
        record=dict(venue=venue,checked_at=datetime.now(timezone.utc).isoformat(),url=URLS[venue],
                    sha256=hashlib.sha256(raw).hexdigest(),pairs=pairs,
                    grid_product_eligibility_verified=False)
        (folder/(venue+'-raw.json')).write_bytes(raw)
        temporary=file.with_suffix('.tmp');temporary.write_text(json.dumps(record,ensure_ascii=False),encoding='utf-8');temporary.replace(file)
    return json.loads(file.read_text(encoding='utf-8'))


def instrument(venue,symbol):
    market.validate(venue,symbol)
    record=catalog(venue)
    pair=next((p for p in record['pairs'] if p['symbol']==symbol),None)
    if pair is None:raise ValueError('Пара не найдена среди активных spot-инструментов. Обновите каталог биржи')
    rules={k:record[k] for k in ('venue','checked_at','url','sha256')}
    rules.update(pair,historical_rules_verified=False)
    folder=market.DATA/'rules';folder.mkdir(exist_ok=True)
    path=folder/f'{venue}-{symbol}.json'
    if not path.is_file():
        path.write_text(json.dumps(rules,indent=2),encoding='utf-8')
    return rules


def new_profile(venue,pair):
    return dict(venue=venue,symbol=pair['symbol'],base_asset=pair['base_asset'],quote_asset=pair['quote_asset'],
                id=f"pair:{venue}:{pair['symbol']}",strategy_id=None,custom=True,
                label=pair['base_asset']+'/'+pair['quote_asset'],mode='arithmetic',lower=None,upper=None,
                intervals=20,investment=None,fee_pct='.1',fee_status='Комиссия 0,1% — допущение. Укажите фактический тариф для этой пары.',
                snapshot_date='Эталон бота не предоставлен',approximate_equity=None,total_profit=None,grid_profit=None,
                floating_profit=None,start_utc=None,export_end_utc=None,created_local='Исследование новой пары',
                identity='Нет эталонных исполнений; доступен исследовательский расчёт',quantity_per_order_csv=None,
                trailing_up=False,sell_all_on_stop=False,trigger_price=None,take_profit=None,stop_loss=None,
                reserve_quote=None,reserve_base=None)


def saved_profiles():
    file=market.DATA/'user_pairs.json'
    return json.loads(file.read_text(encoding='utf-8')) if file.is_file() else []


def save_profiles(profiles):
    file=market.DATA/'user_pairs.json';temporary=file.with_suffix('.tmp')
    temporary.write_text(json.dumps([p for p in profiles if p.get('custom')],ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(file)
