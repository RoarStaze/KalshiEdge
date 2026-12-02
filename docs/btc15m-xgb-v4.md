# BTC15M XGBoost Optimization V4

V3's XGBoost candidate outperformed the Platonic controls on reused development data. V4 stops latent-alignment research and tests tree improvements with chronological parameter selection. No live or production state changes.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v4.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v4 --threads 4
```

Existing research dependencies only. CPU default; --root, --threads and --rounds options. Default 160 rounds for the V3 control; slow configuration uses 240. No downloading or saving trained bundles.

## Protocol

- V1 verified historical loader, exact 480 seconds, original three outer folds. Each model is trained only on encoder cases. Five fixed parameter configurations, selected by raw Brier on the separate tuning block, tie-broken by 40%-coverage accuracy and name. Never fit or select parameters on the outer validation block.
- Seven paired candidates: V3 parameter refit, tuned XGBoost, equal three-seed ensemble, volatility-regime blend (75% global, 25% local), and three exclusive feature-group ablations at the selected parameters. Regimes learned from training volatility tertiles; insufficient or single-class regimes use global only. Ablations preserve shared columns, so they test exclusive group contributions, not complete removal of overlapping information. Report exact removed features and gain-based importance (not causal attribution).
- Split the existing calibration block into earlier sigmoid fitting and later gate selection, with four excluded markets. This differs from V3 calibration, so the primary baseline is the paired V3 refit within V4 rather than cross-version comparison.
- At gate selection, choose the largest coverage among thresholds .69 through .95 with at least 50 qualifying cases and a Wilson lower bound >= .90. Otherwise abstain on all. Freeze the selected threshold for validation. The Wilson screen is a heuristic under dependent observations and multiple threshold searches, NOT a guaranteed confidence bound for future accuracy.
- Report fixed .69 accuracy/coverage, frozen gate accuracy/coverage, exact retrospective top 25/40/60% coverage, paired 96-market bootstrap Brier deltas against baseline and tuned. Intervals are descriptive, not adjusted for candidate search.
- No automatic selection based on validation results, trading, promotion, or protected holdout use.

## Incumbent and prospective evaluation

Historical development cohorts have been reused in V1–V4. Neither a successful parameter search nor a high confidence gate proves improvement over the deployed incumbent. A fair direct comparison requires frozen candidate and incumbent artifact identities, training cutoff evidence, exact 480-second market keys, prospectively recorded probabilities before settlement and verified exchange outcomes. This runner does not implement that recording path, and explicitly reports incumbent_compared=false and promotion_allowed=false. The next independent evaluation should freeze one configuration and gate before observing new outcomes, compare on matched markets, audit missing cases, and evaluate costs before any promotion.
