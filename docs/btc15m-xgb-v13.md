# BTC15M V13: settlement-reference research

V12's extra Binance candle features did not reliably beat the incumbent. V13 investigates reference alignment and component attribution without changing production.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v13.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v13 --device cuda --threads 4
```

CPU alternative: --device cpu. CUDA requires the GPU XGBoost build; verify each tree's actual device. The gap regressors and logistic models run on CPU. No new downloads. Four fitting stages, three binary tree models, one logistic reference classifier, and four relatively small gap regressors per stage.

## Data and identifiability

Reuse V9 official-only provenance-verified expiration targets and the exact previously consumed V5 historical cohort. Read 840s and 10s checkpoints only for these same market identities. Verify chronological alignment, label, strike, market date, group identity and source timestamps. The 840s observation is one minute after market open; reconstruct its 60s return anchor as close/(1+return), giving an approximate opening-time Binance price. Its observation may precede the exact opening instant if stale. The log ratio of strike to this anchor is an opening-reference discrepancy, not a measured contemporaneous BRTI basis. An absent anchor is neutral with a separate availability flag.

The verified official expiration vs 10s-remaining Binance close log price gap is a training target only. It combines settlement-reference differences, averaging, and timing effects, and cannot identify true synchronized cross-exchange basis. No current-market expiration or post-480s information enters its predictor. Missing continuous targets remain missing. Do not use the late price as a feature or impute it. A synchronized historical BRTI/cross-exchange feed is not established by this archive; cross-exchange expansion remains unimplemented.

## Models

* Binary XGBoost: original features and established V5 architecture.
* Reference XGBoost: original plus 12 opening-gap, volatility-normalized distance, quote and diffusion-proxy features.
* Reference proxy: standardized logistic classifier on those 12 features only.
* Learned gap XGBoost: median gap regressors fitted on earlier verified pairs (at least 65% and 50 targets; otherwise earlier observed median when at least 50 pairs, or neutral zero prediction when fewer than 50), predict the next chronological block with four-market embargo. First third of the fitting prefix serves as warm-up; downstream tree trains only on later out-of-fold predictions. Final gap regressor is fitted on the entire earlier fitting prefix for inference. This candidate uses a smaller binary training sample, so its comparison cannot isolate gap features from sample size.
* Tuned reference: chosen on earlier tuning Brier. Independent sigmoid calibration and separate earlier gate selection.

Gap predictions are clipped at +/-100 bps, standardized volatility scale floored at one bp. Report median absolute gap, mean absolute error vs zero-gap baseline, p95 absolute gap, and actual fallback mode/pair coverage for every fitting window. Zero is a neutral prediction, never an imputed target. Sparse-window median estimates may be selection-biased. No claim of exact reference replication. Three expanding folds and final historical refit as before.

## Incumbent attribution

Replay the verified actual promoted pipeline on the reserved tail. Report component weights, historical ML, market prior, residual and logistic probabilities, structural probabilities only when structural has positive stacker weight (avoid unused Monte Carlo), full candidate and no-overlay candidate. For each active removable component, renormalize remaining weights and apply original fixed calibration/overlay. These are inference-time sensitivity ablations, not independently retrained models; original calibrator may be suboptimal after removing a component. Verify reconstructed full raw stacker parity. Report fixed near/far-strike, opening-gap, low/high volatility, directional and disagreement regimes, and the after-incumbent-calibration subset. No tuning on these descriptive results.

The original historical cohorts have been inspected repeatedly; no fresh promotion holdout is used. Saved live evidence does not verify the opening anchor, so full reference replay is unavailable. No trading, production changes or automatic promotion.
