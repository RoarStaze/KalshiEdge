# V5 immediate historical incumbent comparison

No need to wait for new markets to obtain a comparative historical result. Run against the existing frozen V5 artifact and the actual hash-verified promoted bundle:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v5_historical.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v5_historical
```

Optional --root and --max-markets 1000 (latest N reserved historical rows only). Default evaluates all available eligible reserved rows. Structural inference uses the existing evaluator's worker/GPU selection and may take longer than the XGBoost score.

Two independent report sections:

1. **Reserved history:** verify the identical frozen dataset digest, feature order and dataset timestamp upper bound. Reconstruct the original V5 development prefix length from the exact frozen split counts and omit it entirely, including calibration/gate cases. Only previously consumed whole market groups are eligible; no new protected lockbox labels. Compare the actual promoted bundle's historical base candidate against the frozen tree on exact same 480s rows. Report incumbent training/calibration and lockbox exposure separately. Historical base replay does not reconstruct live BRTI adjustments, fused predictions or coinflip vetoes.
2. **Saved live history:** use existing immutable feature snapshots and official settlements recorded after the frozen dataset's conservative timestamp upper bound and before the actual freeze. Compare to actual saved incumbent decisions matching the current promoted bundle hash; report fusion identities and missing evidence. V5 probabilities are retrospective replay, not genuine prospective records.

Compare probability metrics, common 69% probability gate, frozen V5 gate and equal-confidence retrospective ranking at 25/40/60% coverage. Approximate block-bootstrap intervals are descriptive. Saved-live quote proxy is hypothetical and excludes fees, fills, slippage and depth.

The report is read-only and never modifies the default model, protected evaluation reports, shadow records, or autotrading. A changed dataset hash blocks reserved-prefix replay, but saved live history can still be examined. If no matching data exists, report unavailability rather than reusing fitted cases. Historical model selection does not establish independent superiority. Existing untouched historical lockbox data can provide an independent evaluation without waiting for new markets, via a separate predeclared candidate evaluation that preserves the project's promotion safeguards. This command does not implement automatic promotion.
