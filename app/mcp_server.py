"""Official SDK stdio MCP adapter for the local Spot Grid application."""
from pathlib import Path
from functools import wraps
import base64
import time
from typing import Annotated,Literal,Any

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel,ConfigDict,Field,model_validator

from .agent_client import LocalClient,ROOT
from . import market

Venue=Literal['binance','bybit']
Symbol=Annotated[str,Field(pattern=r'^[A-Z0-9]{2,32}$',description='Exchange symbol, e.g. SOLUSDT or ETHBTC; no slash.')]
JobId=Annotated[str,Field(pattern=r'^[0-9a-f]{32}$')]
Interval=Literal['1m','5m','15m','30m','1h','4h','1d']
Rank=Literal['total_pnl','return_pct','max_drawdown_pct','realized_pnl','grid_profit_model','fees_quote','cycles','final_equity']
ParameterSort=Literal['lower','upper','intervals','trigger_price','take_profit','stop_loss','sell_all_on_stop']


class Model(BaseModel):
    model_config=ConfigDict(extra='forbid',allow_inf_nan=False,strict=True)


class BotSettings(Model):
    venue:Venue
    symbol:Symbol
    lower:float=Field(gt=0,description='Lower grid price, in quote currency.')
    upper:float=Field(gt=0,description='Upper grid price, in quote currency.')
    intervals:int=Field(ge=2,le=500,description='N intervals, N+1 levels; Bybit maximum 200.')
    investment:float=Field(gt=0,description='Starting capital in the symbol quote asset, not always USDT.')
    mode:Literal['arithmetic','geometric']='arithmetic'
    fee_pct:float=Field(default=.1,ge=0,lt=5,description='Maker commission in percent; .1 means 0.1%. Assumption until verified.')
    taker_fee_pct:float=Field(default=.1,ge=0,lt=5)
    slippage_bps:float=Field(default=0,ge=0,le=1000)
    reserve_pct:float|None=Field(default=None,ge=0,le=20,description='Quote reserve percent; omitted uses venue default.')
    base_reserve_orders:float|None=Field(default=None,ge=0,le=10)
    path:Literal['olhc','ohlc','synthetic']='olhc'
    end_mode:Literal['mark','liquidate']='mark'
    trigger_price:float|None=Field(default=None,gt=0)
    take_profit:float|None=Field(default=None,gt=0)
    stop_loss:float|None=Field(default=None,gt=0)
    sell_all_on_stop:bool=False

    @model_validator(mode='after')
    def valid_grid(self):
        if self.lower>=self.upper:raise ValueError('upper must exceed lower')
        if self.venue=='bybit' and (self.intervals>200 or self.mode!='arithmetic'):
            raise ValueError('Current Bybit model supports arithmetic grids with at most 200 intervals')
        return self


class BacktestRequest(Model):
    settings:BotSettings
    start:str=Field(min_length=10,max_length=40,description='UTC date/time, e.g. 2026-10-14. Inclusive.')
    end:str=Field(min_length=10,max_length=40,description='UTC date/time, e.g. 2026-10-21. Exclusive.')


class TradingZone(Model):
    start:str=Field(min_length=10,max_length=40,description='UTC zone start, inclusive; aligned to source candles.')
    end:str=Field(min_length=10,max_length=40,description='UTC zone end, exclusive; aligned to source candles.')
    lower:float=Field(gt=0)
    upper:float=Field(gt=0)
    intervals:int=Field(ge=2,le=500)

    @model_validator(mode='after')
    def valid_bounds(self):
        if self.upper<=self.lower or market.timestamp(self.end)<=market.timestamp(self.start):
            raise ValueError('Zone upper must exceed lower and end must follow start')
        return self


class ZoneRequest(Model):
    settings:BotSettings
    zones:list[TradingZone]=Field(min_length=1,max_length=24)


class PriceRange(Model):
    min:float=Field(gt=0)
    max:float=Field(gt=0)
    step:float=Field(gt=0)


class GridRange(Model):
    min:int=Field(ge=2,le=500)
    max:int=Field(ge=2,le=500)
    step:int=Field(ge=1,le=500)


class OptionalPriceRange(PriceRange):
    include_disabled:bool=Field(default=True,description='Also evaluate the disabled state (null); false searches only the supplied active prices.')


