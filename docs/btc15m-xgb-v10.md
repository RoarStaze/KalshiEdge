# BTC15M V10 official-target distributional learning

V9 selected a Binance proxy because the first fitting window contained 79.81% verified Kalshi expiration values, below the 95% threshold. Its proxy agreed with official binary directions on only 82.12% of the 31,157 cases. V10 tests whether the official target improves results without dropping binary supervision.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v9.py tests/test_btc15m_xgb_v10.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v10 --threads 4
```

Optional --root and --rounds (120 quantile iterations by default). Four fitting stages (three chronological folds and final historical refit); five official quantile regressors and two XGBoost classifiers per stage. No downloads.

## Design

* Official-only target loader reuses V9 provenance, timing, strike and binary outcome verification. No Binance proxy and no missing-value imputation. Only reads the 480-second feature rows in already-consumed market groups. Valid expiration values are used for continuous supervision; all binary labels remain usable. Require at least 70% and 100 verified continuous values per fitting partition. This threshold is a research default, not a statistical guarantee.
* Same V9 volatility normalization and five quantile models (5%, 25%, 50%, 75%, 95%); compare quantile interpolation, Gaussian and Student-t probabilities with conditional dispersion. This isolates the official-target change relative to V9; missing-target selection may still bias the distribution.
* Fixed binary XGBoost baseline, unchanged.
* Joint monotone conditional survival model: one actual strike/outcome example for every fit market, plus nine synthetic standardized-threshold comparisons for markets with a verified continuous target. Actual binary example weight 1; all nine auxiliary examples together weight 0.5 per observed target. Never expose realized price or missingness as an inference feature. XGBoost constrains the extra threshold column to be monotonically decreasing in the ABOVE probability, holding the actual checkpoint features fixed. These auxiliary comparisons are correlated within a market; folds and evaluation are always at the original market level.
* Fixed 50/50 joint/binary probability blend, independently sigmoid-calibrated. Use identity calibration if a fitted slope is negative, preserving monotonicity of the joint model. No joint hyperparameter sweep or validation selection.
* Use chronological fit, separate calibration and earlier confidence-gate selection as in V9. Report fit counts, continuous diagnostics on observed targets only, and raw joint CDF monotonicity checks, plus accuracy, Brier, ECE, log loss, matched coverage and paired block-bootstrap intervals. Compare to V5 and the actual incumbent on identical reserved historical cases and saved live binary outcomes.

The joint survival model is an auxiliary-task classifier, not a guarantee of a calibrated full continuous distribution. Monotonicity is conditional on holding the actual market's other features fixed, not across different markets. The 70% floor, auxiliary weight, threshold grid and fixed blend are predeclared design choices. Previously inspected historical cohorts are not a fresh promotion holdout. No trading, production pointer changes or automatic promotion.

The V9 entry point preserves its original default target fallback and evaluation behavior; only V10 requests official-only loading.
