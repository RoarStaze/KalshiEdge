# Momentum M1/M2 — read-only streaming evidence

- Reuse the existing authenticated KXBTC15M WebSocket and its strict sequence validation.
- Capture active-market metadata, full order-book snapshot/delta fields, public trades and normalized BRTI observations after protocol validation; record local receipt time separately from exchange time.
- Store connection segment IDs and monotonically increasing per-segment record numbers. A missing number or missing terminal record means incomplete evidence; never reconstruct through a gap.
- Bounded asynchronous writer queue; no disk I/O on the market-data callback. Queue overflow or disk failure is visible in logs and disables the recorder for the rest of the process. No account data, credentials, orders or changes to the incumbent model.
- Regression coverage: payload allowlist, full depth, receipt-time provenance, segment boundary, overflow/failure isolation.
- Future M3: reconstruct books per complete segment, derive queue imbalance and aggressive flow, then build multi-horizon causal datasets. Keep current momentum card as baseline until independently validated.