class Ranges(Model):
    lower:PriceRange
    upper:PriceRange
    intervals:GridRange
    trigger_price:OptionalPriceRange|None=Field(default=None,description='Optional search axis; omit to keep settings.trigger_price fixed.')
    take_profit:OptionalPriceRange|None=Field(default=None,description='Optional search axis; omit to keep settings.take_profit fixed.')
    stop_loss:OptionalPriceRange|None=Field(default=None,description='Optional search axis; omit to keep settings.stop_loss fixed.')
    sell_all_on_stop:bool|None=Field(default=None,description='Set true to evaluate both false and true; omit to keep settings.sell_all_on_stop fixed.')


class SearchControls(Model):
    method:Literal['full','adaptive','genetic']='adaptive'
    max_trials:int=Field(default=1000,ge=1,le=10000,description='New evaluations per run; stop at time or trial budget.')
    time_limit_seconds:int=Field(default=120,ge=1,le=1800)
    seed:int=Field(default=42,ge=0,le=4294967295)
    population_size:int=Field(default=40,ge=4,le=200)
    mutation_rate:float=Field(default=.2,ge=0,le=1,description='Per-gene probability, .2 means 20%; genetic method only.')
    workers:int=Field(default=1,ge=0,le=61,description='Local CPU processes: 0=automatic, 1=sequential reference, 2..61=parallel.')
    use_local:bool=True
    use_remote:bool=Field(default=False,description='Use enabled compatible LAN nodes from the Agents registry.')

    @model_validator(mode='after')
    def compute_resources(self):
        if not self.use_local and not self.use_remote:raise ValueError('Enable local or remote compute agents')
        return self


class OptimizationRequest(BacktestRequest):
    ranges:Ranges
    rank_by:Rank='total_pnl'
    holdout_pct:float=Field(default=20,ge=0,le=40,description='Untouched tail for winner check only; split rounds down to UTC midnight.')
    search:SearchControls=Field(default_factory=SearchControls)


client=LocalClient()
server=MCPServer('spotgrid_mcp',version='1.0.0',instructions=(
    'Local Binance/Bybit spot-grid research, not live trading. Long operations return job IDs: poll status, do not resubmit. '
    'Use one independent UI service, started with Start-SpotGrid.bat; MCP preflight never spawns it. Preserve UTC end-exclusive dates and original minute/second data. '
    'Sampled leaders are not global optima or forecasts. Keep holdout out of selection. Use create_report for a selected row; '
    'report generation verifies replay metrics. Read spotgrid://guide and the research/report skills for workflows.'))


def tool(name,readonly=True,external=False):
    def decorate(function):
        @wraps(function)
        def guarded(*args,**kwargs):
            try:return function(*args,**kwargs)
            except (ValueError,ConnectionError,OSError) as exc:raise ToolError(str(exc)) from exc
        return server.tool(name=name,annotations=ToolAnnotations(readOnlyHint=readonly,destructiveHint=False,
                           idempotentHint=readonly,openWorldHint=external),structured_output=True)(guarded)
    return decorate


@tool('spotgrid_ensure_service')
def ensure_service()->dict[str,Any]:
    """Preflight the independent UI service and workspace. If offline, returns actionable instructions to launch Start-SpotGrid.bat outside MCP. Never starts or stops processes."""
    return client.ensure()


@tool('spotgrid_status')
def status()->dict[str,Any]:
    """Read local data coverage and configured pairs. Does not start the service or a calculation."""
    data=client.health()
    return dict(url=client.base,workspace=data['workspace'],version=data['version'],catalog=data['catalog'],
                pairs=[{k:p.get(k) for k in ('id','venue','symbol','base_asset','quote_asset','custom','fee_pct','identity')} for p in data['profiles']],
                model='OHLC research model; exchange identity unverified; no live trading')


@tool('spotgrid_list_compute_agents')
def list_compute_agents()->dict[str,Any]:
    """Read local CPU resources, configured LAN agents and active optimization; secrets are redacted."""
    return client.call('/api/compute/agents')


@tool('spotgrid_add_compute_agent',readonly=False,external=True)
def add_compute_agent(name:str,url:str,token:str,slots:Annotated[int,Field(ge=1,le=61)]=1,cert_sha256:str='')->dict[str,Any]:
    """Register an explicitly authorized private-LAN node. HTTPS is required off loopback; pin self-signed certificates by SHA-256."""
    return client.call('/api/compute/agents/add',dict(name=name,url=url,token=token,slots=slots,cert_sha256=cert_sha256))


