# Cheap reversal V2

- Scope: offline, read-only benchmark, no shared UI or live trading edits.
- Build causal side-oriented 5/15/30/60s quote, Standard probability and BRTI recovery features; missingness is explicit. Never bridge market, model or recorded stream epoch changes.
- Train V1-style stable logistic baseline and fixed XGBoost candidate on matched 15-second sampled cheap-side records. Chronological market groups 60/20/20; market-weighted fit and calibration. Exclude all protected markets before loading labels or features.
- Compare Standard, refit V1 and V2 on exactly the same development test rows. Report Brier, log loss, price bands, coverage, first hypothetical entry per market under fixed positive-EV hurdle and assumed fees; no fill claim. No deployment or protected evaluation.
- Write separate JSON report in research/cheap_reversal_v2. Verify causal history, side orientation, settlement labeling, holdout, split boundaries and economics using synthetic tests, then full CI. Local historical records are needed to establish results.
