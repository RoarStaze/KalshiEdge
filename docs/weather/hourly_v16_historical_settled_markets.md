# WeatherEdge V16 — already-settled Kalshi hourly market backtest

**Purpose:** use existing publicly settled hourly contracts as real YES/NO
outcome evidence, without waiting for new market settlements or inventing NOAA
historical inputs.

Kalshi maintains two public market stores: current/recent
`GET /markets?status=settled&series_ticker=...` and archived
`GET /historical/markets?series_ticker=...`. The official
`GET /historical/cutoff` sets their split. Both are cursor-paginated
with bounded page counts, SHA-256 source-response receipts, duplicate/conflict
detection, and explicit errors for incomplete pagination.

Official documentation:
- https://docs.kalshi.com/api-reference/historical/get-historical-markets
- https://docs.kalshi.com/api-reference/market/get-markets
- https://docs.kalshi.com/api-reference/historical/get-historical-cutoff-timestamps

## Supported contracts

Only actual Kalshi multi-station hourly index series qualify:
`KXTEMPCHIHS` (chicago), `KXTEMPNYCHS` (nyc), `KXTEMPLAXHS`
(la-coastal), and `KXTEMPMIAH` (miami).

Each scored market must:
1. Have a series-consistent actual event ticker, decoded as a *real Eastern*
   target hour (including DST protections), and a documented binary
   temperature threshold with compatible strike and rules.
2. Be finalized, not provisional, with explicit YES or NO result,
   a settlement timestamp strictly after target, and a valid close time.
3. Have a recorded creation and opening time no later than the simulated
   forecast cutoff; trading must still be open at that cutoff.
4. Be selected by closest threshold to the **current pre-decision Index**
   observation, without using the eventual market result, price or future
   forecast errors. Both old and new models score the same selected ticker.
5. Agree with the **exact canonical target-hour Kalshi Index observation**
   from the existing archived data. Exchange disagreement is reported
   separately and excluded, never replaced by a convenient alternate strike.
   A market without a matching target-hour Index reading is NOT certified.

Historical market results are used only for scoring unless explicitly in
the **market-probability calibration** subexperiment. That calibration fits
a small bounded temperature/bias adjustment to previously held-out
predicted YES probabilities using **earlier settled** historical markets
only; later untapped folds test the adjustment. Temperature model
coefficients (V12/V13/V14) are fitted on older Index observations, never
market settlement results. Probability calibrator results are also
retrospective research and are not an automatic trading or model promotion.

## One-time historical research command

Run directly after updating GitHub main. Uses the previous exact
90-day snapshot and existing checksum-verified Index archive cache
when available:

```powershell
cd "$HOME\Desktop\KalshiEdge"
git pull --ff-only origin main
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_historical_markets `
  --days 90 `
  --end-utc 2026-11-28T02:00:00Z `
  --challenger v14 `
  --request-interval-seconds 2 `
  --output "data\weather\historical-settled-markets-v16.json"
```

Optional focused probe: `--city chicago --lead 30`.

Printed columns: city, lead, reconstructed Index forecast hours, genuine
Kalshi-settled market pairs, incumbent Brier, V14 Brier and V14 MAE.
The JSON also includes log loss, directional accuracy, archive source
digests, market outcome conflicts, missing pre-deadline markets, and the
older-settlement-trained probability calibrator's untouched results.
The same historical target hours across different lead buckets are **not
independent**; never report their sum as independent market count.

## Research limitations

This does not reconstruct original market metadata *receipt* timestamps.
The historical Index replay assumes event+10 minutes availability, unverified
against original publication receipts. Later settlement is authentic Kalshi
exchange outcome evidence, not independent NOAA station attestation.
Backtesting archived forecast data is different from an immutable live
forecast and cannot substantiate real-time availability, trading execution,
unbiased order fills, EV, certified calibration, or profitability.

**V15's NOAA HRRR/NBM fusion is NOT retrospectively tested by this command:**
Kalshi market results alone have no original archived NOAA issue/arrival
record. V15 remains separately evaluated with original point-in-time NOAA
forecast pairs. V16 is a historical outcome benchmark for V13/V14 and
a strictly chronological market-calibration research challenger.