@tool('spotgrid_update_compute_agent',readonly=False)
def update_compute_agent(node_id:JobId,enabled:bool,slots:Annotated[int,Field(ge=1,le=61)]=1)->dict[str,Any]:
    """Enable/pause a registered node and set its concurrent process limit. Does not install or stop software on the PC."""
    return client.call('/api/compute/agents/update',dict(id=node_id,enabled=enabled,slots=slots))


@tool('spotgrid_probe_compute_agent',readonly=False,external=True)
def probe_compute_agent(node_id:JobId)->dict[str,Any]:
    """Check authenticated connection, protocol and engine compatibility of one registered node."""
    return client.call('/api/compute/agents/probe',dict(id=node_id))


@tool('spotgrid_delete_compute_agent',readonly=False)
def delete_compute_agent(node_id:JobId)->dict[str,Any]:
    """Remove one registered compute connection; does not delete files or uninstall a remote agent."""
    return client.call('/api/compute/agents/delete',dict(id=node_id))


@tool('spotgrid_search_pairs',external=True)
def search_pairs(venue:Venue,query:str='',quote:str='',offset:Annotated[int,Field(ge=0)]=0,
                 limit:Annotated[int,Field(ge=1,le=100)]=25,refresh:bool=False)->dict[str,Any]:
    """Search active exchange spot pairs, including exact tick/quantity/notional filters. refresh fetches the public catalog; native grid eligibility is unverified."""
    data=client.call('/api/markets/refresh',{'venue':venue}) if refresh else client.call('/api/markets',query={'venue':venue})
    needle=query.upper().replace('/','');rows=[p for p in data['pairs'] if needle in p['symbol'] and (not quote or p['quote_asset']==quote.upper())]
    rows.sort(key=lambda p:(p['symbol']!=needle,p['symbol']))
    return dict(rows=rows[offset:offset+limit],total=len(rows),offset=offset,checked_at=data['checked_at'],
                grid_product_eligibility_verified=False)


@tool('spotgrid_add_pair',readonly=False,external=True)
def add_pair(venue:Venue,symbol:Symbol)->dict[str,Any]:
    """Add a public spot pair to the local research workspace. Does not place orders or invent reference bot balances."""
    return client.call('/api/pairs',{'venue':venue,'symbol':symbol})


@tool('spotgrid_download_history',readonly=False,external=True)
def download_history(venue:Venue,symbol:Symbol,start:str,end:str)->dict[str,Any]:
    """Start downloading exchange OHLCV history into local storage. Up to one year per download. Poll job with kind='download'."""
    return client.call('/api/download',dict(venue=venue,symbol=symbol,start=start,end=end))


@tool('spotgrid_import_csv',readonly=False)
def import_csv(venue:Venue,symbol:Symbol,csv_path:str,seconds:Literal[1,60]=60)->dict[str,Any]:
    """Import CSV (up to 60 MB) or a ZIP containing one CSV (up to 55 MB) from inside this project; no arbitrary file reads."""
    file=Path(csv_path).resolve()
    suffix=file.suffix.lower()
    if not file.is_relative_to(ROOT) or suffix not in ('.csv','.zip') or not file.is_file():
        raise ValueError('Use an existing .csv or .zip inside the Spot Grid project, e.g. data/imports/quotes.zip')
    limit=55_000_000 if suffix=='.zip' else 60_000_000
    if file.stat().st_size>limit:raise ValueError(f'Split the {suffix[1:].upper()} into smaller files (limit {limit//1_000_000} MB)')
    if suffix=='.zip':
        return client.call('/api/import',dict(venue=venue,symbol=symbol,seconds=seconds,name=file.name,
                                zip_base64=base64.b64encode(file.read_bytes()).decode('ascii')))
    return client.call('/api/import',dict(venue=venue,symbol=symbol,seconds=seconds,name=file.name,
                            text=file.read_text(encoding='utf-8-sig')))


@tool('spotgrid_get_candles')
def get_candles(venue:Venue,symbol:Symbol,start:str,end:str,interval:Interval='1h',limit:Annotated[int,Field(ge=1,le=1000)]=200)->dict[str,Any]:
    """Read bounded candles from already downloaded history. Returns the latest limit rows; reports clipping explicitly. No downloading or synthetic upsampling."""
    result=client.call('/api/view',query=dict(strategy=client.profile_id(venue,symbol),start=start,end=end,interval=interval))
    return dict(rows=result['candles'][-limit:],returned=min(limit,len(result['candles'])),
                clipped=result['clipped'] or len(result['candles'])>limit,
                base_seconds=result['base_seconds'],display_seconds=result['display_seconds'],
                aggregated=result['aggregated'],source=result['source'])


