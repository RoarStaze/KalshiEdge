# BTC15M V12: high-resolution candle microstructure

V11's temporal neural models did not reliably beat the incumbent. V12 tests new information from existing normalized Binance BTCUSDT one-second OHLCV archives instead of another network on the same inputs.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v12.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v12 --device cpu --threads 4
```

Optional --root, --rounds (160), --device cuda (requires CUDA-enabled XGBoost, not PyTorch). The GPU device is checked from every fitted booster's saved configuration; fail if it falls back. CPU remains available. No downloads. Daily files are streamed through a two-day cache, not loaded all at once. Progress every 3,000 markets. Four fitting stages, five XGBoost models each.

## Features

Six causal lookbacks (5, 15, 30, 60, 120 and 300 seconds), 22 features per lookback, 132 total:

* Price (11): realized volatility, absolute and net return, path efficiency, high-low range, maximum squared-return share, upward-return fraction, lag-one autocorrelation, bipower and range-based volatility, reversal frequency.
* Flow (8): signed taker-buy imbalance, log base volume, log trade count, active-second fraction, flow/price alignment, volume concentration, average trade size, first/second-half flow acceleration.
* Quality (3): observed-second coverage, adjacent-return fraction, last candle age.

Returns only use adjacent one-second bars. Net path movement is neutral on discontinuous paths. Missing windows emit neutral values plus explicit coverage indicators. Hash-verify normalized day against the original feature dataset provenance, verify schema, finite values, candle ordering, UTC day identity, and finalization boundary (open timestamp plus one second). Candles completed after the checkpoint never contribute. No inferred tick-level order book, individual trade timing, or verified network receipt; these are candle-derived proxies. Daily provenance verification requires original normalized archive files to remain unchanged.

## Benchmark

Preserve original V5 consumed historical development/reserved split, refuse overlapping protected groups. Identical chronological folds and architecture across the five controls (original snapshot, snapshot + micro-price, snapshot + micro-flow, snapshot + all micro features, micro-only); tuned candidate chosen solely by earlier tuning Brier. All price/flow variants receive data quality features. Independent sigmoid calibration and confidence-gate selection. Compare paired historical Brier, log loss, ECE, accuracy, matched 25/40/60% coverage, gates and block intervals. Final refit compares on the same reserved markets to frozen V5 and actual promoted incumbent base bundle, with post-incumbent-calibration subset.

No full saved-live replay: the existing historical archives do not establish the actual receipt times of one-second candles for the saved live cohort. The historical completion-time assumption is weaker than contemporaneous receipt verification. Existing cohorts have informed earlier research; no independent promotion claim. No neural training in this milestone: isolate additional information with the strongest established tree architecture first. No production changes, trading, downloads or fresh protected lockbox consumption.
