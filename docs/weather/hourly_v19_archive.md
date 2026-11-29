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


## V21: anchored same-cycle atmospheric tendency

The absolute station forecast can be biased relative to Kalshi's weighted
canonical index. V21 instead measures each constituent's predicted change
from the original historical index event time to settlement, using linear
interpolation between hourly LAMP valid times and the exact same already
available LAMP cycle for every temperature. The official constituent weights
aggregate the changes; constant station calibration offsets cancel. Add
the bounded weighted change to the latest causal canonical index reading.

The training-only fit chooses a regularized convex probability blend with
the original V14 forecast. Validation compares it against the V20-selected
policy on the identical validation rows; selection requires lower Brier and
log loss, nondecreasing directional accuracy, and at least 24 validation
tendencies. Missing tendencies fall back to V20 in validation and final
evaluation. No matched V19 rows are deliberately removed merely because
the additional LAMP valid hours are missing. Final available counts and
the selected V21 scores are reported. Temperature uncertainty is a
moment-matched Gaussian approximation, not certified.

Run the same V19 archive command using the existing archive caches.
There is no new live collection requirement. The final dates have already
been examined in earlier versions, so this remains exploratory. It does not
change the live model. Historical HRRR/NBM/RRFS are not yet added.


## V22: historical HRRR/NBM anchored tendencies

Add `--nwp` to the same archive command to sample archived NOAA HRRR and NBM
ordinary 2-m temperature fields. The fixed cycle is three hours before the
settlement target, with an assumed two-hour publication delay. The original
forecast cutoff must be at or after that delay. Use the exact same cycle for
both interpolated anchor and target values, then aggregate station changes
with the Kalshi configuration weights. Current AWC airport coordinates are
proxies, not verified historical sensor coordinates. Each original GRIB field
is checked for issue/valid timestamps, sampled once for the union of stations,
and discarded after writing hashed station samples to the resumable cache
`data/weather/v19_archive_cache/nwp_samples_v22`. Missing fields are not
imputed. GRIB decoding requires the existing optional weather dependencies.

Fit a bounded probability blend between V21 and the HRRR, NBM or equally
averaged HRRR/NBM tendency, using the earlier training rows and comparing
the resulting policy on validation before scoring the identical V21 final
rows. Missing physical fields fall back to V21. No new live collection or
settlement is required. V22 preserves the previous research cohorts and
reports available final fields separately for each model. These are exploratory
results on previously examined dates with assumed publication timing; no
model is promoted.

The first download may be large and time-consuming; use
`--nwp-max-fields 30` for a bounded downloader smoke test, or omit the option
for the complete backtest. A limited download is not an accuracy comparison
with full NWP coverage. The cached samples are reused in subsequent runs.
The raw fields are not retained. Source errors and archive coverage are
reported in the JSON. NOAA archive sources:
https://registry.opendata.aws/noaa-hrrr-pds/
https://registry.opendata.aws/noaa-nbm/


## V23: fast cache-first research

Use `--fast` **instead of** `--nwp` with the original 90-day dates and
existing index-cache directory. Do not run the bulk GRIB downloader for
routine model development. Existing V22 sample files remain untouched.

V23 extracts a weighted recent observed ASOS temperature slope (requiring
at least 60% constituent weight with recent valid paired observations),
combines it with the V21 same-cycle LAMP tendency, and evaluates a compact
training-only grid of mixing weights and uncertainty scales. Validation
requires lower Brier and log loss without lower directional accuracy
relative to V21. Missing inputs fall back to V21. Identical chronological
partitions are maintained; final outcomes cannot select parameters.

Fast mode disallows new station/GRIB downloads and index window downloads.
The first run reconstructs pairs using the existing caches and refreshes
settled-market metadata/calibration records with a 180-second request-start
budget and per-request timeout bounded by 15 seconds (retry pacing and CPU
reconstruction can add elapsed time). Cache misses or incomplete sources
are reported rather than triggering bulk downloads. A successful reconstruction
writes integrity-checked matched rows and provenance under
`data/weather/v19_archive_cache/fast_pairs_v23`. Repeat runs for identical
dates, cities and horizons load the saved rows directly and make no network
requests. Delete the specific feature-cache file only when deliberately
rebuilding the historical cohort. This is research on previously explored
dates, not independent validation or a production model update.


### V23 fast-cache recovery

An earlier successful replay's `v*-historical*.json` report in the weather
data directory may identify a compatible cached ASOS response. Fast mode
first tries the original exact request key, then checks previous source
manifests for a station superset with identical non-station query
parameters and a matching SHA-256 of the original response. Extra stations
are excluded after validating the original response's station identities.
No additional ASOS download is triggered. Keep the earlier reports and
station cache together.

The first feature-cache build now saves each successfully reconstructed
city baseline separately under `fast_baseline_v23`. If the bounded
metadata retrieval cannot finish every city, the report exposes the
underlying error and marks the run `FAST_REPLAY_INCOMPLETE`. Partial
results are not comparable to the complete earlier benchmark. Retry the
same command to reuse completed cities; the original metadata request
budget and bulk-download restrictions are maintained.


## V24: offline robust temperature residual learning

Use `--offline` with the same dates, cities, leads, and cache directory as
the successful V23 replay. This requires the existing integrity-checked
`fast_pairs_v23` cache and refuses reconstruction if it is missing. It
does not download any weather or market data.

V24 fits a small robust ridge regression per city/horizon using V14
temperature errors normalized by the original forecast uncertainty.
Features include baseline movement, LAMP and observed ASOS movement,
the absolute physical forecast discrepancy, missing ASOS indicator and
UTC hour harmonics. It performs three fixed robust weighting iterations,
shrinks uncertainty toward the incumbent, bounds corrections, and mixes
the resulting probability with V23 at a fixed 75% challenger weight.
All coefficients and scale estimates use training rows alone.
The challenger must improve validation Brier and log loss without reducing
validation accuracy; otherwise it retains V23. Missing required inputs
fall back to V23. Scoring uses the same chronological final rows.

These are exploratory results on dates already examined; they cannot
establish independent performance or certify live deployment. No live
predictor or order behavior is changed. The NYC undersampled groups
remain unscored under the existing minimums.


## V25: offline empirical residual probabilities

