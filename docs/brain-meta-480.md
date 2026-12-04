# KalshiEdge Brain M4 — incumbent-anchored residual meta-predictor

## Research question

Can a small, regularized numerical model improve issued eight-minute BTC settlement probabilities using the broad M3 historical cohort, without requiring additional structural shadow artifacts? Unlike the parallel regime-reliability experiment (#410), this estimates P(YES) directly, not directional correctness. A side change is possible in the benchmark only; nothing is connected to live inference or execution.

## Fixed experiment

Use the frozen M3 confidence artifact to identify the exact predictor and fusion hashes and the exclusive development cutoff. Require a valid protected holdout manifest and exclude all reserved markets before settlement reads. Require valid saved checkpoint bid/ask, probability and finite nonnegative risk (missing risk is represented explicitly); verify receipt after close but before cutoff. Recheck manifests before evaluating. One observation per market/checkpoint. The observed M3 count of 811 is not guaranteed to survive eligibility checks.

Compare five methods on exactly the same disjoint outer test blocks:

- Issued incumbent probability.
- Quoted YES midpoint (benchmark, not executable price).
- Incumbent logit with a calibration-only intercept.
- Ridge logistic residual with incumbent logit offset; features are incumbent logit, midpoint-minus-incumbent logit, spread, direction, clipped strike risk, risk/logit interaction and missing-risk indicator, plus intercept.
- Shallow XGBoost residual (40 trees, depth 2, fixed seed, one CPU thread), using the same nonconstant features and incumbent logit as base margin.

Fit and calibrate on earlier observations only. End-align complete 100-market test blocks after at least 300 chronological observations; require at least 200 fit and 60 calibration markets, both classes in each, with a 30-minute receipt embargo before calibration and test. Fit penalties and tree hyperparameters are fixed. The calibration intercept is fit on the 60-market calibration subset. No test outcomes influence prediction. Report the incumbent and challenger Brier, log loss, direction accuracy, existing decision-gate coverage/accuracy, and hypothetical after-fee quote scenarios using shared market_residual_480 metrics, plus paired descriptive Brier-reduction intervals. No automatic selection, promotion, persistence, or trade execution.

## Run after verified merge

```powershell
cd "$HOME\Desktop\KalshiEdge"
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.brain_meta_480 --root "$HOME\Desktop\KalshiEdge\data\bootstrap" --artifact "$HOME\Desktop\KalshiEdge-research\btc480-confidence-v1.json"
```

No new dependencies or GPU training required; use the existing research environment. Results go to stdout. If history is insufficient or manifests are missing, stop; do not substitute reserved markets.

## Verification and limitations

Synthetic tests demonstrate chronological receipt purging, nonoverlapping blocks, independence from flipped outer test labels, improvement on a deliberately learnable synthetic regime, and exclusion of reserved markets before settlement reads. Full repository CI is required before merging. No real-data improvement is claimed. The 811-market development cohort was already inspected, so results are exploratory even though each fold is receipt-purged. Quote scenarios assume a single contract at checkpoint ask, existing fee reserve and one cent friction, held to settlement; depth, quote age and fills are unverified. The M3 audit omitted the additional one-cent friction, so compare M4 candidates to its own matched incumbent, not M3's net P&L. A frozen independent forward test is necessary before any promotion. The protected 1,000-market evaluation window is not consumed.
