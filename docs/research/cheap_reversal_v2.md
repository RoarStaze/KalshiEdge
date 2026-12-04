# Cheap reversal V2 development benchmark

Run from the merged main checkout with the research environment:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.cheap_reversal_v2 --days 14 --threads 4 --fee 0.01
```

This uses recorded point-in-time live predictions and existing official settlement records. It compares Standard, a matched V1 refit, and a fixed shallow XGBoost candidate on identical chronological market splits, excluding every protected holdout market. Causal side-oriented 5/15/30/60s quote, probability and BRTI movement, observed path variation, and taker flow supplement the original static features. Missing historical snapshots are marked, not invented. The V1 refit uses centered weighted scaling to avoid the near-constant-feature variance warning.

The report is written separately to data/bootstrap/research/cheap_reversal_v2/development_report.json. It reports market-weighted Brier/log loss, observed vs predicted probability by price band, and a fixed 2-cent net-edge hurdle with an explicitly assumed per-contract fee. One hypothetical entry per market, depth >=1, no verified fills. This is a development test, not independent protected-window validation or proof of trading profitability. No production artifacts, dropdowns, routes, order controls, or live predictor behavior are changed. Actual order fees and slippage require separate execution evidence. Liquidation exhaustion, full-depth liquidity absorption, and cross-exchange trade flow are not inferred from missing data; they are future research only.