The same `--offline` command now evaluates V25 on the original V24
partitions. In the training partition only, expanding blocks of 16
targets after an initial 48 targets fit V24 using settled earlier labels
and estimate standardized temperature errors on the next block. A minimum
24 such errors is needed. The probability at the strike is estimated by
a Gaussian-kernel smoothed empirical survival distribution (bandwidth
0.35 standardized units), shrunk by 24 standard-normal pseudo-observations.
A fixed equal-weight mixture combines that probability with V24's selected
policy. Temperature means and uncertainty moments are left unchanged;
this experiment calibrates contract probabilities, not a full distribution.

Selection requires better validation Brier and log loss without lower
accuracy. Sparse groups retain V24. The same final rows are scored; no
weather downloads, live collection or production changes are required.
The repeatedly examined historical period is exploratory, not an independent
lockbox. A new chronological evaluation is needed before deployment.


## V26: offline pooled residual learning

The existing `--offline` feature-cache command compares a pooled robust
ridge temperature residual model with the validation-selected V25 policy.
It shares normalized LAMP/ASOS movement and physical forecast discrepancy
features across cities and horizons, with regularized city and horizon
intercepts, time-of-day harmonics, and horizon-dependent movement effects.

Donor training rows are limited to their original chronological training
prefix and must precede the earliest held-out target in their city across
all horizons. Each target group's fit additionally requires that all
donor labels were available by its own training cutoff. Multiple horizon
rows for the same city/settlement hour have a combined initial sample
weight of one. Three robust ridge iterations and a fixed 75% challenger
mixture keep computation bounded. Validation must improve Brier and log
loss without reducing directional accuracy; missing features retain V25.

The matched final cohort is unchanged. NYC remains excluded from the
final comparison where its original sample minimums are unmet. V26 only
runs after a frozen feature cache is loaded. Previously examined dates
and assumed historical receipt delays remain exploratory; no live
predictor or order changes are made.


## V27: offline nonlinear residual learning and settlement-balanced audit

The same offline cache replay now also evaluates a fixed nonlinear
extension of the V26 ridge model. Twelve bounded terms represent
curvature, interactions between forecast movements, and horizon/time
effects. The original training pool, label-availability cutoffs, robust
ridge iterations and fixed 75% challenger mixture are reused. V26's
original feature basis remains the default. Selection requires better
validation Brier and log loss without reducing directional accuracy.
Missing required features retain the selected V26 policy.

The final paired cohort remains unchanged. The report adds both the
ordinary horizon-weighted metrics and a descriptive settlement-balanced
audit (average forecast horizon scores within each city/hour, then
weight each city/hour equally). Different cities/hours may still be
correlated; the audit is not a significance test. The same historical
dates have been examined repeatedly and should not be treated as an
independent holdout. No live deployment, new downloads or order changes.


## V28: offline direct contract probability correction

V28 fits a regularized logistic outcome model with the original V14
probability logit as a fixed offset, and normalized historical
temperature movement, physical discrepancy, city, horizon and time
features. It uses the V26 protected donor pool, settlement-balanced
training weights, and target-group label availability cutoff. Eight
bounded Newton iterations with backtracking fit the correction using
training labels alone. Sparse classes or missing inputs retain V27.
The probability is mixed with the selected V27 probability at a fixed
75% challenger weight; temperature mean and sigma are unchanged.

The validation gate requires better Brier score and log loss without
lower accuracy. Final rows are identical, with pair-weighted and
city-hour-balanced comparisons reported. This is a probability-only
research challenger, not a coherent fitted temperature distribution.
The historical period has been repeatedly examined and is not a new
independent holdout. No network requests or live predictor changes.


## V29: synchronized offline walk-forward audit

Add `--walkforward` to the existing `--offline` command. V29 does not
introduce another predictive model: it reevaluates the cached V14
reconstruction and the selected V19, V20, V21 and V23–V28 policies.
The frozen cache is required, and no weather or market requests are made.

Three disjoint test windows start at 50%, 65% and 80% of the sorted
distinct UTC settlement timestamps and end at 65%, 80% and archive end.
The corresponding validation starts are 30%, 45% and 60%. These fixed
boundaries are shared across cities and horizons. Every training label
must precede the earliest validation decision, and every validation
label must be available by the earliest test decision. Donor rows for
pooled models are from the same globally protected training period.
Earlier test windows can become training evidence in later windows.

The original minimum of 48 training and 24 validation rows remains;
short test windows can be scored with one or more eligible rows because
the pooled audit reports coverage and combines disjoint windows.
Sparse groups are omitted from the matched comparison, with planned
and scored counts per group and fold. The report computes ordinary
pair-weighted and equally weighted city/hour Brier, accuracy and log
loss on identical rows for each version. V22 is not included because
the frozen cache does not include historical NWP fields.

The original 60/20/20 benchmark remains unchanged. V14's probabilities
are existing causal historical reconstructions, not freshly fitted in
each V29 window; later challengers are refitted within each window.
All dates have already been explored, and historical receipt delays
remain assumptions. This audit improves retrospective robustness but
is not a new independent lockbox or live certification.


## V30: coverage-complete adaptive policy

The existing `--offline --walkforward` command retains the original V29
matched-only comparison and adds V30 on the entire planned historical test
cohort. For sufficiently trained groups, V30 uses V24 unless the fixed
equal mixture of V24 and V28 reduces validation Brier by at least 0.002,
improves log loss and does not reduce validation accuracy.

For groups that cannot satisfy the original training/validation minimums,
all existing versions are evaluated with a V14 fallback rather than
dropping their test rows. V30 additionally evaluates a V26 pooled ridge
fallback trained on the same globally protected donor pool. It is accepted
only if earlier settled validation rows from sparse groups contain at
least 24 distinct city-hours and the settlement-balanced Brier/log-loss/
accuracy gate passes. Missing features retain V14. No test outcomes
choose either policy. The sparse validation metrics use the V24 column
as a temporary label for the candidate pooled fallback, not a V24 model.
V30 reports restored counts and the chosen sparse policy for each fold.

This is full coverage of the planned **cached** test cohort, not all
historical markets or a live coverage guarantee. The dates have already
been examined; these results remain exploratory. Historical receipt
delays are assumed. No new network requests or production changes.


## V31: descriptive confidence reliability audit

The existing offline walk-forward command now reports V14, V24 and V30
on the full V30 cached test cohort at fixed confidence thresholds
50%, 60%, 70%, 80%, 90% and 95%. Confidence is max(p,1-p);
p>=0.5 predicts YES. Each threshold reports qualified rows, correct
predictions, coverage relative to the entire cohort, conditional accuracy,
mean confidence and unique qualified city-hours. Balanced accuracy
averages qualified horizons within each qualified city-hour, then
weights those city-hours equally. Qualified cohorts may differ between
models. Non-overlapping confidence bins and pair-weighted top-label ECE
are included in JSON. Empty bins have null accuracy/confidence.

