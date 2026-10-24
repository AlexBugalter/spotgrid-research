"""Exercise real local quotes, new pairs, simulation and optimization through HTTP."""
import json
import time
from datetime import datetime,timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from urllib.parse import urlencode

BASE='http://127.0.0.1:8766'
ROOT=Path(__file__).resolve().parents[1]


def api(path,body=None,expected=200):
    request=Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,
                    headers={'Content-Type':'application/json'})
    try:
        with urlopen(request,timeout=30) as response:
            code=response.status;result=json.load(response)
    except HTTPError as exc:
        code=exc.code;result=json.load(exc)
    assert code==expected,(path,code,result)
    return result


def wait(job):
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        current=api('/api/research/job?id='+job['id'])
        if current['status']!='running':return current
        time.sleep(.15)
    raise AssertionError('Research timeout')


def download(venue,symbol,start,end):
    job=api('/api/download',dict(venue=venue,symbol=symbol,start=start,end=end),202)
    deadline=time.monotonic()+180
    while time.monotonic()<deadline:
        current=next(j for j in api('/api/jobs') if j['id']==job['id'])
        if current['status']!='running':
            assert current['status']=='done',current
            return current
        time.sleep(.3)
    raise AssertionError('Download timeout')


def run():
    result=dict(checked_at=datetime.now(timezone.utc).isoformat(),pairs=[],checks=[])
    for venue,symbol in [('binance','SOLUSDT'),('bybit','ETHBTC')]:
        catalog=api('/api/markets?venue='+venue)
        p=api('/api/pairs',dict(venue=venue,symbol=symbol))
        api('/api/pairs',dict(venue=venue,symbol='NOTREALUSDT'),400)
        fetched=download(venue,symbol,'2026-10-14','2026-10-21')
        view=api('/api/view?'+urlencode(dict(strategy=p['id'],start='2026-10-14',end='2026-10-21',interval='15m')))
        assert len(view['candles'])==672
        price=view['first_price'];digits=8 if p['quote_asset']=='BTC' else 2
        settings=dict(venue=venue,symbol=symbol,base_asset=p['base_asset'],quote_asset=p['quote_asset'],mode='arithmetic',
                      lower=round(price*.9,digits),upper=round(price*1.1,digits),intervals=20,
                      investment=.1 if p['quote_asset']=='BTC' else 300,fee_pct=.1,taker_fee_pct=.1,path='olhc')
        payload=dict(start='2026-10-14',end='2026-10-21',settings=settings)
        job=wait(api('/api/research/simulate',payload,202));assert job['status']=='done',job
        calculated=api('/api/research/result?id='+job['id'])
        assert calculated['config']['quote_asset']==p['quote_asset']
        assert calculated['manifest']['bars']==10080
        assert calculated['metrics']['cash']>=0 and calculated['metrics']['base']>=0
        result['pairs'].append(dict(venue=venue,symbol=symbol,quote_asset=p['quote_asset'],catalog_size=len(catalog['pairs']),
                                    download=fetched['result'],run_id=job['id'],metrics=calculated['metrics']))
        if venue=='binance':
            low=settings['lower'];high=settings['upper']
            ranges=dict(lower=dict(min=round(low*.98,2),max=round(low*1.02,2),step=round(low*.02,2)),
                        upper=dict(min=high,max=high,step=1),intervals=dict(min=15,max=25,step=5))
            opt=wait(api('/api/research/optimize',{**payload,'ranges':ranges,'rank_by':'total_pnl','holdout_pct':20},202))
            assert opt['status']=='done',opt
            table=api('/api/research/result?id='+opt['id'])
            best=next(r for r in table['rows'] if r['id']==table['best_id'])
            repeated=wait(api('/api/research/open',dict(id=opt['id'],row=table['best_id']),202));assert repeated['status']=='done',repeated
            repeated=api('/api/research/result?id='+repeated['id'])
            assert repeated['metrics']==best['metrics']
            assert table['selection']=='in_sample_only' and table['holdout_best'] is not None
            result['optimization']=dict(id=opt['id'],combinations=table['combinations'],valid=table['valid_count'],
                                         best_id=table['best_id'],winner_reproduced=True,holdout_used_for_selection=False)
            # Cancel while input verification is still in progress; no partial result is labelled done.
            cancelled=api('/api/research/optimize',{**payload,'ranges':ranges},202)
            api('/api/research/cancel',dict(id=cancelled['id']))
            cancelled=wait(cancelled);assert cancelled['status']=='cancelled',cancelled
            result['checks'].append('cancellation reaches cancelled status')
    result['checks']+=['new pairs on both venues','BTC quote currency preserved','672 display / 10080 underlying minute bars',
                       'unknown spot pair rejected','optimization winner equals repeated full simulation',
                       'holdout excluded from winner selection','nonnegative assets']
    folder=ROOT/'artifacts/research-2026-10-21';folder.mkdir(exist_ok=True)
    (folder/'api-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2),flush=True)


if __name__=='__main__':run()
