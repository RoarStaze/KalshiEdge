# WeatherEdge V17 — selective calibration with sealed historical final dates

## Question

The V16 retrospective market calibration passed its configured Brier/log-loss
gates in 11 of 19 city/lead combinations. Those outcomes **do not certify**
higher live accuracy. V16 refit a calibrator repeatedly and accumulated one
aggregate test score per city/lead; its `historical_holdout_improved` flag
is **not** evidence that selecting the best settings on those same data will
generalize to a later, untouched period.

V17 explicitly asks whether a **preselected** local or pooled calibrator
outperforms its unchanged original V13/V14 market probability on a separate
chronologically later set of historical YES/NO contract outcomes.

## Method and leakage controls

For each city and 5/15/30/45/60 minute forecast horizon:

1. Reconstruct Kalshi Index forecasts and match finalized hourly index
   contracts with the already implemented V16 market/Index source audit.
2. Use only V13/V14 **out-of-fold held-out predictions** in which the model
   trained on strictly preceding Index hours. No in-sample model predictions,
   future Index readings, current contract settlement results, or synthetic
   NOAA inputs become training features.
3. Partition actual target *calendar dates* chronologically into an earlier
   **55% fitting period**, next **25% selection-validation period**, and last
   **20% sealed final test period**, with integer-date rounding.
   At least eight distinct dates, 24 validation pairs/2 days and 24
   final-test pairs/3 days are required. Report an explicit insufficiency
   status otherwise.
4. At the start of validation, fit two candidate YES/NO calibrators using
   only settled contracts **strictly before** that start time:
   - **Local:** same city and forecast lead, at least 48 older market
     observations and both YES/NO outcomes.
   - **Pooled:** multiple cities at the **same forecast lead**, at least
     96 older market observations and both outcomes.
   Uses the already bounded V16 temperature/bias grid, no arbitrary tuning.
5. Choose a model using only validation. It must improve Brier by at least
   0.002 and log-loss by at least 0.005 and improve **both metrics on at
   least 60% of individual validation days**. Choose none if both fail.
   Prefer a pooled calibrator when it is within 0.002 Brier and 0.005
   log-loss of an otherwise winning local fit.
6. Refit the **selected model family** on all earlier outcomes available
   before the first final-test forecast, **never on the final-test labels**.
   Lock parameters before scoring the final 20% of historical dates.
7. Score the unchanged raw probability and the locked calibrated probability
   on the same contract and target hour. Publish paired final Brier,
   log-loss, accuracy, positive-day fraction, selection/final cutoffs, row
   counts, selected fit parameters and `RESEARCH_PASS`/
   `RESEARCH_INCONCLUSIVE`/`NO_CALIBRATION_EDGE` verdict.

**Caveat:** This is a retrospective *selection-and-final* design, not a
fully prospective trial. Different cities may have different historical
date boundaries. Historical Kalshi Index publication/market metadata
receipts are not authenticated, and there is no historical order execution.
At most 90 days of archived Index history are used; many city/lead windows
will have few valid days. Three final days do not establish statistical
significance. A `RESEARCH_PASS` is **not** live-model qualification;
the system cannot promote any result or enable weather trades.

V17 does not generate or validate historical HRRR/NBM forecasts and does
not supersede the separately receipt-audited V15 physical evidence gate.

## Run on the same historical period

```powershell
cd "$HOME\Desktop\KalshiEdge"
git pull --ff-only origin main
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_historical_markets `
  --days 90 `
  --end-utc 2026-11-28T02:00:00Z `
  --challenger v14 `
  --request-interval-seconds 2 `
  --output "data\weather\historical-settled-markets-v17.json"
```

The terminal displays the original V16 table followed by V17's selected
calibrator, final-sample size, paired Brier improvement and verdict per
city/lead. The JSON includes all cutoff and validation audits under
`v17_selective_calibration.groups`. You do not need to launch a separate
service; the historical command reuses the existing source-verified daily
Index archive cache.

```powershell
$r = Get-Content "data\weather\historical-settled-markets-v17.json" -Raw |
  ConvertFrom-Json
$r.v17_selective_calibration.groups |
  Select-Object city,lead_minutes,selection,research_verdict,
    @{n="FinalPairs";e={$_.final_test.hours}},
    @{n="BrierGain";e={$_.final_test.brier_gain}},
    @{n="LogLossGain";e={$_.final_test.log_loss_gain}} |
  Format-Table -AutoSize
```

A displayed zero/near-zero gain is not a model win. Neither a better Brier
score nor a directional hit-rate improvement proves executable trading EV
or profitability.
