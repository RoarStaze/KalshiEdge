# Cheap-side settlement research

The Bitcoin header has Standard and Reversal choices. Standard is unchanged.
Reversal examines both sides of the same live market for quoted asks at or below 20 cents. It shows a quoted gross payout multiple, Standard probability, gross price/probability difference, available depth, and a separate fitted development estimate when one exists. Missing quotes or liquidity never authorize entries. The selector is read-only and does not change existing Standard AutoTrade. The legacy /strat page redirects to the new view; its arm endpoint is retired, while saved paper ledgers and settlement are preserved.

## Fit locally

Reserve the protected holdout if it does not already exist:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.protected_holdout
```

Then use previously saved 1 Hz predictions and official settlement records:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.cheap_reversal_train --days 14
```

The fit refuses missing protected manifests, mismatched closing times/strike prices, and insufficient same-base-model market groups. The model uses the most recent Standard model identity, causal quote/strike/time/book features, market-weighted chronological 60/20/20 training, calibration and development-test splits. Protected markets are excluded. The resulting JSON artifact is development-only and displayed only against a matching Standard hash, for observations strictly after all development markets. It does not modify Standard or permit live orders. Development metrics are not a fresh protected-holdout result.

## Next research gate

Collect prospective frozen predictions on the 1,000-market holdout, without feature selection or threshold tuning on it. Evaluate calibration by price band, log loss, Brier score, coverage, realistic fees and fills, and clustered uncertainty. A quoted price is not a fill. Never promote based on accuracy alone. Automatic execution remains disabled for this challenger.