No forecasts, thresholds or orders are optimized or changed. These
descriptive results do not establish future reliability, and correlated
horizons must not be treated as independent observations. No additional
downloads or production changes.


## V32: earliest qualifying decision per city-hour

The offline walk-forward replay reports a separate single-decision
audit of V14, V24 and V30 on the full cached test cohort. For each
city-hour, order its available forecasts by the original decision
timestamp, breaking timestamp ties by longer nominal horizon first.
At each fixed confidence threshold (50%, 70%, 80%, 90%, 95%), record
the first qualifying forecast and ignore all subsequent forecasts
for that city-hour. If no forecast qualifies, abstain. This policy
does not inspect the outcome or future confidence when selecting a
decision. Report decision counts, correct/incorrect counts, coverage
of available city-hours, accuracy, mean confidence and the horizon
breakdown. Different horizons may refer to different contract strikes;
the selected forecast is scored against its own verified cached label.

This is a retrospective decision-policy audit, not a forecast upgrade
or profit simulation. No executable prices, fees, fills, or independent
live certification are implied. The thresholds are fixed, the
historical period has already been examined, and production and real
order behavior are unchanged. No downloads or further fitting are
required beyond the existing offline walk-forward model replay.


## V33: frozen V30 research inference artifact

Run the dedicated offline module:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v33_shadow_policy `
  --days 90 --end-utc 2026-11-28T02:00:00Z `
  --output "data/weather/v33-shadow-policy.json"
```

This uses the exact existing V23 cache identity (default cities and
horizons) and the final globally synchronized V29/V30 fold. It freezes
the training-only fitted parameters, validation-selected chain and
sparse-group fallback policies for the groups represented in that test
window. Before writing the JSON, standalone inference must reproduce all
final-fold V30 probabilities to within 1e-12. Inference rejects decisions
before the simulated selection cutoff and reads only forecast-time
inputs. The artifact is written atomically and includes a SHA-256
integrity checksum and the source cache digest. This is not a signed
artifact or independent validation; test labels are not serialized.

The exporter does not refit on the final test labels, download data, or
require another live collection period. The historical input schema
must still be matched by a prospective adapter. In particular, historical
station forecasts use LAMP only, whereas the existing V19 live path may
combine multiple NWP models. The live V14 baseline feature contract and
same-cycle LAMP anchor reconstruction still need parity verification.
The artifact has live_ready=false, shadow_only=true, and
real_orders_enabled=false. Nothing in the application consumes this
artifact yet, and existing forecasts and orders remain unchanged.


## V34: read-only live feature bridge diagnostic

Run while the normal application has recent locally received weather data:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v34_live_bridge
```

The default database is `data/weather/weatheredge.sqlite3` and default
policy is `data/weather/v33-shadow-policy.json`. Override using `--db`
or `--policy`. The command opens SQLite in read-only/query-only mode,
makes no network requests, and prints per-city shadow probabilities or
explicit unavailable reasons. It refits a small V14 baseline using up to
eight days of existing receipt-validated index history, the latest
contiguous training stretch (at least 72 hours), and no labels received
after the decision. It chooses the nearest current-index contract with
recent verified listing metadata and an explicit future close timestamp.

For non-V14 policies it requires a matching calibration, LAMP-only
station prediction and same-bulletin, same-cycle anchor interpolation,
with actual receipts no later than the decision. The historical 90-minute
LAMP and 10-minute ASOS delay assumptions are also enforced as minimum
age filters. Missing or incomplete required evidence is not imputed.
The existing collector may not have retained the same-cycle anchor
fields; this diagnostic exposes that gap. The live METAR proxy,
actual index receipts, rolling V14 fit, and nearest nominal lead bucket
are not identical to historical IEM ASOS data, assumed index receipt
times, historical block fitting, or exact lead cutoffs. Thus V33's
historical probability parity does not certify live feature parity.

The command is diagnostic only. Its 90% qualification flag is descriptive,
not a validated live threshold or order instruction. It does not alter
the application, save a new journal, or enable trading. No bulk
downloads or new training-data collection are initiated.


## V35: offline pretrained V14 baseline pack

The V34 diagnostic requires 72 contiguous locally received training
hours when it has no pretrained V14 model. V35 adds a separate offline
export that uses the already downloaded V14 index windows and the
station calibration response, bound to V33's exact source cache SHA-256.
Window bodies must pass their original manifest digests and calibration
identity checks. The original feature cache and V33 artifact are not
modified.

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v35_archive_baseline `
  --days 90 --end-utc 2026-11-28T02:00:00Z
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v34_live_bridge
```

The exporter reads up to 11 days of existing cached index history,
reconstructs V14's index cases, then fits per city, exact configuration
and nominal horizon using at least 72 eligible labels within the last
eight days. It prefers the newest sufficiently long contiguous segment.
If that is unavailable, a gapped sample of at least 72 cases is allowed
for **research only** and labeled GAPPED_ARCHIVE. These fits can use the
previous historical test period, so no historical performance claim
transfers to the refitted baseline. Future or late labels relative to
the archive cutoff are excluded. Original archive receipts are assumed,
not recovered. A checksum-protected pack is saved only if at least one
model was fitted. Missing windows or calibrations are reported per city;
nothing is downloaded. The default index cache directory is
data/weather/historical_archive_cache_v14; override with
--index-cache-dir if the original cache was elsewhere.

The V34 diagnostic now automatically loads data/weather/v35-archive-baseline.json
when available (override --baseline-pack). It accepts a matching exact
city/config/horizon entry for up to eight days after the archive cutoff;
otherwise it retains the strict local history requirement. Current
index and trend features still require actual local receipt evidence.
For a missing live prior-day analogue only, it may consult the separate
three-day archived analogue points, never replacing local records or
using archive points as the current index. The output identifies the
baseline and analogue sources. Missing V30 horizon policies receive an
explicit V14-only fallback; no neighboring model is silently borrowed.

This addresses a baseline training dependency, not all possible live
input gaps. Fresh live slopes, current configuration, market metadata,
LAMP anchor fields and ASOS observations may still be unavailable.
V33's historical parity does not establish parity for these refitted
baselines. The dashboard and trading behavior remain unchanged.


