# KalshiEdge Brain M3: historical forecast failure audit

## Goal and design

Use verified immutable forecasts and separately persisted official settlement records to identify historical development cohorts with elevated forecast errors. No model fitting, live execution, network requests, model pointer changes, or automatic chatbot ingestion. The M2 chatbot is not required for this deterministic diagnostic. Treat correlations as hypotheses, never explanations of causality.

The frozen confidence harness artifact pins the predictor/fusion identities and exclusive first validation checkpoint. The audit requires at least one valid protected holdout manifest, uses the harness's existing policy eligibility checks, independently excludes every protected window and any market whose checkpoint or close is at/after the cutoff before reading its settlement, and requires a verified receipt strictly between market close and cutoff. Missing/invalid/late results are counted and excluded. Recheck the protected manifests before returning. The eligible-finals count already excludes reserved or policy-ineligible records, so subsequent exclusion counters describe only that cohort, not the entire history archive. Existing holdout and prospective validation data must not be provided to a chatbot or used for selection.

Aggregate accuracy (ties at 50% excluded from directional accuracy), Brier score, issued-call accuracy and coverage are reported for the full eligible cohort and fixed confidence, direction, strike-risk z, quote agreement and issued-call slices. Cohorts are descriptive, overlapping across axes, and may be sparse. Missing quotes/risk are explicit. The quote scenario assumes a single contract purchased at the recorded side ask and held to settlement, only for issued directions with estimated positive margin after the existing fee reserve. It is not an execution backtest; quote age, size and fill feasibility are unverified. No inference about actual profit follows.

## Run

After updating main, from the Windows production checkout, using the existing frozen confidence artifact:

```powershell
cd "$HOME\Desktop\KalshiEdge"
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.brain_failure_audit --root "$HOME\Desktop\KalshiEdge\data\bootstrap" --artifact "$HOME\Desktop\KalshiEdge-research\btc480-confidence-v1.json"
```

If the required artifact or protected manifests are missing, stop rather than substituting a holdout or manufacturing a cutoff. Report is JSON on stdout; optionally redirect to a new file outside production data. No local data is uploaded.

## Verification

Synthetic tests check exclusion before settlement reads, manifest requirement, ties, aggregate error and quote cost arithmetic, and deterministic ordering. Real local history and actual Qwen analysis remain untested until the user runs the tool. The next milestone can use this development-only evidence to propose and evaluate numerical meta-models with chronological, receipt-purged splits, preserving protected windows. Do not promote models on these descriptive results.
