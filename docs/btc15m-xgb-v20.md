# BTC15M V20: cross-exchange settlement intelligence

## Goal

Test independent USD spot information beyond Binance USDT. Use Coinbase BTC-USD and Bitstamp BTC/USD, both named BRTI constituent exchanges by CF Benchmarks. BRTI aggregates order books, not candles; two exchange trade-price proxies do not reconstruct the official reference. Historical constituent membership and full order-book inputs are not verified. Kraken, other constituents and learned adaptive reference weights are deferred. Kraken's REST OHLC API supplies only recent bars, and its historical bulk archives contain multiple pairs; avoid a large bulk download.

Official references:
- https://www.cfbenchmarks.com/data/indices/BRTI
- https://www.cfbenchmarks.com/blog/who-signs-the-price-the-cme-cf-real-time-indices-through-cfb-oracle
- https://docs.cdp.coinbase.com/api-reference/exchange-api/rest-api/products/get-product-candles
- https://www.bitstamp.net/api/
- https://support.kraken.com/articles/360047124832-downloadable-historical-ohlcvt-open-high-low-close-volume-trades-data

## Acquisition

Fetch historical five-minute OHLCV pages, Coinbase up to 288 requested buckets and Bitstamp up to 960 (plus one extra for end-bound handling). Filter exact half-open requested opening timestamp interval; convert to integer nanosecond candle completion. Validate price bounds, UTC bucket grid, response schema, Bitstamp pair and duplicate consistency. Coinbase endpoint identity comes from request path (response has no symbol). Missing minutes are not filled. Cache raw response JSON, exact URL/range and locally calculated SHA256 atomically under research/480_xgb_v20/pages. These are local integrity checks, not publisher-signed checksums. Revalidate cached pages every run. Four workers, global 0.5-second request-start spacing, at most 600 requests/96 MiB and 256 KiB per response, bounded retries for transient errors (including server Retry-After up to 30 seconds), 20-second network timeout. --offline prohibits downloads. Source availability, historical endpoint behavior and throughput must be verified locally. No API keys. No new dependencies.

## Features

Exact aligned completed five-minute candles, with one-second completion margin. Windows of 5/15/30/60 minutes. For each USD venue: 28 features, including strike distance, asynchronous gap versus the original Binance snapshot, opening candle gap relative to recorded strike, coverage, returns, ranges, intrabar volatility proxy and volume. Paired: 52 features, including cross-exchange basis, dispersion proxy, equal and current-volume-weighted reference price versus strike, correlation, lagged return correlations and volume ratio. The volume weights are contemporaneous heuristics, not learned or official BRTI weights. Lagged correlations are descriptive trailing-window features, not proof of causal leadership. Opening-candle proxy diagnostic compares each venue and equal blend against recorded opening strike; the five-minute candle close is not the official 60-second index average. The gap against Binance mixes USD/USDT and different observation times, so must not be interpreted as a simultaneous arbitrage spread.

## Evaluation

Retain all original consumed-history markets via V12 verified loader; abort if complete paired 15-minute windows cover less than 95% of either development or reserved cohort. Reuse V18 verified archive cache offline; no need to download V19 again. Candidate controls: snapshot XGB, V18 futures XGB, Coinbase-only addition, Bitstamp-only addition, cross-exchange addition, full cross-exchange + futures, full L2 logistic, earlier-tuning-selected candidate. Same chronological partitions, independent sigmoid calibration and gate selection, CUDA tree training, CPU inference. Compare exact reserved markets with actual incumbent base bundle and frozen V5, after-incumbent-calibration subset, matched coverage, common/frozen gates and paired Brier losses. Repeatedly inspected cohorts remain exploratory. No new protected lockbox consumption, promotion, production edits, live trading or verified historical receipt times.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v20.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v20 --device cuda --threads 4
```

Use --root from the research worktree. Add --offline only once both USD feed caches are populated. Six tests cover timestamp normalization, pair identity, page ranges, future invariance, missing intervals, tamper detection and paired walk-forward.
