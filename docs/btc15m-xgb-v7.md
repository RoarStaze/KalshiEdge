# V7 market-relative residual research

V6 simple probability fusion did not improve on the incumbent. V7 instead tests bounded additive log-odds corrections to the incumbent using immutable saved eight-minute checkpoints, paired frozen V5 probabilities and verified official settlement outcomes.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v7.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v7
```

Optional --root. No downloads or full-model retraining. Reuses V6's verified saved history loader; requests three extra causal fields (BTC volatility, strike distance and taker imbalance). Missing required causal fields exclude the row and are counted. Missing or invalid synchronized bid/ask has an explicit unavailable indicator and neutral market-gap/spread inputs.

## Protocol

Same expanding three-fold chronology as V6, separate four-market embargoes, minimum 400 eligible cases. All standardization and residual coefficients fit on earlier fitting cases only. Penalized logistic likelihood with fixed incumbent log-odds offset; correction clipped to +/-0.75 log-odds using the existing V3 implementation. Nonconvergence returns neutral corrections. No weights or thresholds selected on validation.

Five candidates: incumbent, V5, asymmetric calibration residual, market residual (adds V5 and quote-relative logit gaps, spread/availability), market+BTC residual (adds realized volatility, distance, flow, and volatility interactions). Incremental feature sets are predeclared. The market residual does not directly fit realized trading profit. Report Brier, log loss, calibration, matched 25/40/60% coverage, common 69/90% gates, earlier calibration-selected 40% target thresholds, paired descriptive block-bootstrap intervals, and side/volatility subgroup Brier. Volatility tertiles use only the first fit window.

Recorded bid/ask produces hypothetical one-contract hold-to-settlement gross and cost sensitivity (0.5/1/2/3 cents); not verified exchange fees, fills, depth or executable P&L.

## Limits

The 933 saved-live cohort has already informed research decisions; chronological folds limit within-run leakage but are not an independent promotion holdout. No protected lockbox consumption, production predictor changes, or order placement. V5 replay is retrospective. Volatility subgroup comparisons are descriptive, not evidence of separate optimized models. The correction cap and regularization are fixed initial research settings.
