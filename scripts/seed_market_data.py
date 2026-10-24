"""Download real spot history, retaining archives and checksums."""
import argparse
from app.market import Store,download,timestamp

p=argparse.ArgumentParser()
p.add_argument('--venue',choices=['binance','bybit'],required=True)
p.add_argument('--symbol',required=True)
p.add_argument('--start',required=True)
p.add_argument('--end',required=True)
args=p.parse_args()
print(download(Store(),args.venue,args.symbol,timestamp(args.start),timestamp(args.end),lambda x:print(x,flush=True)))
