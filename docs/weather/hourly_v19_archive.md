# V19 historical station research

The command downloads existing Iowa Environmental Mesonet LAV (NOAA LAMP) MOS forecasts and ASOS observations, reuses the Kalshi historical V14 walk-forward matched contracts, reconstructs each historical V19 station forecast using the calibration effective and published by the historical decision time, and compares identical contract outcomes. No running collector or new settlement is required.

From repository root:
```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/weather/test_hourly_v19_archive.py
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v19_archive --days 90 --end-utc 2026-11-28T02:00:00Z --index-cache-dir data/weather/historical_archive_cache_v14
```

The first archive download can require substantial time and requests; the station data are cached separately from the existing index cache. Missing or conflicting station values are excluded. A complete LAMP cycle for all index members is required, and the V19 station observation coverage gate remains unchanged. Archived model availability is approximated by cycle time + 90 minutes, ASOS observation availability by observation time + 10 minutes, and the existing historical index availability by event time + 10 minutes. These are conservative research assumptions, not proven original publication/receipt times. IEM's LAV archive may contain only selected cycles; coverage can be incomplete. The benchmark reports missing inputs and per-station availability.

The fixed V19 forecast and a probability blend with reconstructed V14 are compared on the same chronological final 20% of matched rows, after the first 60% is used to fit blend weights and the next 20% to accept or reject the blend. Only already settled labels are eligible for fitting and selection at the corresponding cutoff. The final metrics are untouched by the fitting code. The same settlement can occur at multiple horizons; groups are independent research summaries, not independent bets. For a blended forecast, temperature distribution metrics use a moment-matched Gaussian approximation while contract probabilities are mixed directly. Historical calibration versions are explicitly tracked. Under-sized groups have descriptive matched-only metrics but no final-test claim.

This initial archive experiment is LAMP + ASOS only; it does not download historical HRRR, NBM or RRFS fields. It compares reconstructed V14, not the actual live production predictions. Previously explored dates are not a new sealed lockbox. It cannot activate a model, certify live probabilities, or place orders. The prospective V19 path remains separate.

Sources:
- https://mesonet.agron.iastate.edu/mos/
- https://mesonet.agron.iastate.edu/cgi-bin/request/mos.py?help=
- https://mesonet.agron.iastate.edu/request/download.phtml


## V20: regime-conditioned station reliability

The same command now reports V20 alongside the original V19 adaptive blend.
Within each city and horizon, training rows fit separate bounded station
weights according to the sign agreement of the predicted temperature changes
and whether the V14/physical disagreement exceeds the incumbent uncertainty
(with a 0.5 F floor). A neutral regime includes changes smaller than 0.1 F.
Each regime needs at least 24 training pairs; sparse or unseen regimes use
the fitted global V19 weight. A ridge penalty of 4 shrinks fitted weights
toward that global training weight.

Selection compares V20 with the original validation-selected V19 blend on
the same validation rows, requiring lower Brier and log loss with no loss
of directional accuracy. Otherwise it retains V19. Both are compared on
identical final rows; the original V19 metrics and evidence thresholds
remain unchanged. The JSON also records raw regime metrics, selected
metrics, fitted weights and training regime counts.

This experiment reuses historical dates examined in V19 research, so the
final partition is an exploratory comparison rather than a new independent
lockbox. No production model, trading behavior or live certification changes.
No new live collection is required.
