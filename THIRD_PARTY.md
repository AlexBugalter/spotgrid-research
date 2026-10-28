# Third-party components

## Plotly.js 3.1.0

Vendored file: `app/static/vendor/plotly-3.1.0.min.js`.

Downloaded from the official distribution: https://cdn.plot.ly/plotly-3.1.0.min.js

SHA-256: `122e3be346d66616944d0b83eaaf7242581508c3c1cfa0995a17af0d83eff770`.

Copyright 2012–2025 Plotly, Inc. All rights reserved. MIT licensed. The original license header and bundled dependency notices are retained in the distributed file. Upstream license: https://github.com/plotly/plotly.js/blob/v3.1.0/LICENSE

The Python UI/research application uses the Python standard library. Optional IANA time-zone data on Windows is provided by the environment's `tzdata` package. Reports copy the Plotly distribution and its upstream MIT license from `app/static/vendor/LICENSE-Plotly.txt`.

## Optional MCP adapter

The separately installed `.venv-mcp` uses the official MIT-licensed Model Context Protocol Python SDK 2.3.0: https://github.com/modelcontextprotocol/python-sdk. See `requirements-mcp.txt`; dependency distributions retain their license metadata in the environment. PyYAML 6.0.3 is used only for skill-development validation, not by the trading engine or MCP tools.

TradingView Lightweight Charts 5.1.0 powers the price chart. Copyright (c) TradingView, Inc. Apache License 2.0; local license: app/static/vendor/LICENSE-Lightweight-Charts.txt and attribution notice: app/static/vendor/NOTICE-Lightweight-Charts.txt. The application's footer links to https://www.tradingview.com/. Source: https://github.com/tradingview/lightweight-charts.
