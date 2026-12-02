# BTC15M V8 causal feature research

V7 residuals did not reliably improve the incumbent. V8 tests explicit nonlinear transforms of the existing point-in-time historical features, using the full verified development prefix rather than fitting another correction to the small live-history sample.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v8.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v8 --threads 4
```

Optional --root. No new downloads. Four-thread CPU XGBoost hist fits by default. The existing structural incumbent evaluator may select its verified GPU backend. This research command fits 20 XGBoost models (five per chronological fold and five final refits); actual runtime depends on local hardware and incumbent structural evaluation.

## Features and controls

28 additional row-local transforms in three groups:

* Momentum: multi-horizon volatility-normalized log returns, short/long drift differences, relative realized volatility and sign consistency.
* Strike: log-distance normalized by remaining-time volatility, normal diffusion endpoint approximations with zero or recent estimated drift, market excursion position, and market-midpoint discrepancy. These are engineered proxies, not exact BRTI settlement or barrier-hitting probabilities. A zero volatility scale explicitly returns a neutral proxy and an availability flag.
* Flow: imbalance acceleration, volume bursts, momentum-flow alignment, near-strike signed flow and cross-venue flow divergence. Zero-volume sources are gated where needed.

All features come from the same checkpoint; no future observations, labels, or cross-market statistics are used in their construction. Some transforms may overlap with existing incumbent interactions; ablation determines incremental usefulness, not novelty. Raw historical features are always preserved in every candidate.

Five fitted variants: raw XGBoost control, all engineered features, remove momentum transforms, remove strike transforms, remove flow transforms. The sixth reported prediction is the variant chosen on the earlier tuning window by raw Brier loss. All variants use the same frozen V5 architecture and seed; its architecture was selected in prior research and is not an independently tuned walk-forward configuration. Fit, tuning, calibration, gate selection and validation are separate chronological windows with embargoes. Calibration is separate Platt scaling, and confidence gates are selected only on the earlier gate window.

## Evaluation

1. Three chronological development folds (same historical cohort as V4): compare the engineered feature candidates to the raw-feature control.
2. Refit the five variants using the exact original V5 development prefix and split. Select features on tuning only. Score the reserved historical tail excluded from V5/V8 development and compare with the verified current incumbent base bundle and frozen V5. Also report the post-incumbent-calibration subset. The previously consumed historical tail is not an untouched promotion lockbox.
3. Replay the final fitted models on immutable saved live checkpoint features from after the historical dataset cutoff, using V6's existing verified paired-history loader. Compare to actual saved incumbent probabilities and V5 replay. No retrospective score is represented as an original live forecast.

Reports include accuracy, Brier, log loss, ECE, fixed 69%/90% probability gates, earlier-selected candidate gates, exact retrospective matched coverage at 25/40/60%, and descriptive paired Brier block-bootstrap intervals. Development refits do not compare to the incumbent; the reserved and saved-live sections do.

No trading, automatic promotion, or edits to the promoted model pointer. No fresh protected lockbox labels are consumed. Historical data and saved live cohort have informed earlier research, so selection bias remains. Historical base-bundle replay does not reconstruct live fusion/BRTI/coinflip vetoes. Saved-live comparison is probability-level only, not executed returns. The exact frozen dataset hash and prefix count must still match; otherwise fail closed.