## V36: current-receipt trend features and reduced-feature baseline

The live collector retrieves a two-hour index window, while the existing
historical training loader requires every observation's first local
receipt to be at most ten minutes after its event. An older observation
already received before a current decision can be useful for a current
trend even when it is inadmissible for historical replay. V36 separates
these uses in the read-only shadow bridge. The new loader checks the
original stored point, city/configuration, source digest format,
contributors, event and receipt chronology, and rejects explicit
synthetic/backfilled points. The latest point must still be no older
than ten minutes. Required 8–18 minute, 24–42 minute, and 10–50 minute
gaps remain intact. No future receipt is used. The maximum delay of the
selected receipts is reported. Historical training and analogue receipt
requirements are unchanged. This is a prospective feature change, not
proof that the new feature distribution matches the archived replay.

For archive groups that fail specifically with
INSUFFICIENT_DIURNAL_DIVERSITY, the exporter fits a separate robust
V14 baseline with the diurnal coefficient disabled. Original defaults
and diversity checks remain unchanged elsewhere. These entries are
marked use_diurnal=false and force the shadow bridge to use V14 only,
not the V30 correction chain. Re-run the V35 offline exporter to
regenerate the baseline pack, then run the V34 bridge as before.
The four absent models from the previous export may now fit, subject
to all other training requirements. No performance claims transfer to
these reduced-feature models.

This does not fetch new index history or synthesize current data.
The live database may genuinely lack recent readings, usable market
metadata or same-cycle LAMP fields. The diagnostic still returns an
explicit reason in such cases. No production model or order changes.


## V37: one-shot live index refresh and freshness diagnostics

When all V36 forecasts return STALE_CURRENT_INDEX, run:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v34_live_bridge --refresh
```

The opt-in flag runs the existing official hourly collector once on the
selected local database (live index and current market listings), then
reopens SQLite in read-only/query-only mode for inference at a newly
sampled UTC cutoff. The collector retains first receipt timestamps and
existing collection rules. Without the flag the diagnostic remains
read-only and does not access the network.

The JSON includes the resolved database path, collector result, before
and after index freshness, event and receipt timestamps and their ages,
and per-city forecast availability. A recently received old observation
is not a fresh measurement. No freshness threshold is relaxed and no
archive temperatures are substituted for current readings. Diagnostic
freshness does not imply complete slope, LAMP or contract evidence.
If refresh succeeds but the index remains stale, inspect the actual
collector response and source observation timestamps before diagnosing
an upstream outage. Missing/stale input and invalid provenance still
block inference. No historical download, model retraining, dashboard
changes or trading is performed. Use the already exported V33 and V35
artifacts.


## V38: complete LAMP shadow anchors and station refresh

Run the existing diagnostic with `--refresh-stations` to collect a
bounded LAMP bulletin, constituent METAR observations, then the official
live index and market listings before calculating shadow probabilities.
The LAMP collector's opt-in mode retains the prior and current hour
anchor fields as well as the next two valid hours. It selects a bulletin
cycle at least 90 minutes old, issued before the earliest retained
valid hour. Shadow fields are stored separately in
`weather_hourly_shadow_lamp`, with the actual local receipt timestamp;
a past valid hour does not imply a historical receipt or a measured
temperature. The original production collector's default is unchanged.

The shadow bridge requires an eligible complete cycle and identical
bulletin digest across the anchor and target fields, exact calibration
membership, and the existing actual-receipt and model-age limits. It
never combines incomplete fields from different bulletins. A failed
station feed is reported separately and does not stop the other
refresh. No-diurnal and missing-policy V14 fallbacks remain distinct
from advanced correction policies; a frozen V30 artifact whose selected
policy is V14 is reported as FROZEN_V30_BASELINE.

This is a one-shot live diagnostic, not a new historical download,
training run, dashboard activation, or trading integration. A successful
baseline-only result does not establish advanced V30 availability.
The historic archive and prospective observation sources still differ.


## V39: automatic prospective shadow journal

When both existing model artifacts are present beside the weather database,
the normal weather supervisor collects the isolated shadow LAMP anchors
on its existing LAMP schedule and attempts V30 shadow inference after
each official index refresh. It records the first successful prediction
per city, target and nominal lead bucket, with the exact contract,
baseline and shadow probabilities, decision/capture timestamps, and
SHA-256 hashes of both model artifacts. Late captures and invalid
probabilities are rejected; subsequent forecasts cannot replace saved
snapshots. Missing artifacts or shadow errors do not activate or replace
the production forecast. The existing official result collector now
includes these immutable snapshots in its bounded settlement recovery.

The collector-status.json file includes hourly_shadow and
hourly_shadow_lamp. To inspect paired accuracy and Brier score against
locally stored, independently revalidated official finalized contract
results, run:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v39_journal
```

The audit reports advanced policies and V14-only fallbacks separately;
unresolved or invalid evidence does not count as a win or loss. Different
lead buckets can reference the same city-hour, so pair counts are not
independent observations. This is a prospective forecast journal,
not a certified live trading system. The frozen archive baseline retains
its existing eight-day validity limit. No trading, dashboard replacement,
historical downloads or training are enabled by this change.


## V40: conditional historical analogue predictor

The existing --offline --walkforward command also evaluates a pooled
nonparametric error distribution. For each common chronological fold,
donors come only from its protected training pool with labels available
by the original training cutoff. A fixed weighted distance over V26
standardized trend/disagreement, missingness, hour, horizon and city
features defines Gaussian kernel weights. Each city-hour has total
base weight one across its donor horizons. Normalized temperature
residuals are clipped to +/-6 and converted to a smooth empirical
survival probability at the requested strike. Low total kernel mass,
fewer than 12 effective weighted city-hours, or missing features
retain V30. There are no new dependencies beyond NumPy.

The challenger mixes that probability equally with V30. Each previously
scored group must have at least 24 usable validation forecasts and
improve validation Brier by at least 0.001, improve log loss, and
not reduce validation directional accuracy. Otherwise its test rows
remain V30. Sparse groups retain their existing V30 fallback. All
planned test rows remain in the comparison. The report includes
per-fold validation choices, applied pairs, full-cohort and city-hour
balanced metrics, and fixed earliest-qualification accuracy at 90%
confidence. The validation period is reused for multiple model choices;
the historical test windows have been examined repeatedly. The
comparison is exploratory, not independent live evidence.

