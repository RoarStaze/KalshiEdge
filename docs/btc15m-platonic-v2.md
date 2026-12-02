# BTC15M Platonic Engine V2

V1's historical result was promising for aligned averaging versus raw averaging, but the ordinary probability ensemble had lower Brier and higher coverage. V2 uses the same verified historical cohort and chronological fold generator, not a new independent test.

## Run from main after merge

```powershell
cd "$HOME\Desktop\KalshiEdge"
git pull --ff-only origin main
$py = "$PWD\.venv\Scripts\python.exe"
& $py -m pytest -q tests/test_btc15m_platonic_v2.py
if ($LASTEXITCODE -eq 0) {
    & $py -m kalshi_edge.bootstrap.platonic_v2
}
```

Optional --root selects an existing bootstrap dataset. Default optimizer budget is 300 iterations instead of V1's 120; warnings and iteration counts are reported rather than hidden. CPU-only; no new dependencies or downloads.

## Protocol

- Exact 480-second historical development rows; reuse V1's verified loader and embargoed four-stage chronology. No protected lockbox labels loaded and no bundle writes.
- Independently trained specialist MLPs, shared across all neural controls, fixed 16-dimensional hidden representations.
- Volatility tertile boundaries fitted on fusion-window 60s realized BTC volatility only. Separate scaled orthogonal keys per regime, with global fallback for small/degenerate anchors.
- Adaptive probability head learns per-regime logit weights. Global and regime hybrids also use latent mean and distance-to-mean disagreement. An otherwise identical raw latent control isolates alignment.
- A refitted histogram gradient boosting classifier provides a stronger non-neural control, but is NOT the deployed KalshiEdge model. All controls calibrated on the later calibration window.
- Report accuracy, Brier, log loss, ECE, 69% gate coverage and accuracy; compare descriptive exact top-confidence coverage at 25%, 40%, 60%. Top-k uses validation probabilities but no labels for selection; it is not a live gate.
- Paired Brier gain is reference squared error minus challenger squared error, positive favors challenger. Approximate 95% intervals use 600 resamples of consecutive 96-market blocks (not exact calendar-day clusters). These are descriptive, unadjusted for multiple candidates, and do not establish prospective superiority.
- No automated candidate selection, promotion, trades or executable P&L claims. V2's optimizer and heads differ from V1; rerun comparisons within V2, rather than attributing cross-version improvements solely to alignment.

## Remaining independent milestone

Direct comparison with a frozen deployed incumbent requires evidence of its training cutoff and exact paired out-of-sample market probabilities (including the production gate). Scoring a promoted bundle on development rows it may have trained on is not a fair benchmark. Do not claim incumbent superiority based on the tree proxy. A prospective frozen evaluation and executable costs are prerequisites for any promotion. Disagreement is a research feature, not a validated standalone coinflip detector.
