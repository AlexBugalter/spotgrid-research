---
name: spotgrid-report
description: Use when generating or verifying a local HTML report for a Spot Grid backtest, chain of chart zones, or evaluated optimization candidate.
---

Use the `spotgrid` MCP tools. This workflow creates a local page and does not publish externally.

Start with `spotgrid_ensure_service`. Its workspace/absolute launchers identify the application independently of the chat directory. When unavailable, read [local-service.json](references/local-service.json) for the installed location. Use the absolute PowerShell launcher with `-Port <port> -NoBrowser` from an authorized host terminal in a separate process, then confirm service health. MCP itself must not own the UI process. If host execution is unavailable, report the exact launcher path and blocker. Do not infer missing studies from a stopped service or an empty old workspace.

Identify the exact source research ID and candidate row. If the user says “best”, read the saved `best_id` and launch criterion with `spotgrid_get_result`. If they selected a table row or another metric, use that explicit row instead; do not silently substitute the launch winner. Read neighboring results when selection itself is requested. An invalid candidate cannot produce a report.

Call `spotgrid_create_report(source_id, row_id, title, interval)`. For an ordinary saved simulation or a completed zone chain, omit row_id. Poll its returned research job ID. Do not treat running/error/cancelled as a finished report. If saved inputs or recomputed metrics differ, report the discrepancy; do not manufacture an equivalent page or relax matching.

The service replays an optimization candidate on the original training dates to obtain its own trades/equity, checks every stored metric, and freezes the page under data/reports. Existing simulation reports use their saved executions. Changed source candles block mixing new prices with old results. Settings, all model metrics, price/trade/equity/drawdown charts, complete CSV/JSON, source hashes and selection coverage are included.

Zone reports compare both handoff policies in one page. Verify each stage's time and price boundaries, number of grids, starting and ending equity, transition fees, base residuals, and combined PnL. The transition-cost subtotal is already included in all fees and PnL. The standalone page includes both equity curves, stage tables and full CSV/JSON execution records; it does not claim live exchange fills.

Verify completion, correct venue/pair, capital/quote asset, dates, selected row and metrics. If opening the page, inspect charts and units. The page trades are paginated; chart markers may aggregate several fills in a display candle. Whole-run CSV remains authoritative. The report's Print/PDF button uses browser printing; do not claim an exported PDF unless one was actually created.

A holdout result is shown only when it belongs to that specific original launch winner. Do not attach the winner's holdout to another selected row. Sampled leaders are not proven global maxima; exchange execution identity remains unverified. Report historical performance as a result of the stated model, not a future-profit forecast.

Return the actual local report URL and selected research/row ID, plus the key PnL/drawdown and any material limitation. `spotgrid_list_reports` can recover prior report links. Keep user strategy data local unless they explicitly request external publication.
