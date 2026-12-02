# BTC15M V19: derivatives positioning and reference-price intelligence

V18's futures-price/flow model showed a small, inconclusive development improvement. V19 adds different derivatives signals and isolates their incremental value against that exact V18-style futures feature control.

## Data

Reuse V18's previously verified BTCUSDT spot and USD-M perpetual 1m candle cache in offline mode. Fetch USD-M BTCUSDT daily metrics and monthly markPriceKlines, indexPriceKlines, premiumIndexKlines (1m), and fundingRate archives; missing monthly reference candles fall back to daily archives. Funding archives are monthly only. The first run requests historical data needed for the original 31,157 consumed markets. The V19 cache is independent: research/480_xgb_v19/archives. Four workers for daily metrics, a global minimum 0.25-second request-start interval, 20-second network timeout, at most 1,200 requests and 192 MiB per invocation, 16 MiB ZIP/32 MiB CSV limit. Exact member identity, checksum, symbol, timestamp, schema and finite-value validation. Cache files are rechecked on every run. Missing archive HTTP 404s are recorded; other HTTP, schema or integrity errors stop execution. No API key or trading access. Actual archive coverage must be verified by the local run.

Sources:
- https://github.com/binance/binance-public-data
- https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Mark-Price-Kline-Candlestick-Data
- https://github.com/binance/binance-public-data/issues/491
- https://github.com/binance/binance-public-data/issues/509

## Timing safeguards

Public issue #491 reports a five-minute create_time convention shift on June 25, 2026; a later comment reports another change November 16. Issue #509 requests historical unit/timing clarification. These are reported observations, not official confirmation of the entire archive semantics. To avoid assuming a stable convention, require six minutes after every raw metrics timestamp before it can enter the model, and repeat with eleven minutes. Drop conflicting duplicate timestamp rows rather than guessing which observation is correct; exact identical duplicates can be deduplicated. Latest eligible positioning record cannot be more than 15 minutes stale relative to the lagged eligibility boundary. Use finite positive metrics only; missing values have explicit availability flags. Changes require prior as-of records no more than two seconds earlier than the intended lagged timestamp. No interpolation. Timestamp margin is an assumption, not evidence of actual publication or receipt; no claim of certified live causality. Reference candles use explicit completion plus one second; realized funding uses timestamp plus one minute and no more than 24h staleness. Premium index supports negative values. Funding is the last realized funding rate, not a future funding prediction.

Positioning: 62 features from six metric fields (open interest quantity/value, top trader account and position ratios, all account ratio, taker buy/sell volume ratio), log levels, 5/15/30/60-minute log changes, availability and age. Reference: 80 features from five 1/5/15/30/60-minute windows, exact aligned mark/index basis, returns, premium index and coverage, plus four realized funding fields. Total full candidate uses original 72 + V18 futures 54 + 62 positioning + 84 reference = 272 expected features. No liquidation or independent exchange data.

## Evaluation

Compare snapshot, V18 futures, futures + positioning, futures + reference/funding, full, delayed full, and full logistic. Earlier tuning selects candidate; independent sigmoid calibration and gate selection. Three chronological development folds, final refit, same reserved markets against actual promoted incumbent base bundle and frozen V5, and after-incumbent-calibration subset. All variants retain every market. Abort if either development or reserved cohort has less than 90% of markets with available open-interest quantity or any paired mark/index minute within the 15-minute window. Report each source's availability and archive digests; missing funding or premium records are masked rather than invented. The source coverage screen is not a complete-window coverage requirement. No saved live receipt-time evidence, no protected lockbox consumption, no promotion, no production edits. Reused historical cohorts are exploratory.

## Run

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v19.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v19 --device cuda --threads 4
```

Use --root from a detached worktree. --offline prohibits new V19 downloads. XGBoost trains on CUDA and uses CPU inference; all parsing and logistic fitting are CPU-side. No additional dependencies.

## Archive normalization fix

A local run passed six tests but stopped in parse_metrics on a verified daily archive after 125 successful days. The original error combined empty and non-increasing timestamps, without identifying the filename. Normalize validated rows by stable timestamp sort; preserve every duplicate until the global conflict audit, including cross-day duplicates. Header-only files contribute zero observations and are reported separately. Conflicting timestamp groups are removed; identical groups are deduplicated. Schema, symbol, date, checksum and the six/eleven-minute availability assumptions remain unchanged. Parser errors now name the exact archive. The existing 90% coverage screen still applies. Regression tests cover within-file disorder/conflicts and header-only input. Previously verified cache entries are reused.
