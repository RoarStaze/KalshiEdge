# BTC15M V6 complementary ensemble

V5 did not clearly beat the incumbent. Test whether their complementary predictions are more useful together, using existing post-dataset/pre-freeze saved 480s forecasts and verified settlements. No new market collection, training of the frozen V5, or production changes.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v6.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v6
```

Optional --root. Requires at least 400 paired settled markets from the current incumbent bundle and a single fusion identity (if mixed, keep the newest identity and report excluded records). Exact snapshot integrity, feature availability, official settlement identity and timestamps are verified. V5 replay remains retrospective, not prospectively recorded.

## Protocol

Split the last half of cases into three expanding chronological validation windows. Each window has an earlier expanding fitting segment and a separate calibration segment, with four-market embargoes. Fit a convex probability combination using 21 fixed weights from zero to one, minimizing earlier Brier loss. Compare actual saved incumbent probabilities, frozen V5 replay, equal blend, fitted blend, separately reported sigmoid recalibration of the fitted blend, and a policy ablation that abstains on directional disagreement. The latter shares fitted blend probabilities; it is not a distinct probability model.

For each policy select an at-least-69% confidence threshold targeting 40% coverage using only its calibration segment; apply unchanged to the next validation segment. Ties can exceed the target, and agreement filtering can reduce coverage. No validation-driven threshold selection. Report actual realized coverage, common 69% and 90% probability gates, descriptive matched coverage at 25/40/60%, paired block-bootstrap Brier deltas, agreement/disagreement bucket accuracies, and actual incumbent decisions. Gate and matched-coverage probability metrics for the agreement variant are ordinary probability metrics, not its vetoed policy.

Quote proxies compare common 90% gates, actual incumbent policy and each calibration-selected coverage policy at checkpoint bid/ask, assuming one contract held through settlement. Include hypothetical per-contract cost sensitivity of 0.5, 1, 2 and 3 cents. These costs are illustrative, not verified exchange fees. No proof of fills, depth, slippage or executable returns.

## Limitations

The saved-live cohort has already been examined in V5 and is not an untouched promotion holdout; the sequential folds prevent within-run lookahead but not research selection bias. Some folds may assign V5 zero weight. Calibration is an exploratory alternative and may degrade reliability. Block intervals are descriptive and can be unstable with few blocks. No protected lockbox access, order interface, automatic promotion or live changes.
