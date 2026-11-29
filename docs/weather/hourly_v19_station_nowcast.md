# V19: station-resolved physical nowcast

## Research scope
V19 is a shadow challenger only, not a replacement for the existing hourly forecast.
It reads official Kalshi calibration configurations already known by the forecast
cutoff, takes NOAA HRRR/NBM nearest-grid 2 m forecasts and actual NOAA LAMP
ICAO station temperature guidance (hourly ASCII bulletin), and blends each
station's model temperatures with age-dependent, bounded METAR trend corrections.
It requires complete station membership for each included physical model and
at least 60% of published index weight represented by recent METAR observations.
Missing observations at remaining stations use actual model guidance, not invented
observations. Airport/grid proxies are not the publisher's exact HF-ASOS feed.

Weights, station offsets and city reference use the published configuration;
the actual latest canonical index supplies a bounded aggregate bias anchor.
The normal distribution's uncertainty uses a common error floor and correlated
station model disagreement. These are fixed heuristic coefficients, not an
empirically calibrated distribution, Kalman filter, XGBoost or Monte Carlo model.

## Data collection
Run the usual `kalshiedge start` after updating. The supervisor now schedules
constituent METAR observations every five minutes and LAMP every 15 minutes.
LAMP fetches official calibration histories independently of the optional HRRR/NBM
GRIB decoder, and archives forecasts for the next two exact UTC hours, with issue
and actual receipt timestamps. HRRR/NBM existing collection is retained.
All station forecasts must be available by the incumbent's exact frozen cutoff.
V19 candidate evidence and predictions are written into new immutable forward
snapshots only; historical snapshots are not rewritten.

Official source documentation:
- https://www.nco.ncep.noaa.gov/pmb/products/lmp/
- https://vlab.noaa.gov/web/mdl/point-lamp
- https://aviationweather.gov/data/api/

## Check coverage and compare
From the repository root, run:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/weather/test_hourly_v19.py tests/weather/test_hourly_lamp.py tests/weather/test_hourly_forward.py
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v19 --db "data\weather\weatheredge.sqlite3" --replay
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v19 --db "data\weather\weatheredge.sqlite3"
```

The first comparison reconstructs a fixed V19 forecast strictly from locally
received earlier source data where it exists; it is retrospective. The second
scores only new prospective snapshots. Both score the identical original frozen
incumbent forecast and exact reconciled contract, not a weaker proxy.
Reported metrics include MAE, CRPS, Brier score, log loss, directional accuracy
and interval coverage, grouped by city, lead, index configuration and
incumbent version. Under 24 matched hours is descriptive only; larger groups
remain research only. Coverage is reported, not silently dropped. No live
promotion, trading, or probability certification is possible in this module.

## Remaining work
Real-source smoke test, historical NOAA backfill where issue/publication evidence
is available, RRFS ingestion, source-specific station error estimation and
independent statistical calibration. No accuracy gain has been established.
