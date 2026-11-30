# Prospective station-receipt research

Run the station research collector (the dashboard is optional):

    python -m kalshi_edge.weather.hourly_station_receipts --duration-minutes 60

The collector queries published Kalshi station membership and NOAA AWC METAR
observations (one request per minute by default). METAR is an airport proxy,
not the proprietary Kalshi one-minute sensor stream; reports are not guaranteed
to occur each minute. Local HTTP response completion is recorded, not inferred
source publication time. Revisions are retained. Initial fetch/backlog is included
in the latency statistics; these are observation-to-local-receipt ages, not
network or publication latency estimates.

Station trend, wind, age and weighted trend disagreement are timestamp gated.
A fixed 50/50 blend of index and station tendencies is frozen at hourly
5/15/30/45/60-minute checkpoints (within two minutes after each checkpoint,
using actual receipt time). It is compared to the identical index-only tendency
on paired exact-target canonical normal index observations, requiring same
configuration and receipt after target. Missing data is not imputed.
The resulting temperature MAE is exploratory, not market-direction accuracy,
not a V30 comparison, and not live certification.

    python -m kalshi_edge.weather.hourly_station_receipts --report

No production forecast, live decision, or order placement changes.

## Freshness-weighted prospective shadow

Each constituent trend is weighted by a fixed observation-age factor: 1 through
15 minutes, linearly decreasing to 0 at 45 minutes. The total freshness-adjusted
configuration weight controls how much of the original 50% station contribution
is allowed. At zero weight the candidate equals the index-only baseline. The
freshness candidate is frozen in the original shadow row's evidence JSON when
that row is first inserted. Legacy shadow rows are never backfilled with a
new candidate or included in the freshness variant's score.

The report includes separate matched-cohort MAE, city-hour-balanced MAE,
distinct city-hours, and original blend breakdowns by lead and weighted age.
Multiple predictions of one hourly target are dependent observations; balanced
MAE is not an independent confidence interval. This is an exploratory fixed
rule, not a certified replacement for the live V30 model.

## Independent canonical index collection

The station research command also polls the canonical Kalshi index itself for all
four cities once per cycle. It uses the existing validated index parser and
a separate weather_station_index_research table, recording actual HTTP receipt
timestamps and first-seen values. It does not write the dashboard index table.
The dashboard does not need to be running. New shadow forecasts identify their
index source; legacy forecasts continue to resolve against their original table.
Each poll reports index source status, inserted points, latest observation age,
and a shadow skip reason or SAVED. Existing forecasts are not overwritten.

## Unresolved forecast diagnostics

The report lists `unresolved_reasons` and up to 100 non-future
`unresolved_targets` with city, target, horizon, expected configuration,
observed configuration/status and receipt (when present). Receipt comparisons
use actual UTC epoch timestamps, including fractional seconds. Exact normal
canonical targets with matching configuration remain required; missing,
degraded or mismatched observations are not silently substituted. This is
temperature research, not independent contract settlement verification.
Run `--report` without collecting additional observations to inspect the
existing journal.

## Frozen horizon-specific candidate

The initial station audit suggested a possible benefit at 30 and 45 minutes,
but only a few city-hour outcomes support that observation. As a prospective
hypothesis, horizon_v1 uses the existing age-decayed station blend at those
two horizons and uses the index-only baseline at 5, 15 and 60 minutes.
It is stored only when a new forecast is first frozen. Older rows are not
retroactively populated. This is not a replacement for the production model.

`--comparison` reads the database without downloading anything or writing
forecasts. It compares index-only, fixed station blend, freshness blend and
horizon blend on exactly the same newly frozen and resolved rows. All reported
MAEs in the comparison give each city-hour equal weight; by-lead and by-city
breakdowns use the same paired sample. The previous freshness results remain
separately visible. The provisional minimum research screen is 100 distinct
city-hours across seven UTC dates and 20 city-hours at each of 30 and 45
minutes. Meeting this screen only triggers review, never live promotion.
No YES/NO accuracy, production-model comparison or trading performance is
established by temperature MAE alone.
