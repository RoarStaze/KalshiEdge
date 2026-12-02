# BTC15M V18: external market intelligence

V17's probability trajectories and preceding-market context did not reliably outperform the incumbent. V18 measures incremental information from BTCUSDT USD-M perpetual-futures prices and trading flow, with independently downloaded, time-aligned Binance spot one-minute candles as a control.

## Source and scope

Official Binance public data documentation: https://github.com/binance/binance-public-data/blob/master/README.md . Archives are served from https://data.binance.vision/data/spot/ and https://data.binance.vision/data/futures/um/ . USD-M futures klines include OHLC, volume, trade counts and taker-buy base volume. Spot data timestamps from January 2025 onward use microseconds; the parser accepts valid millisecond or microsecond timestamp grids, normalizes to nanosecond candle completion, and rejects mixed units, invalid OHLC/flow, misdated or overlapping archives. Check each ZIP against its official matching SHA256 checksum, including cached files.

Monthly archives are preferred; missing monthly files (HTTP 404) fall back to required daily files. Network/permission/checksum failures are not bypassed. Downloads are bounded to 240 requests and 256 MiB per invocation, with 0.5 second spacing and 20-second connection/read timeout. Individual archives are capped at 16 MiB compressed and 32 MiB uncompressed. No archive extraction to filesystem; exact member identity checked. Store only verified raw data and checksum under research/480_xgb_v18/archives. --offline uses verified cached archives. Actual historical archive availability and runtime must be measured locally.

Only completed candles at least one second before each 480-second forecast are used. Match exact completed minute grids in each venue; no interpolation or future fill. Use 1,3,5,15,30,60-minute windows. Each source has 54 features (coverage, last availability, open-to-close window return, range, intrabar volatility proxy, volume, trade count, taker imbalance, last imbalance); aligned pair has 54 features (coverage, last availability, basis level/mean/std/change, return divergence, flow divergence, volume ratio). Incomplete windows cannot yield complete-window returns/basis changes. Basis is traded perpetual minus traded spot in log bps, not funding rate or mark-price premium. The separate spot control helps distinguish additional time aggregation from derivative information. No cross-exchange, open-interest, funding, liquidation or order-book data is implemented in V18. Those are separate future source candidates. No actual network receipt time is verified, and one-second margin is a conservative modeling assumption, not proof of receipt.

## Evaluation

Read exact existing consumed V5 historical cohort via V12 load_rows, with identical chronological markets and final 480-second checkpoint. Preserve all original markets. Require at least 95% complete paired 15-minute windows in both development and reserved cohorts; fail closed otherwise and report audit. Features with missing observations retain explicit availability flags. Compare snapshot XGB, spot-enhanced XGB, futures-enhanced XGB, full spot/futures/pair XGB, full regularized logistic, and earlier-tuning-selected candidate. The full-vs-spot comparison measures combined incremental futures and aligned-pair features, not an isolated causal effect. Four CUDA tree fits per stage; stable CPU inference, independent sigmoid calibration and confidence gates. Three expanding folds and final refit with identical splits, actual deployed base model and frozen V5 replay, after-incumbent-calibration subset, 69/90 gates, matched coverage and paired Brier intervals. Report archive digests and coverage. No saved live futures receipts, no promotion, no production changes, no new protected lockbox.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v18.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v18 --device cuda --threads 4
```

Use --root if running from a research worktree; --offline to repeat against cached data. No new Python dependencies. Historical results do not establish independent superiority or trading profitability.
