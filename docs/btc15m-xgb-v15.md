# BTC15M V15: compact-feature optimization

V14 suggested that multi-checkpoint logistic training improves on snapshot-only logistic training. V15 tests the exact feature schema of the deployed logistic component, independently selected compact subsets, redundant-feature removal, and historical recency weighting.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v15.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v15 --device cuda --threads 4
```

Optional --root, --rounds (160), --threads (4), --device cpu/cuda. The two XGBoost controls train on CUDA when requested and verify actual training device; CPU inference avoids host/device mismatch. Logistic regression and convex optimization run on CPU. No new data or dependencies.

## Data and selection

Use V11's verified historical seven-checkpoint sequences and V5's fixed chronological development/reserved split. All inference is at 480s; multi-checkpoint training weights sum to one per market before optional recency weighting. Read the deployed logistic feature schema from the verified bundle (expected 18 features), rather than hard-code feature names. This schema was previously selected on historical data, so its use is explicitly retrospective; the fit-only selection control does not use the deployed feature list.

For each fold, rank features by absolute standardized association with the binary target using only fitting markets' 480s rows. Drop constant columns and greedily remove redundant features with absolute correlation >= .98. Try nested subsets of up to 12, 18, and 30 features on the earlier tuning window. This is a simple supervised screening heuristic, not proof of causal relevance; weak marginal but interacting features can be lost.

Compare uniform history and exponential half-lives of 2,880 and 8,640 market indices (nominally 30 and 90 days at uninterrupted 96 markets/day; actual elapsed duration can differ). Normalize market weights to the number of fit markets, split weight equally over seven checkpoints, and report effective sample size. Select half-life and L2 C on the earlier tuning block. A centered two-pass weighted variance replaces V14's StandardScaler for the V15 models; constant fitting columns remain neutral at inference. The V14 implementation itself remains unchanged.

## Candidates

- Full snapshot logistic and full multi-checkpoint logistic.
- Exact incumbent-schema snapshot and multi-checkpoint logistic refits.
- Exact incumbent-schema recency-selected multi-checkpoint logistic.
- Independently selected compact multi-checkpoint logistic.
- Selected-feature and full-feature XGBoost controls.
- Calibrated market prior.
- Global and near-strike convex ensembles.

Each logistic candidate selects C from .01, .1, 1 on earlier tuning Brier. Independent component calibration follows selection; fit convex weights on a later disjoint partition, select confidence thresholds on a separate gate partition, then score untouched validation rows for the fold. Near-strike weights use V14's half-shrinkage and minimum sample requirement. The deployed bundle is replayed unchanged as the actual incumbent control; this is not a full exact replica of its structural and calibration training.

Compare chronological development, reserved historical, after-incumbent-calibration, and immutable saved live feature replay cohorts. Report paired Brier intervals, accuracy, log loss, calibration, matched coverage, 69/90 gates, selected features and effective history weights. Existing cohorts have been repeatedly inspected and are not fresh independent promotion evidence. No live execution, production pointer changes, new downloads, or protected lockbox consumption.
