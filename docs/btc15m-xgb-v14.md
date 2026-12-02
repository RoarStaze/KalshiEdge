# BTC15M V14: incumbent architecture optimization

V13 demonstrated a large reduction in continuous price-gap estimation error, but did not beat the incumbent binary predictor. Its component attribution motivates testing logistic regression and calibrated convex ensembles directly. This is research only.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v14.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v14 --device cuda --threads 4
```

Optional --root, --rounds (160), --threads (4), --device cpu/cuda. Only the XGBoost control uses CUDA; logistic/spline and convex optimization are CPU operations. The actual tree device is checked; no silent GPU fallback. No new downloads, no PyTorch dependency.

## Historical data

Reuse V11's hash-verified complete seven-checkpoint loader (840,780,720,660,600,540,480 seconds remaining), original consumed historical groups and exact V5 split. Restore the original final-checkpoint feature precision. Every market stays in one chronological partition. Train only on earlier markets, never train on any row of a validation market. For multi-checkpoint logistic, each market has total sample weight one (seven rows at 1/7 each). All models infer solely from the final 480s row; no sequence is needed for saved live replay.

## Candidates

* Logistic control: standardized L2 logistic with C=.1, final snapshot only. This is an incumbent-style research control, not an exact refit of the deployed model.
* Tuned logistic: C in .01,.1,1,10 selected on earlier tuning Brier.
* Multi-checkpoint logistic: same selected C, seven market-weighted checkpoint rows; fit scaler with identical weights.
* Additive logistic: original standardized linear inputs plus quadratic spline basis on available predeclared normalized distance, distance bps, realized volatility, 60s return, 60s flow and market midpoint. Fixed standardized knots -2,-1,0,1,2; C in .01,.1,1; select earlier tuning Brier. This is a penalized additive logistic model, not an unrestricted interaction model.
* Binary XGBoost: established V5 architecture, 160 rounds by default.
* Market prior: actual incumbent quote/trade/neutral fallback logic, independently calibrated.
* Global blend: nonnegative weights summing to one over the tuned, multi-checkpoint, additive, tree and market-prior components, minimizing earlier-window Brier.
* Regime blend: fit separate convex weights near the strike (absolute normalized distance <=.5) and elsewhere; shrink local weights halfway toward global. Use global weights if fewer than 150 observations or one outcome class. No retraining on validation labels.

## Partitioning and evaluation

Three expanding development folds, plus final refit. Fit base models on earliest fit markets; split the original tuning window into earlier hyperparameter-selection and later component-calibration partitions separated by four markets. Independently fit each component's sigmoid map on the latter. Use the original calibration window's first half for blend weights, then a separate gate window for confidence thresholds. No additional recalibration of the final convex mixtures; their calibration is measured, not assumed. Compare all candidates on identical validation rows at 480s. Report individual regularization scores, per-market weights, calibrated component results, global/local weights, actual device, common 69/90 gates, frozen earlier gates, matched coverage, and block-bootstrap Brier differences.

Final fit compares the same 6,230 expected reserved historical rows to the actual promoted base model and frozen V5, plus after-incumbent-calibration subset. Read saved live outcomes and immutable features using V6/V8 evidence checks; compare actual recorded incumbent probabilities on that cohort. Report near-strike and outside-near-strike metrics separately. Also record actual incumbent outcome model name and component weights, rather than infer its identity from similar scores.

These historical cohorts have been inspected repeatedly. Inference-time blend improvements on them do not prove independent superiority or profitability. This milestone does not retrain the exact incumbent structural model, compare full live sequence predictions, or change production pointers. No trading, fresh lockbox consumption or automatic promotion.
