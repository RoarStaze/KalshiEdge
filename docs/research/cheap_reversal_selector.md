# Cheap-side settlement research — first milestone

The Bitcoin header now has Standard and Reversal choices. Standard is unchanged.
Reversal examines both sides of the same live market for quoted asks from 1 to 20 cents. It shows a quoted gross payout multiple, Standard model probability and gross price/probability difference. These are **not** a separately fitted reversal forecast, executable edge, or recommendation. Missing book data cannot create an entry. The mode is read-only; it does not change the existing Standard AutoTrade state. Legacy /strat redirects to the new view; new legacy paper entries cannot be armed via the old endpoint, and historical paper ledgers remain intact for settlement.

## Next research gate

Fit an independent cheap-side settlement challenger using only causal point-in-time features, validated official outcomes, market-grouped chronological training/calibration and the protected 1,000-market holdout. Keep quoted ask, fees, depth, and observed settlement separate. Count at most one predeclared entry per market in policy evaluation. Report Brier score, log loss, calibration by price band, coverage, post-cost quoted returns (not actual fills), and clustered uncertainty. Never reuse the protected evaluation set for feature selection or tuning. Do not promote based on accuracy alone. No fitted reversal probability is displayed until a validated artifact exists.
