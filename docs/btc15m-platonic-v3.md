# BTC15M Platonic V3

V2 rejected regime-specific hybrid alignment and found a stronger histogram boosting control. V3 tests whether global alignment offers complementary information to a tree baseline, rather than replacing the tree.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_platonic_v3.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.platonic_v3
```

Existing research environment includes XGBoost, SciPy, scikit-learn and threadpoolctl (a scikit-learn dependency). CPU-only by default, four threads, 300 iterations per MLP; optional --threads, --max-iter and --root. Two fixed seeds. No downloads, orders, promotion or model persistence.

## Protocol

V1 verified historical loader, 480-second checkpoint, three V1/V2 chronological outer folds. Encoders and both trees fit on the earliest block only. Split fusion into earlier alignment anchors and later residual fitting, separated by four excluded markets. Corrections learn on predictions from base models that never trained on those correction cases. Later calibration and validation blocks are unchanged. No cross-fold reuse of trained models.

Candidates: histogram gradient boosting (V2 settings), XGBoost depth 3, equal tree probability blend, and four bounded log-odds corrections to the blend. Correction inputs incrementally add raw historical features and both tree logits, then specialist probability and disagreement features, then raw or aligned latent means and distances to mean. Two independent seed-specific sets of three 16-wide MLPs, each aligned internally to its momentum encoder. The raw and aligned controls have identical dimensionality. Penalized offset logistic loss (L2=0.1), standardized clipped inputs, +/-0.75 maximum pre-calibration log-odds correction; neutral fallback if optimizer fails. All candidates calibrated on the later calibration block with the same procedure.

Risk head predicts incorrect direction of the frozen **uncalibrated** tree blend, separately calibrated on the calibration error labels. Its retrospective ranking is compared to confidence ranking of the same raw tree blend, holding predicted direction fixed. This estimates error risk, not a proven fair-coin market detector.

Report accuracy, Brier, log loss, ECE, 69% gate, fixed 25/40/60% matched retrospective coverage, paired 96-market block-bootstrap Brier gain against blend, raw-vs-aligned ablation, and aligned-vs-probability incremental gain. Warnings and convergence diagnostics are recorded.

## Limits

This is reused development evidence, not independent confirmation. Matched coverage and intervals are descriptive, not deployable gates or multiplicity-adjusted tests. The tree blend is a refitted research proxy, not the promoted incumbent. Direct incumbent comparison requires exact paired, independently verified frozen forecasts and an independently evaluated V3 candidate, which are not available to this historical runner. No production state changes or executable profit estimates. If aligned residual fails both raw and probability controls, stop pursuing alignment in this form. If it wins, require a frozen prospective benchmark against the actual incumbent and costs before promotion.