@tool('spotgrid_volatility')
def volatility(venue:Venue,symbol:Symbol,start:str,end:str,timezone:Literal['UTC','Europe/Kyiv']='UTC')->dict[str,Any]:
    """Analyze descriptive minute-return volatility and hour/weekday/month/season patterns. Does not establish predictive seasonality."""
    data=client.call('/api/volatility',query=dict(strategy=client.profile_id(venue,symbol),start=start,end=end,timezone=timezone))
    return {k:v for k,v in data.items() if k not in ('hours','days')}


@tool('spotgrid_run_backtest',readonly=False)
def run_backtest(request:BacktestRequest)->dict[str,Any]:
    """Start an independent spot-grid backtest on the full requested UTC period. Requires complete minute/second history. Returns job ID immediately."""
    return client.call('/api/research/simulate',request.model_dump(exclude_none=True))


@tool('spotgrid_run_zones',readonly=False)
def run_zones(request:ZoneRequest)->dict[str,Any]:
    """Backtest 1–24 nonoverlapping UTC chart zones with both handoff policies: sell base to quote, or carry base and quote with any needed rebalance. Returns one job ID; poll status."""
    data=request.model_dump(exclude_none=True)
    data['start']=min(request.zones,key=lambda z:market.timestamp(z.start)).start
    data['end']=max(request.zones,key=lambda z:market.timestamp(z.end)).end
    return client.call('/api/research/zones',data)


@tool('spotgrid_optimize',readonly=False)
def optimize(request:OptimizationRequest)->dict[str,Any]:
    """Start bounded full/adaptive/genetic optimization. Optional ranges can search activation, TP/SL (including disabled), and sell-all-on-stop. Trailing Up is unsupported; holdout never selects the winner."""
    return client.call('/api/research/optimize',request.model_dump(exclude_none=True))


@tool('spotgrid_resume_optimization',readonly=False)
def resume_optimization(research_id:JobId,new_trials:Annotated[int,Field(ge=1,le=10000)]=1000,
                        time_limit_seconds:Annotated[int,Field(ge=1,le=1800)]=120)->dict[str,Any]:
    """Continue a saved search with cached scores and unchanged original inputs/method/seed/GA settings. Data or code changes block mixing results."""
    r=client.call('/api/research/summary',query={'id':research_id})
    if r['kind']!='optimization' or not r.get('search'):raise ValueError('Select a saved optimization with resumable search metadata')
    options={**r['search'],'max_trials':new_trials,'time_limit_seconds':time_limit_seconds}
    return client.call('/api/research/optimize',dict(settings=r['settings'],start=r['manifest']['start'],end=r['manifest']['end'],
                       ranges=r['ranges'],rank_by=r['rank_by'],holdout_pct=r['holdout_pct'],search=options,resume_from=research_id))


@tool('spotgrid_list_jobs')
def list_jobs(kind:Literal['research','download']='research',limit:Annotated[int,Field(ge=1,le=100)]=20)->dict[str,Any]:
    """List recent research/backtest/report jobs or current-session quote downloads."""
    jobs=client.call('/api/research/jobs' if kind=='research' else '/api/jobs')
    return dict(rows=jobs[:limit] if kind=='research' else jobs[-limit:],total=len(jobs))


@tool('spotgrid_get_job')
def get_job(job_id:JobId,kind:Literal['research','download']='research',wait_seconds:Annotated[int,Field(ge=0,le=10)]=0)->dict[str,Any]:
    """Poll job status, progress, generation and ETA; optional bounded wait up to 10 seconds. Never starts duplicate work."""
    deadline=time.monotonic()+wait_seconds
    while True:
        if kind=='research':result=client.call('/api/research/job',query={'id':job_id})
        else:
            result=next((j for j in client.call('/api/jobs') if j['id']==job_id),None)
            if result is None:raise ValueError('Download job is not present in this server session')
        if result['status']!='running' or time.monotonic()>=deadline:
            for key in ('report_url','json_url','csv_url','statement_url','summary_url'):
                if result.get(key):result[key]=client.base+result[key]
            return result
        time.sleep(min(.5,max(0,deadline-time.monotonic())))


