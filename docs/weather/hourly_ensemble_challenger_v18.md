# V18 frozen-production ensemble challenger

This read-only experimental benchmark compares the recorded incumbent forecast, including its original YES probability, against a trained recency-weighted convex ensemble of that forecast, the actual current weighted index and (when complete, exactly matched archived evidence exists) HRRR/NBM index projections.

Run from the repository root:

```powershell
$env:PYTHONPATH = "src"
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_ensemble_challenger
```

Use `--db PATH` to override the default weather database. The script reads original frozen forward snapshots and reconciled outcomes in read-only SQLite mode, groups by city, horizon, calibration version and incumbent model kind, uses chronological 60/20/20 fit/selection/final-test splits and excludes any training outcome not yet audited by the corresponding cutoff. It requires at least 48 available training rows and 24 rows in each validation and final-test split. Exact joins and matching timestamps are required for physical features. It reports MAE, CRPS, Brier, log loss, directional accuracy and 90% interval coverage. No production promotion or trading occurs. Re-running the retrospective comparison is not an independent prospective validation.

No LAMP/RRFS ingestion, XGBoost, station-level Kalman filter or correlated Monte Carlo is included in this initial isolated implementation. Those remain separate research upgrades requiring causal station-level archives. If the physical coverage is incomplete the initial candidate uses only the incumbent and current index. No result is claimed from fixtures or missing data.


## Exploratory cross-configuration archive transfer

The historical settled-market command reports `v18_cross_config_transfer` in addition to the strict `v18_retrospective_ensemble` groups. The new section has one group per requested city and horizon, with counts by original index configuration and by final-test configuration. The original forecast for each row must still come from its own version-specific walk-forward fit. Only the downstream bounded postprocessor shares earlier forecast errors across versions. Duplicate target hours or missing configuration identity are invalid. The original 60/20/20 chronology and evidence minimums remain unchanged.

This is a transfer experiment on previously explored historical dates, not an independent lockbox or certification. Reconstructing historical availability relies on the original 10-minute assumed Index delay and official settlement times rather than first local receipts. No physical forecasts enter this experiment; the strict live and version-specific paths remain unchanged.
