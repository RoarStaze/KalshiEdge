# BTC15M V21: adaptive settlement-reference correction

V20 acquired complete Coinbase and Bitstamp five-minute candle coverage but did not improve reserved Brier loss. V21 tests a compact reference correction instead of adding another large feature matrix.

## Offline inputs and timing

Reuse verified V20 USD page cache and V18 Binance spot minute archives. No network requests. At the exact 480s checkpoint, use the latest completed 5m USD candle with one-second margin. Align Binance spot 1m close to that **same completion timestamp**, not the later snapshot. Calculate log USD/USDT basis in bps for both venues. Transport the lagged basis to the existing causal high-resolution BTCUSDT snapshot. Also use the two USD opening candle closes at the scheduled opening (checkpoint minus 420s), comparing with the known Kalshi strike. Off-grid or missing exact inputs are masked. Require 95% coverage in development and reserved cohorts without dropping markets. The 5m prices are traded closes, not the BRTI order-book index or official 60s settlement average. Basis can change between the synchronized candle and the checkpoint. Historical network receipt is unverified.

## Weight learning and correction

On each earlier encoder fit partition only, fit Coinbase/Bitstamp convex log-price weights on a fixed 0.05 grid. For each weight, subtract the median opening error and minimize mean absolute centered error. Equal-weight is a separately fitted bias control. Also fit low/high volatility regimes using the fit median of the existing volatility-scaled distance denominator. Require 150 anchors per regime, otherwise use global weights; shrink regime-specific weights halfway toward global. Use a 1bp scale floor (realized 60s volatility times sqrt(480), in bps). Compare equal, global, regime and anchored adjustments. The anchored adjustment uses half the global opening bias and half the current market's observed opening error. Clip all adjustments to +/-25bps; neutral when unavailable. This is a historical opening-anchor optimization objective, not a guaranteed expiration-price correction. No realized future price or settlement label enters reference weight fitting.

Train a regularized logistic control (C=.1) on the actual incumbent's retrospective feature schema and a V5-style snapshot XGBoost control on the earlier training partition. The logistic control is **not** the deployed incumbent model or stacker. Fit four bounded log-odds offset models on the first tuning half, using baseline predictions unseen by base-model fitting. Use four compact correction features (basis adjustment, scaled adjustment and two interactions with raw strike distance). OffsetCorrection caps log-odds adjustment at +/-0.75, with neutral fallback on failed optimization. Missing reference rows use the original uncalibrated baseline; separately fitted calibrators may produce different final probabilities. A structural comparator uses normal CDF of regime-corrected volatility-normalized distance, not a calibrated diffusion law. Second tuning half chooses a variant by Brier; calibrate all candidates on a separate partition and learn gates on a later disjoint partition.

## Evaluation and verification

Retain same V12 verified consumed-history cohort, three chronological development folds and final fit. Evaluate incumbent-schema refit, snapshot XGB, four residuals, structural comparator, tuned selection. Compare frozen V5 and actual incumbent base bundle on identical reserved markets, including after-incumbent-calibration subset. Report opening-price diagnostic MAE, learned weights and bias, convergence, matched coverage, paired Brier and frozen confidence gates. Historical cohorts have been repeatedly inspected and the feature schema is retrospective. No saved-live replay or new protected lockbox consumption, no production or execution changes, no promotion. One CUDA tree fit per stage; all other fits CPU. No new dependencies.

Run:
```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v21.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v21 --device cuda --threads 4
```
Use --root from the research worktree. V18 and V20 caches must already exist. Tests cover exact synchronized prices and future invariance, fit-only convex weights, missing and bounded corrections, and chronological paired benchmark.
