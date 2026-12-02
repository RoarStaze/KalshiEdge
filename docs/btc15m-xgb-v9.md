# BTC15M V9 distributional forecast

V8 engineered-feature expansion did not reliably beat the incumbent. V9 tests conditional future-price distributions instead of only binary classification.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v9.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v9 --threads 4
```

Optional --root, --rounds (default 120 quantile iterations). The binary XGBoost control remains fixed at 160 trees with the known V5 deep-regularized configuration. Four sets of five quantile regressors and four binary controls are fitted. No new downloads. Local disk reads and incumbent structural replay may dominate runtime.

## Continuous target audit

Kalshi's API market object contains expiration_value separately from settlement_value_dollars (contract payout). The archive's actual expiration-value availability must be measured, not assumed. Read only already-consumed historical groups from the exact V5 dataset and match raw archived market JSON bytes against the original dataset provenance SHA. Verify ticker, strike, official binary result, exact close/checkpoint relationship, scale and strict/inclusive strike semantics. A binary contract payout is never interpreted as a BTC price.

If at least 95% of the first fitting window has valid expiration values, use those values as continuous targets, never fill missing official targets with a proxy. Otherwise use the same market's 10-second-remaining Binance close from the verified feature parquet as a uniformly defined proxy. The proxy precedes close by ten seconds, is not the BRTI settlement, and may disagree with the official outcome. Do not remove proxy cases based on outcome agreement. Report source, availability and sign agreement. Fail if continuous targets cover fewer than 80% of any fitting window or there are fewer than 100. No protected group labels are loaded. The 10-second row is a training target only and never enters the 480-second feature vector.

## Models

Predict five conditional quantiles (5%, 25%, 50%, 75%, 95%) of future log return divided by checkpoint-known realized volatility times sqrt(480), floored at one basis point. Fit regularized histogram gradient boosting quantile regressors on earlier historical cases only. Quantile crossing is handled by monotonic rearrangement. Use:

* Piecewise conditional quantile CDF with exponential tail extrapolation.
* Gaussian approximation using median and interquartile range.
* Student-t approximation (fixed five degrees of freedom), median and interquartile range.

Each probability is derived from the causal strike coordinate, then calibrated against the actual official binary outcome using a later disjoint chronological calibration segment. Report original continuous quantile diagnostics (pinball loss, 50% and 90% interval coverage, crossing rate, median absolute price-return error in bps); binary metrics use calibrated probabilities. The distributions are statistical approximations; calibrated binary probabilities are not themselves a calibrated full CDF.

## Validation

Same development prefix, three expanding folds, four-market embargoes and separate gate windows as V8. The existing tuning window is preserved but not used for adaptive model selection. Final refit uses the exact V5 split. Score the reserved historical tail and after-incumbent-calibration subset, comparing actual incumbent base bundle and frozen V5 on identical rows. Score previously saved live 480-second snapshots after the historical dataset cutoff using official binary outcomes and actual saved incumbent probabilities. Saved live replay has no verified continuous target and therefore no continuous-price accuracy claim.

All metrics include Brier, log loss, calibration, common confidence gates, matched coverage and paired Brier block-bootstrap intervals; frozen gates are selected on earlier data. Prior research reuse limits independent inference. No automatic promotion, live model changes, order placement or executable return claims.