@tool('spotgrid_cancel_job',readonly=False)
def cancel_job(job_id:JobId)->dict[str,Any]:
    """Request stopping one research/backtest/report job. Completed optimization evaluations are saved; downloads do not support this cancellation tool."""
    return client.call('/api/research/cancel',{'id':job_id})


@tool('spotgrid_get_result')
def get_result(research_id:JobId)->dict[str,Any]:
    """Read compact saved settings, metrics, provenance, search coverage and holdout. No huge trade/equity arrays; use report/trade tools for details."""
    result=client.call('/api/research/summary',query={'id':research_id})
    if result['kind']=='report':
        for key in ('report_url','json_url','csv_url','statement_url','summary_url'):result[key]=client.base+result[key]
    return result


@tool('spotgrid_optimization_rows')
def optimization_rows(research_id:JobId,sort:Rank|ParameterSort='total_pnl',
                      direction:Literal[-1,1]=-1,offset:Annotated[int,Field(ge=0)]=0,valid_only:bool=True)->dict[str,Any]:
    """Read 25 sorted evaluated candidates. direction -1 means descending. Sorting never changes the original selected winner or holdout."""
    return client.call('/api/research/rows',query=dict(id=research_id,sort=sort,direction=direction,offset=offset,valid_only=int(valid_only)))


@tool('spotgrid_open_candidate',readonly=False)
def open_candidate(research_id:JobId,row_id:Annotated[int,Field(ge=1)])->dict[str,Any]:
    """Start a detailed replay of this explicit evaluated candidate on its training period, preserving original data hash. Returns a simulation job ID."""
    return client.call('/api/research/open',{'id':research_id,'row':row_id})


@tool('spotgrid_get_trades')
def get_trades(research_id:JobId,offset:Annotated[int,Field(ge=0)]=0,limit:Annotated[int,Field(ge=1,le=200)]=100)->dict[str,Any]:
    """Read a bounded page of genuine model executions from one saved detailed simulation; OHLC times denote bar start and phase, not precise tick times."""
    return client.call('/api/research/trades',query=dict(id=research_id,offset=offset,limit=limit))


@tool('spotgrid_create_report',readonly=False)
def create_report(source_id:JobId,row_id:Annotated[int,Field(ge=1)]|None=None,title:Annotated[str,Field(max_length=160)]='Отчёт по выбранной спотовой сетке',interval:Interval='15m')->dict[str,Any]:
    """Create a frozen local HTML report for a saved simulation, zone chain, or explicit optimization row. Zone reports compare both handoff policies; optimization row omission uses the launch winner. Returns report job ID."""
    return client.call('/api/reports/create',dict(source_id=source_id,row_id=row_id,title=title,interval=interval))


@tool('spotgrid_list_reports')
def list_reports(limit:Annotated[int,Field(ge=1,le=100)]=20)->dict[str,Any]:
    """List saved local report URLs with selected row, backtest dates and metrics. Pages are local and never published externally."""
    rows=client.call('/api/reports')
    result=[]
    for report in rows[:limit]:
        item=dict(report)
        for key in ('report_url','json_url','csv_url','statement_url','summary_url'):
            if item.get(key):item[key]=client.base+item[key]
        result.append(item)
    return dict(rows=result,total=len(rows))


@server.resource('spotgrid://guide',mime_type='text/markdown')
def guide()->str:
    return (ROOT/'skills'/'spotgrid-research'/'references'/'workflow.md').read_text(encoding='utf-8')


@server.resource('spotgrid://skills/research',mime_type='text/markdown')
def research_skill()->str:
    return (ROOT/'skills'/'spotgrid-research'/'SKILL.md').read_text(encoding='utf-8')


@server.resource('spotgrid://skills/report',mime_type='text/markdown')
def report_skill()->str:
    return (ROOT/'skills'/'spotgrid-report'/'SKILL.md').read_text(encoding='utf-8')


@server.prompt(name='spotgrid_research_plan')
def research_prompt(venue:str,symbol:str,start:str,end:str)->str:
    return (f'Research {venue} {symbol} over UTC [{start}, {end}). Read spotgrid://guide. Check local coverage, obtain missing public history only as authorized, '
            'declare capital/fees/path and budgets, run a bounded search, poll its job, inspect neighboring results, preserve holdout, '
            'then create a report for the explicitly selected candidate. Report search coverage, assumptions, and the local HTML URL. Do not claim a global optimum or a forecast.')


if __name__=='__main__':server.run(transport='stdio')
