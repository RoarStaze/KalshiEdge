# XGBoost V5 frozen prospective shadow

V4 showed historical gains but used the same development cohort as earlier experiments. V5 freezes one tuned XGBoost model, never changes models/default.json, and compares genuinely future 480s predictions to the actual immutable incumbent decisions. It has no order-placement interface.

## Startup

Stop the running KalshiEdge launcher cleanly (Ctrl+C), update the code, then use the existing research environment:

```powershell
cd "$HOME\Desktop\KalshiEdge"
git pull --ff-only origin main
$py = "$PWD\.venv\Scripts\python.exe"
& $py -m pytest -q tests/test_btc15m_xgb_v5.py
& $py -m kalshi_edge.bootstrap.xgb_v5 freeze --root "$PWD\data\bootstrap" --threads 4
kalshiedge start
```

The freeze command is idempotent and never replaces an existing artifact. It fits the five V4 configurations on the earlier development segment, selects using a subsequent tuning segment, calibrates on a later segment and freezes the confidence gate on the last segment. This is a new final refit, not the same weights as any of the V4 fold models. An absent qualifying threshold means skip all. Keep the artifact intact for the duration of the study.

Startup logs should show READ-ONLY XGB V5 SHADOW ENABLED. The incumbent forecast and label-free feature snapshot are persisted first; optional V5 capture then runs in a worker thread and never returns a decision to the incumbent. Existing research modules and AutoTrade are unchanged. Only future scheduled checkpoints within the existing two-second lock tolerance are accepted; V5 must finish recording within 15 seconds of the scheduled checkpoint. Missing data, late records, or incompatible features are counted rather than reconstructed. No historical backfill of shadow predictions.

## Review

In a separate PowerShell terminal:

```powershell
cd "$HOME\Desktop\KalshiEdge"
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v5 report --root "$PWD\data\bootstrap"
```

The existing final-history service reconciles public official settlements. The report joins those separately persisted outcomes with hash-verified prospective V5 observations, counts missing/unavailable/pending/invalid cases, compares paired probabilities and actual incumbent ABOVE/BELOW/SKIP decisions, and records incumbent bundle and fusion identities. Results pooled across changing incumbent identities must be treated cautiously. The report never promotes a model and does not constitute a complete evaluation of all markets when evidence is missing.

Quote-based returns are a hypothetical one-contract hold-to-settlement proxy at the checkpoint ask (YES) or 1 minus bid (NO). It excludes missing quotes and does not establish depth, slippage, actual fills, actual fee rules, or executable net returns. Optional --assumed-cost is a hypothetical total cost per contract in dollars, not a verified fee. No live orders are submitted by V5.

Artifact: research/480_xgb_v5/frozen.json (native XGBoost JSON and numeric calibration, SHA-256 sealed, exclusive creation; not an authenticity signature). Records: research/480_xgb_v5/shadow/YYYY-MM-DD/TICKER.json. Local timestamp integrity assumes a trusted machine clock and filesystem. A full dataset checkpoint upper bound plus 900s is recorded as conservative training provenance; no protected holdout labels are accessed. The original development loader is unchanged.

Pre-register a future evaluation horizon and sufficient paired sample before judging success; no repeated peeking-based promotion. Compare prediction and policy metrics, missed-market rate, model identity changes, and executable economics before any independent promotion review.