No downloads, live collection, artifact replacement, production model
changes or orders are initiated. Run the same cached offline command
and inspect "V40 conditional historical analogue comparison".


## V41: regularized gradient-boosted residual challenger

The offline walk-forward command now independently evaluates V41 against
V30, retaining V40 results for comparison. V41 uses NumPy and up to 40
depth-one trees with fixed quantile split candidates, Huber-clipped
gradients, city-hour-balanced donor weights, minimum leaf weight eight,
L2 leaf regularization six and learning rate 0.12. Its inputs include
the existing pooled forecast-time features plus current temperature,
baseline uncertainty and unnormalized predicted tendency. It learns
standardized temperature residuals and estimates a conservative Gaussian
probability using a shrunk in-fit residual variance (not independently
calibrated). Training uses only protected, already available labels.

The same earlier validation gate and equal mixture with V30 as V40
apply, independently of the analogue model. Missing inputs, sparse
groups and rejected candidates retain V30. There is no hyperparameter
search over test labels. The report includes identical full-cohort
accuracy, Brier, log loss, city-hour-balanced metrics, per-fold group
choices and earliest qualifying single decisions. No new downloads,
dependencies, GPU training or changes to live predictions or trading.
The already examined historical windows are exploratory.


## V41.1: resumable offline research scoring

The offline walk-forward command now prints feature-cache status before
training begins, progress for each city/horizon score and each fold,
and separate V40/V41 challenger stages. Completed upstream scores are
saved atomically under `v19_archive_cache/score_cache_v41`. Each entry
is bound to the exact pair data, donor pool, chronological cutoffs,
scorer and upstream model source fingerprints, Python and NumPy
versions. Corrupt entries are recomputed. Interrupted groups are not
saved; already completed groups can be reused after restarting the
command. No fitting algorithm or validation gate is changed.

The first run after the update must populate the score cache; the
previous aggregate JSON report lacks sufficient intermediate rows to
seed it. Subsequent runs can reuse matching upstream scores, including
when adding independent challengers without changing those inputs.
Challenger fitting itself still runs. Runtime on Windows is not yet
benchmarked. If numerical-library thread contention is suspected,
run the offline command from a separate PowerShell with
OPENBLAS_NUM_THREADS, MKL_NUM_THREADS and OMP_NUM_THREADS set to 1
before starting Python. These environment settings are process-local
and not needed by the live application.


## V42: validation-selected V24/V30 decision agreement

The dedicated `--decision-only` option requires the existing frozen
feature cache and skips the separate legacy summary and V40/V41 fits.
It reconstructs the unchanged V30 coverage-complete chronological
forecast rows, using the resumable score cache. Validation rows now
retain both V24/V30 probabilities and original decision/label times,
so old score-cache entries are invalidated by the source fingerprint.

V42 is a selective directional decision policy, not a calibrated
probability model. It compares three fixed candidates on each fold's
earlier validation rows: V30-only at confidence >=0.90, confirmation
(V30 >=0.90, V24 >=0.80, same direction), and expansion (confirmation
or V30 >=0.85 and V24 >=0.90, same direction). The direction always
comes from V30. One earliest qualifying decision per city-hour is
counted, even if later strikes differ. Groups with fewer than 24
validation hours retain V30-only. A candidate must have at least 24
validation decisions, at least as many correct decisions, no more
incorrect decisions, and a strict improvement in one count; the
incumbent must also have at least 24 validation decisions. Selection
uses only labels available by the original selection cutoff. The
test comparison reports all city-hours including sparse fallbacks;
probabilities, calibration and the production predictor are unchanged.

Run from PowerShell:

```powershell
$env:OPENBLAS_NUM_THREADS = "1"
$env:MKL_NUM_THREADS = "1"
$env:OMP_NUM_THREADS = "1"
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v19_archive `
    --days 90 --end-utc 2026-11-28T02:00:00Z --decision-only `
    --output "data/weather/v42-historical.json"
```

The first run may still need to compute uncached V30 folds. The existing
research windows were already examined, and their assumed receipts do
not support independent live certification. No new historical downloads,
live collection or order changes are required.


## V43: fast residual model lab

`--model-lab` runs the same offline chronological V30 folds as
`--decision-only`, without the legacy summaries or V40/V41 fits.
The upstream scorer and fingerprinted dependencies are unchanged,
so existing V42 score-cache entries remain compatible in the same
Python/NumPy environment.

V43A fits temperature errors directly in Fahrenheit with raw
trend/disagreement features. V43B fits standardized errors and
estimates a shrunk residual variance conditional on horizon, forecast
disagreement and observation missingness. Both use the same protected
training donor pool, city-hour-balanced weights, ridge penalty eight,
three Huber iterations and clipped residuals. Uncertainty is estimated
from in-fit residuals, shrunk towards the incumbent uncertainty, not
independently calibrated. Conditional variance buckets need at least
12 weighted settlement equivalents, with a 32-equivalent prior.

Each candidate is mixed equally with V30 and independently gated on
at least 24 covered earlier validation rows, improved Brier by .001,
improved log loss and nondecreased directional accuracy. V43 selects
the passing candidate with the lowest validation Brier (then log loss,
then fixed model name); otherwise V30 remains. All test rows are kept.
The report compares V24, V30, V43A, V43B and V43 including full-cohort
metrics and earliest qualifying 90% decisions. The test data cannot
choose the candidate. The repeated historical windows are exploratory.

Run with the same cached date range and single-thread settings as V42:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v19_archive `
  --days 90 --end-utc 2026-11-28T02:00:00Z --model-lab `
  --output "data/weather/v43-historical.json"
