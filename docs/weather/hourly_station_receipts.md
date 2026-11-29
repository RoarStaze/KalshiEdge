# Prospective station-receipt research

Keep the existing KalshiEdge dashboard running so its normal index collector
supplies the canonical minute observations. In a separate terminal run:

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
