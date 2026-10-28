# Spot Grid MCP workflow

The MCP adapter speaks stdio and calls the one independent local HTTP service at `127.0.0.1:8766`. Call `spotgrid_ensure_service` first: its response/error identifies the actual application workspace and absolute launchers. For an unavailable/old MCP adapter read [local-service.json](local-service.json), written during skill installation. The chat directory may be an empty pre-move folder; do not use it to locate the app or infer missing data. An agent with authorized host terminal access may launch the absolute `Start-SpotGrid.ps1` path with `-Port <port> -NoBrowser` in a separate host process and poll health. If execution is blocked, return the absolute launcher and actual blocking reason. MCP preflight never spawns it: Windows clients terminate their own process tree on disconnect. Other ports use the `SPOTGRID_PORT` environment variable. A project-wide file lock rejects a second owner even on another port. The service must belong to this project. No exchange API keys, wallet access, order-placement tools, shell-execution tools or external publishing tools are exposed.

`spotgrid_status` returns configured pairs and local quote coverage. `spotgrid_search_pairs(venue, query, quote, offset, limit, refresh)` searches a public active spot catalog; this does not prove eligibility for the exchange's native grid product. Tick/step/min-notional snapshots are current/local, not historical guarantees.

For missing history, `spotgrid_download_history(venue,symbol,start,end)` returns a download job ID. Poll `spotgrid_get_job(job_id,kind="download")`. Research jobs use kind="research". Downloads may finish partial: inspect warnings and coverage. Import `spotgrid_import_csv` accepts existing .csv or .zip paths inside the project (ZIP must contain one CSV), up to 60 MB, with seconds=1 or 60. Copy user-specified files into data/imports first, using authorized file access.

`spotgrid_run_backtest` and `spotgrid_optimize` take a nested `request` object. Example backtest:

```json
{"request":{"settings":{"venue":"binance","symbol":"SOLUSDT","lower":90,"upper":120,"intervals":20,"investment":300,"mode":"arithmetic","fee_pct":0.1,"taker_fee_pct":0.1,"path":"olhc","end_mode":"mark"},"start":"2026-10-14","end":"2026-10-19"}}
```

`spotgrid_run_zones` takes the same `settings` and a list of 1–24 nonoverlapping UTC zones. Each zone has `start` (inclusive), `end` (exclusive), `lower`, `upper`, and `intervals`. The service requires full minute/second coverage from the first start through the last end, including gaps between zones. One job always calculates both `liquidate` and `carry` policies; do not resubmit separately for each policy. Use `spotgrid_get_job` to poll and `spotgrid_get_result` for both result summaries, or `spotgrid_create_report(source_id=job_id)` for the combined HTML/CSV/JSON report. Handoff costs include the end sale and next startup buy in `liquidate`, or the needed market rebalance in `carry`; these costs are already included in PnL and total fees.

```json
{"request":{"settings":{"venue":"binance","symbol":"BTCUSDT","lower":78000.0,"upper":88000.0,"intervals":10,"investment":300.0,"mode":"arithmetic","fee_pct":0.1,"taker_fee_pct":0.1},"zones":[{"start":"2026-10-18","end":"2026-10-19","lower":78000.0,"upper":88000.0,"intervals":10},{"start":"2026-10-19","end":"2026-10-20","lower":78000.0,"upper":90000.0,"intervals":10}]}}
```

Optimization adds `ranges`, `rank_by`, `holdout_pct`, `search` inside request:

```json
{"ranges":{"lower":{"min":90,"max":105,"step":0.5},"upper":{"min":112,"max":127,"step":0.5},"intervals":{"min":2,"max":101,"step":1}},"rank_by":"total_pnl","holdout_pct":20,"search":{"method":"genetic","max_trials":1000,"time_limit_seconds":120,"seed":42,"population_size":40,"mutation_rate":0.2}}
```

These example dates require matching downloaded data. Fees are percentages: 0.1 means 0.1%; mutation_rate is a probability: 0.2 means 20%. Capital is quote currency. Asset names and trading filters are resolved by the service, not supplied as invented metadata. Bybit currently supports arithmetic only, max 200 intervals; Binance max 500. Trailing-up is not modeled.

Full search visits candidates in order, within the same budgets. Adaptive uses coarse/random global exploration and multi-scale neighbors. Genetic uses tournament selection, uniform crossover, per-gene mutation, elitism and diversity injection. Both sampled methods may miss narrow maxima. One run permits 1–10,000 new evaluations, 1–1,800 seconds; universe ≤500,000, cumulative stored evaluations ≤100,000. Backtests accept multi-year source history without a fixed candle-count limit; runtime and memory use grow with the selected period. Preparation/saving add time beyond the computational budget.

Use `spotgrid_get_job` (optional wait_seconds ≤10), then `spotgrid_get_result` for compact metrics/settings/provenance. For optimization candidates use `spotgrid_optimization_rows` (25 rows, direction -1 descending/+1 ascending). Minimizing drawdown uses direction +1. `best_id` belongs to the launch criterion, independent of later sorting. `spotgrid_open_candidate` creates a detailed training-only replay. `spotgrid_get_trades` returns ≤200 rows per page. `spotgrid_resume_optimization` adds a budget to an unchanged search without recalculating stored candidates. Genetic continuation reforms a population from cached scores and new individuals; it does not restore the exact interrupted RNG state.

Maker buys charge base; sells charge quote. Binance gross sell quantity/base reserve and Bybit net sell quantity differ. Market startup, taker/slippage, reserves, rounding and balance checks are part of the model. Queue position, partial fills, BNB and exact intrabar timestamps are not known. OHLC path is an assumption, not a guaranteed bound. Equity on charts is sampled at closes; max drawdown also tracks the modeled intrabar path.

`spotgrid_volatility` reports descriptive return variance and calendar groups. Incomplete days and gaps are flagged. Available short history does not establish a persistent annual/seasonal relation. Never turn it into a claimed forecast without an independent predictive test.

Reports: `spotgrid_create_report(source_id,row_id,title,interval)` returns a research/report job ID. Omit row_id only when the original launch winner is intended. Poll until done, then return its report_url or find it in `spotgrid_list_reports`. No automatic external publication. The page includes all settings, all computed metrics, price/executions/equity/drawdown, downloadable full trades and JSON, source hashes and selection metadata.
