# BTC15M V17: market probability dynamics

V16 did not establish a reliable improvement from uncertainty reranking. V17 tests explicitly engineered price-discovery features rather than a generic sequence neural network.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v17.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v17 --device cuda --threads 4
```

Optional --root, --rounds (160), --threads (4), --device cpu/cuda. CUDA XGBoost is verified using each trained booster configuration; CPU inference is used after training. Logistic training and feature extraction are on CPU. No downloads or new dependencies.

## Information boundary

Reuse V11's verified complete seven-checkpoint loader (840 through 480 seconds remaining) and V5's existing consumed-history development/reserved boundary. Each market's trajectory stops at the 480s checkpoint. Quote/candle-derived midpoint when flagged available, otherwise valid last trade, otherwise missing (neutral placeholder with availability flags). The available quote flag is inherited from the source feature builder and may represent a candle close, not a contemporaneous executable quote. No interpolation across missing observations. Retain explicit adjacent-return and endpoint coverage.

Path features include net and observed-span change, efficiency, total variation, range, realized repricing volatility, last velocity and acceleration, reversal and threshold crossings, directional persistence, logit change, BTC movement and correlation with Kalshi changes, divergence from a standard-normal normalized-distance proxy, 1/2/3/6-minute repricing and availability, and spread path when available. The standard-normal proxy is not a calibrated settlement model.

Preceding context uses exact timestamp lags of 1, 2, 4 and 8 fifteen-minute markets, never substitutes a more distant observation. Include earlier checkpoint probability, repricing, normalized source availability and BTC distance. A previous outcome may enter only after its explicit settlement timestamp, verified against original raw file SHA256, ticker, label, strike and close identity, plus a conservative 60-second release margin. No inferred or imputed settlement time. Timestamp metadata does not prove actual network receipt; these outcomes remain a historical publication-time proxy. Missing timestamps/results are masked, not treated as BELOW. Previous outcomes in a validation block are only used when already released under the same rule, reflecting sequential historical inference, not retrospective refitting.

## Benchmark

Compare fixed V5-style snapshot XGBoost, snapshot plus path XGBoost, snapshot plus preceding-context XGBoost, full path/context XGBoost, and snapshot-plus-path L2 logistic (C=.1). Select candidate by earlier tuning Brier, fit independent sigmoid calibration and confidence gate on disjoint chronological partitions. Three expanding folds and final refit. Compare reserved history against frozen V5 and unchanged promoted incumbent base bundle and the after-incumbent-calibration subset. Report paired Brier gains, accuracy, log loss, calibration, matched coverage, common and frozen gates, and prior outcome availability counts. All variants share the same markets. Path-only augmentation provides the result-free ablation; the context ablation combines previous market inputs and available outcomes. No full live replay, since existing saved live evidence cannot verify the seven-point path or prior-market receipt times. Prior cohorts have been repeatedly inspected, not independent promotion evidence. No production changes or protected lockbox use.