```

No live collection, downloads, new dependencies or production changes.


## V44: causal recent-error adaptation

The existing --model-lab command also evaluates V44A and V44B,
using exponential half-lives of two and six hours respectively.
For each decision, only the preceding 12 hours of baseline
temperature errors in the same city, nominal horizon and calibration
configuration are eligible. Their settlement/index label timestamps
must be no later than the forecast decision. At least three prior
errors and one effective weight unit are required; two zero-bias
prior weight units shrink the estimate. Errors are clipped to +/-4 F
and bias to +/-3 F. The correction shifts the equivalent Gaussian
latent V30 probability by the estimated bias divided by baseline
sigma (bounded +/-2), then mixes equally with V30. This is a
heuristic latent-probability correction, not a refitted physical
temperature distribution or independently calibrated probability.

Unlike the fixed-fit V43 challengers, the V44 simulation updates its
error history during the test interval, using only preceding
outcomes whose cached checked_at times precede the new forecast.
The validation choice is frozen for the fold. Both candidates use
the prior validation gate (24 covered rows, Brier gain >= .001,
log loss improvement and nondecreased directional accuracy).
Rejected or unsupported groups retain V30. All planned test pairs
remain in the comparison. The V43 results are still reported,
and upstream score-cache fingerprints are unchanged.

Archive checked_at times are historical receipt assumptions rather
than verified real-time label delivery. Results are exploratory;
this is not live deployment, and neither new data nor orders are
required.


## V45: cross-horizon causal residual pooling

The existing --model-lab command also compares V45A (two-hour
half-life) and V45B (six-hour half-life). Unlike V44, prior baseline
errors at all five nominal horizons can contribute to the same
city and calibration configuration. Only labels received by the
decision cutoff and targets strictly before the current target
are eligible. Within each city-hour, errors are averaged using
weights 2^(-absolute horizon difference / 30 minutes), normalized
to one total event weight. This prevents repeated horizons from
amplifying the evidence. The existing 12-hour window, three
distinct-hour minimum, time decay, prior shrinkage, clipping and
latent probability correction are unchanged.

V45 uses the same validation gates and frozen selection as V44.
Rejected and sparse groups retain V30. All planned test rows remain
in the comparison. V43 and V44 are still reported. The cached upstream
scoring functions and fingerprinted dependencies are unchanged.
Historical receipt times remain assumed, and repeated evaluation
windows are exploratory. No live activation or new downloads.


## V46: constrained direct temperature ensemble

The existing --model-lab command additionally evaluates V46A and V46B.
The five temperature estimates are baseline mean, index persistence,
current index plus LAMP tendency, current index plus observed station
tendency, and the station physical mean. Missing observed tendency
uses the baseline mean; missing required inputs retain V30. A fixed
grid of 70 convex weight vectors (quarter-unit weights summing to one)
is scored by settlement-balanced Huber temperature loss with shrinkage
towards baseline. V46A fits a single pooled vector. V46B fits short
(5/15 minute) and longer (30/45/60 minute) horizon vectors with
shrinkage towards the pooled fit and a minimum of 48 distinct city-hours.
The residual scale is shrunk toward baseline uncertainty using in-fit
errors, not independent calibration. The resulting Gaussian contract
probability is blended equally with V30 and subjected to the same
earlier validation gate as V43. Unsupported groups retain V30; all
planned test rows remain included. No upstream scoring fingerprints
are changed. No live activation or additional data collection. These
repeated archive windows remain exploratory and cannot establish
prospective accuracy.


## V47: robust causal index trajectory

The existing --model-lab command also compares V47A (30-minute
observation window) and V47B (60-minute window). Both recover cached
index anchors across nominal horizons, using the original index event
time and the historical forecast as-of time as an upper bound on
availability. They use only same-city, same-configuration observations
available at the decision, reject anchors older than 20 minutes at
their source decision, ignore conflicting prior values and require
two distinct earlier observations at least eight minutes before the
current anchor. Duplicate horizons cannot increase point count.
The median anchor-to-prior slope is clipped to +/-5 F/hour and
extrapolated with a one-hour exponential damping timescale. Baseline
sigma is retained. The resulting Gaussian probability is blended
equally with V30 and validated by the existing V43 gate; otherwise
V30 is retained. No labels are used to fit the fixed estimator.
The archive only includes matched replay rows, not a complete
as-received observation stream, and the underlying historical receipt
assumptions remain unverified. This is an alternative estimator of
existing index information, not a new independent meteorological feed.
The same repeatedly examined test windows are exploratory. No
new downloads, live activation or orders.


## V48: constituent-station spatial structure

The existing --model-lab command additionally compares V48A, V48B and
a validation-selected V48. Cached V19 station_predictions_f retains
individual station forecasts, not raw contemporaneous observations.
V48A adds unweighted spatial spread, range, asymmetry, difference
between arithmetic station mean and the physical city forecast,
observed station weight and anchor adjustment to V43A features.
V48B also learns centered station contrasts within the exact city,
configuration and station membership; at least 32 distinct historical
city-hours are required for each contrast block. Unknown configurations
or station membership abstain for V48B. These are statistical features,
not replacements for published station calibration weights.

Both fit robust Fahrenheit residuals on the protected donor pool with
one total weight per city-hour, three Huber iterations, ridge penalty
12 (24 for station-specific contrasts), and shrunk in-fit residual
scale. At least 48 unique donor city-hours are required. The existing
validation-only selection and full-cohort comparison remain unchanged,
including V30 fallback and the 90% earliest-qualification audit.
No new downloads or live activation. The repeatedly inspected test
windows are exploratory; actual station features may not improve
accuracy and require independent validation before production use.


## V49: paired diagnostic audit (not a new forecasting model)

The existing --model-lab command now includes a paired analysis of V24,
V30, V43A, V44 and V48 on exactly the same scored rows. It joins the
source row by city, target and horizon and rejects mismatched incumbent
probabilities, labels or cohort membership. Directional rescues and
harms count forecast pairs, not independent city-hours. The 90% mistake
list uses the original earliest-qualification policy, allowing different
strikes at different horizons. City/horizon error counts, Brier scores,
and paired differences are retained in the JSON.

The balanced Brier difference is candidate minus V30; negative favors
the candidate. Its descriptive interval uses 2,000 seeded bootstrap
resamples of whole UTC dates, jointly across cities, with equal weight
per city-hour within the resample. Fewer than eight observed dates
produces no interval. This does not account for multi-day dependence,
the small number of observed dates, repeated model development on these
windows or multiple comparisons. It is not an independent confidence
interval for prospective improvement, a promotion gate, or a trading
decision. Do not tune specifically to the identified historical mistakes.
No model, upstream score-cache fingerprint, data collection or order
behavior changes.


## V50: validation-fitted probability calibration

The existing --model-lab command also evaluates V50A (pooled
calibration) and V50 (short/long horizon calibration shrunk toward
the pooled fit). A fixed 45-candidate grid of logit slopes, offsets
and symmetric probability floors is scored on the earlier V30
validation forecasts with labels known by the selection cutoff.
Each city-hour receives total weight one. The grid includes the
identity transformation; that transformation preserves exact
incumbent probabilities. A fit requires 48 distinct city-hours.
The objective is log loss plus a quadratic parameter penalty
(8 pooled, 24 horizon-band), subject to improved Brier score and
nondecreased directional accuracy relative to the prior. The
horizon bands are 5/15 and 30/45/60 minutes. Sparse bands retain
the pooled fit. Parameters are frozen before test predictions.

This calibrator is fitted using the same earlier validation rows
used for upstream model selection, not a separately reserved
calibration dataset. The validation scores are therefore not
independent evidence. The complete subsequent chronological test
cohort is scored unchanged, including sparse incumbent fallbacks.
The original 90% earliest-qualification audit reports accuracy and
coverage, so a reduction in errors caused by abstaining is visible.
The calibration is general rather than tuned to particular Miami
errors. Repeated historical tests remain exploratory. No upstream
score-cache fingerprint, live prediction or order behavior changes.


## V51: chronological confidence-policy comparison

The existing --model-lab command evaluates a research-only decision
policy independently of V50's full-validation calibration. The first
60% of distinct validation target timestamps supply calibration rows,
excluding labels unavailable before the first later validation
decision. The remaining timestamps supply policy-selection rows.
The upstream V30 forecasts still come from the existing model
selection process, which uses the whole original validation interval;
this split does not make those forecasts independently out-of-sample
within validation.

The eight fixed challenger policies combine global or horizon-specific
calibration with confidence thresholds 90%, 92.5%, 95% and 97.5%.
Selection requires at least 48 earlier calibration city-hours and
16 incumbent qualifying decisions in the later selection portion.
The candidate must have at least as many correct decisions and no
more incorrect decisions than V30 at 90%, with a strict improvement
in at least one count. Ties prefer more correct decisions, then fewer
mistakes, then fixed candidate order. Otherwise V30 at 90% remains.
Calibration and policy selection are frozen before the subsequent
test interval; one earliest qualifying decision per city-hour is
counted. Coverage and correctness use the full planned test cohort.

This is not a new temperature predictor, profitability test, or
formal guarantee of future error rates. Small selection samples,
historical receipt assumptions, upstream selection overlap and repeated
test-window examination limit inference. The cache fingerprint and
live forecast/trading behavior are unchanged.


## V52: pooled residual and calibration stack

The existing --model-lab command additionally compares V52A and V52.
A V43A raw Fahrenheit residual model is fitted only on the existing
protected donor pool. On the first 60% of distinct validation target
timestamps (with labels available before the first later decision),
V52A chooses a single pooled blend weight from zero, .25 and .5 for
the raw residual model, using V30 for the remaining weight. At least
48 supported city-hours are required. A nonzero blend must improve
settlement-balanced Brier by .001, improve log loss and not decrease
settlement-balanced directional accuracy relative to V30. Missing
residual features fall back to V30 before calibration.

The remaining validation timestamps fit the unchanged V50 calibration
routine on the selected blended probabilities. The blend weight and
calibration parameters are frozen before test forecasts. The report
includes both the uncalibrated blend (V52A) and the calibrated stack
(V52), with all planned forecast pairs and the original earliest
90% qualification comparison. If evidence is sparse, the individual
stages retain their identity transformations.

Upstream V30 selection still uses the original full validation interval;
the split is not an independent upstream validation dataset. The same
historical test windows have been examined many times. Results are
exploratory and cannot establish prospective accuracy or profitability.
No upstream score-cache fingerprints or live model/order behavior
change. No additional data collection or dependencies are required.


## V53: frozen calibration comparison on existing shadow snapshots

V52's residual blend was zero in all three historical folds. V53
fixes the last fold's calibration (short: slope 1, offset -0.25,
floor 0; long: slope 1, offset -0.25, floor .01) as a single
challenger. It is not a reproduction of all three V52 folds.
The parameters are chosen from already examined historical evidence;
do not tune them using this forward comparison.

The fixed prospective start is 2026-11-29 09:00 UTC. Snapshots with
as-of times from the historical archive end (2026-11-28 02:00 UTC)
to this start appear only in a separate pre_freeze diagnostic.
The prospective section uses snapshots whose forecast as-of times
are at or after the fixed start; both sections require actual V39
capture and snapshot digest checks. The comparison is a deterministic
transformation of immutable saved shadow probabilities, not a newly
captured live V53 prediction. The V30 column denotes the journal's
shadow pipeline, including its V14 fallbacks; it is not the production
weather forecast. Each policy/baseline artifact hash pair is scored
separately, with one earliest captured qualifying decision per
city-hour per model and artifact pair. Missing or invalid result
evidence is unresolved and is never replaced with a later decision.
Accuracy is null when a qualified decision is unresolved; verified-only
accuracy and pair Brier scores are descriptive.

Run the read-only audit without contacting external services:

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v53_frozen
```

