# BTC15M V16: disagreement and uncertainty intelligence

V15 did not consistently beat the deployed model. V16 tests whether we can improve reliability at identical coverage by predicting the correctness of a fixed primary forecast rather than fitting another directional predictor.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v16.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v16 --device cuda --threads 4
```

Optional --root, --rounds (160), --threads (4), --device cpu/cuda. Reuses V15 models and existing dependencies, with CUDA tree training and CPU inference/uncertainty heads.

## Design

Use the exact V5 historical development/reserved split and V11 verified seven-checkpoint loader. The primary is a freshly trained V15-style global blend (not the deployed incumbent or an exact replay of the original V15 final fit). All predictions use only the 480-second snapshot. Train base models on earlier markets, split tuning as in V15, then divide the calibration partition into chronological blend-fit, correctness-fit and gate-fit blocks, with four-market embargoes. The correctness models only see predictions on markets excluded from base-model fitting, component calibration and blend-weight fitting. The V15 gate calculations do not modify its probabilities.

Define correctness as whether the primary direction matches the binary settlement. Train three heads: logistic confidence-only, logistic disagreement/context, and shallow histogram gradient boosting. A single-class fit block uses a Laplace-smoothed constant. The disagreement/context heads use current confidence, fraction of member forecasts opposing the primary, member dispersion and directional agreement, normalized BTC distance to strike, realized volatility, quote/trade availability, and available spread/staleness features. A near-strike flag (absolute normalized BTC distance <= .2) is an exploratory coinflip proxy, not verified BRTI or the deployed coinflip rule. No target or post-checkpoint feature enters inference.

Compare six direction-preserving selectors: raw confidence, confidence less disagreement penalty, confidence less disagreement and near-strike penalties, confidence-only meta head, multivariate meta head, and nonlinear meta head. Penalties are fixed at .20 and .10 before fitting. Meta probabilities are probabilities of correctness, not YES prices or replacement directional probabilities. No selector reverses a direction.

## Evaluation

Compare exact top-k 10%, 25%, 40%, 60% coverage on the same markets, including actual incumbent and frozen V5 on reserved historical and verified saved-live cohorts. Top-k uses the whole evaluation cohort for descriptive ranking, not a deployable gate. Also learn fixed score thresholds from an earlier gate block, requiring a primary directional probability of at least 69%, at least 50 qualified gate observations and a 90% Wilson lower-bound screen. A failed screen means no qualification. Report actual held-out coverage, correctness, accuracy and Wilson interval; the screen is not a guarantee of future accuracy. Paired 96-market block bootstrap accuracy differences hold top-k memberships fixed and are descriptive, not confirmatory confidence intervals. Report correctness-score Brier and log loss separately from directional forecast metrics. Heuristic penalty scores are not calibrated probabilities.

Historical incumbent replay evaluates the unchanged deployed base bundle; saved-live comparison uses actual recorded incumbent probabilities with V6 evidence validation. The V16 selectors cannot directly use or alter that deployed model. Its retrospectively selected feature schema and repeatedly inspected cohorts limit inference. No profit claim, no execution, no production changes, no fresh protected lockbox access or promotion.