The current local journal may be absent, sparse, unresolved or stop
receiving snapshots when its existing artifacts expire. No collector,
forecast, order, or artifact-refresh behavior changes. This audit
cannot establish profitability or certify a live model. Prospective
evidence requires future snapshots from the existing capture pipeline;
the historical 98.71% is not a promised forward accuracy.


## V54: full minute-index state-space experiment

V14 already uses fast and slow index slopes; V47 reconstructed sparse
trajectories from matched forecast rows. V54 instead reads the original
cached minute index responses and calibration timelines verified against
the existing feature-cache source manifests. It uses only normal
same-configuration observations available by the archived forecast
cutoff under the existing assumed ten-minute publication delay.
The last observation must match the replay row's exact anchor timestamp
and temperature. Windows are capped at 90 minutes, require at least
15 distinct observations spanning 20 minutes, and reject gaps over
ten minutes. Missing, conflicting or invalid source caches are reported.

Two fixed local-linear Kalman filter variants estimate level, tendency
and covariance using actual observation spacing (acceleration process
intensity 2 or 8). The last observed temperature anchors a damped
trend projection. A heuristic predictive variance includes propagated
state covariance, recent innovation variance, acceleration uncertainty,
and half the baseline variance as a minimum. Neither the process
parameters nor observation noise are claimed empirically calibrated.
The existing V43 validation gate determines whether a 50/50 blend with
V30 is accepted for a city/horizon. Unsupported groups retain V30.
The full chronological cohort and existing score fingerprints remain
unchanged. Raw-source loading is opt-in and uses no network requests.

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v19_archive `
  --days 90 `
  --end-utc 2026-11-28T02:00:00Z `
  --model-lab --state-space `
  --output "data/weather/v54-historical.json"
```

The default index cache is data/weather/historical_archive_cache_v14;
override --index-cache-dir for a different original cache location.
Historical receipt assumptions are unverified and the source dates
have been repeatedly examined. The new estimator is not independent
meteorological information. No production forecast or trading changes.


## V55: atmospheric observations

V55 is a separate opt-in experiment with genuinely new historical
meteorological inputs. It uses IEM ASOS/METAR records from the
constituent airports identified in the cached station forecasts.
The requested fields are temperature, dew point, wind direction,
wind speed, sea-level pressure and four sky-cover layers. Only
the matched replay dates (plus a four-hour lookback rounded to
UTC dates) are requested in bounded 14-day chunks. The first run
requires explicit --fetch-atmosphere authorization to retrieve missing
chunks; subsequent runs may omit that flag and use the new local
cache exclusively. A missing or failed chunk stops the atmospheric
experiment. Standard --model-lab remains offline.

The model uses the latest complete temperature/dew point/wind
report whose event plus assumed ten-minute receipt delay precedes
the forecast cutoff, subject to a 90-minute freshness limit.
It requires two stations and at least half of the forecast station
membership. It summarizes dew-point depression, wind-from components,
wind speed, approximate maximum-layer sky cover, pressure and
one-to-three-hour pressure tendency, with missing-value indicators
and lead/city/time interactions. The summaries are unweighted;
they are not the official index aggregation formula, nor a physical
estimate of horizontal temperature advection. No location gradient,
radiation or precipitation feature is yet included.

V55 fits a robust ridge residual correction to the earlier donor
pool (48 unique city-hours minimum, equal total weight per city-hour,
three Huber iterations, penalty 16). The distribution uses a shrunk
in-fit residual scale. The existing validation-only group gate
accepts a 50/50 blend with V30 only where earlier Brier, log loss
and directional accuracy support it. The full planned test cohort
includes V30 fallbacks. Source manifests, per-station record counts,
training evidence, selected groups and results are in the JSON.

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v19_archive `
  --days 90 --end-utc 2026-11-28T02:00:00Z `
  --model-lab --atmosphere --fetch-atmosphere `
  --output "data/weather/v55-historical.json"
```

Historical receipt delays are assumed, not verified; source availability
and accuracy improvement require an actual replay. Repeated test dates
remain exploratory. No production model or trading changes.


## V56: dense archived index temperature learning

The existing --model-lab --state-space command additionally evaluates
V56. Unlike V54's fixed extrapolator, V56 trains directly on exact
quarter-hour archived index observations with five nominal forecast
horizons. It uses the manifest-checked V54 history, requiring normal
same-configuration points, forecast-time availability under the
historical receipt assumption, an exact current anchor, and sufficient
history without large gaps. Each target must have become available by
the fold's training cutoff. No contract threshold or contract outcome
is needed for training. The supervised label is future index minus
current index temperature. Four overlapping target times per hour and
five lead times are weighted jointly to total one per city-hour;
these clusters are not independent samples or market settlements.

Features include 5/15/30/60-minute slopes, slope disagreement,
recent range, current temperature, actual lead from the index anchor,
and city-specific diurnal interactions. A fixed robust ridge model
(penalty 16, three Huber iterations) estimates temperature change.
At least 48 city-hour clusters are required. Per-horizon residual
variance is estimated in-fit with shrinkage to a fixed prior. This
is not independently calibrated predictive uncertainty.

The earlier validation gate selects a 50/50 probability blend with
V30 per city/horizon, with the full matched contract test cohort
and V30 fallback preserved. V56 prints the actual dense training
sample and city-hour counts; the loaded minute count is not itself
the training sample count. No new network requests, data collection,
or dependencies. Existing score cache fingerprints remain unchanged.
Historical receipt delays are assumed and repeated test dates remain
exploratory. No live prediction or trading changes.


## V57: dense nonlinear atmospheric interactions

Combining --model-lab --state-space --atmosphere activates V57.
It uses the existing minute-index and V55 atmospheric caches, without
requiring additional downloads. The V56 dense label sampler, cutoff,
cluster weights and horizon-specific residual variance are reused.
The station membership is inferred from the earliest available matched
forecast for each city/configuration, never before its as-of time.
A conflicting later membership invalidates the configuration from
that time onward. Predictions require matching station membership
and sufficiently fresh atmospheric observations. This is conservative
reconstruction from matched forecast rows, not independently recorded
historical membership publication.

The feature basis combines V56 index trends and ten V55 atmospheric
features with fixed squared terms and bounded trend/weather and
diurnal/weather interactions. Robust ridge (penalty 48) estimates
the temperature change. The model is nonlinear in its inputs but
linear in its fitted coefficients; no neural network or physical
simulation is claimed. Training examples must have labels available
before the training cutoff. Existing earlier validation gates select
a 50/50 blend with V30 per city/horizon; missing support retains V30.
All matched test forecasts remain in the comparison.

```powershell
& .\.venv\Scripts\python.exe -m kalshi_edge.weather.hourly_v19_archive `
  --days 90 --end-utc 2026-11-28T02:00:00Z `
  --model-lab --state-space --atmosphere `
  --output "data/weather/v57-historical.json"
```

No new dependencies or live behavior changes. Historical receipt
times remain assumed, dense samples are correlated, and the repeated
test dates are exploratory rather than independent evidence.

### Expanded training history (existing V54/V56/V57)

Use the same frozen market-pair cache and end time as the original V57 comparison. Add
`--expand-history` to the existing model-lab/state-space invocation. This uses all
available, manifest-verified minute-index windows in the requested date range rather
than starting shortly before the first matched market. The original invocation
without this flag remains available for reproduction.

For V57, `--atmosphere --fetch-atmosphere` explicitly allows the missing IEM archive
chunks over the wider date range to be fetched; subsequent identical runs can omit
`--fetch-atmosphere`. Membership is obtained from the digest-checked archived official
calibration timeline and must be effective at target time and published by forecast
time. A prediction with inconsistent station membership still falls back to V30.
The existing chronological training and validation cutoffs and frozen market cohort
are unchanged.

The JSON `v29_walkforward.v54_source.coverage` reports actual observed and normal
minute counts, expected minutes, days with observations, and first/last events by
city. Empty historical intervals are not filled or fabricated. Index source failures
abort expanded replay. The existing archive may not contain the entire requested
90 days. Original publication/receipt times remain unverified; this is exploratory
research, not live certification or a change to execution.
