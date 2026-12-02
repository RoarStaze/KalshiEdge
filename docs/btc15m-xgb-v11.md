# BTC15M V11 temporal sequence research

V10 improved official-target distribution forecasts, but did not outperform the incumbent. V11 tests whether ordered observations contain incremental predictive information.

## Run

PyTorch is an optional research-only dependency, not a production startup dependency. In the existing research venv, check `python -c "import torch; print(torch.__version__, torch.cuda.is_available())"`. If unavailable, use https://pytorch.org/get-started/locally/ to select Windows/Pip and CPU or a driver-compatible CUDA build. CPU installation: `python -m pip install torch --index-url https://download.pytorch.org/whl/cpu`.

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_xgb_v11.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.xgb_v11 --device auto --threads 4
```

Optional --root, --epochs (15), --batch-size (256), --device (auto/cpu/cuda). Auto selects CUDA only if PyTorch reports it available; explicit cuda fails closed if unsupported. XGBoost controls still use CPU. CPU neural test is included in separate CI workflow with optional PyTorch installed. GPU reproducibility can differ from CPU and across drivers.

## Data

Seven ordered snapshots per market (840, 780, 720, 660, 600, 540, 480 seconds remaining). No post-480 observations. Verify the exact frozen V5 dataset hash and feature schema, only already-consumed historical groups, original development prefix, strictly increasing market timestamps, identity/label/date consistency, same implied close, unique checkpoints, and per-row source-timestamp leakage audit. Refuse missing sequences rather than silently dropping markets or fabricating rows. Read one checkpoint at a time to limit peak memory. Normalize from fitting rows only, clip standardized inputs at eight standard deviations.

## Models and evaluation

* Binary XGBoost: last checkpoint only; fixed V5 hyperparameters.
* Flattened XGBoost: same hyperparameters with all seven checkpoints.
* Snapshot GRU: repeat the last checkpoint seven times, matched architecture and parameter count to the full GRU.
* GRU: ordered seven-checkpoint sequence.
* TCN: two causal dilated residual convolutions.
* Attention: four-head causal self-attention with learned positional embedding.

Neural models have width 32, dropout 0.1, AdamW learning rate 0.001, weight decay 0.01, gradient clipping 1, fixed seed, and early stopping after four epochs without earlier tuning Brier improvement. Train in batches; tune on the earlier tuning window, then sigmoid-calibrate on separate calibration data and choose gates on a separate gate window. Use the same three expanding historical folds and final split as V8. Report actual device, best epoch, parameter count, accuracy, Brier, log loss, ECE, matched coverage, frozen gates, and descriptive paired block intervals. Direct GRU vs same-capacity snapshot GRU comparison isolates history availability, not necessarily temporal order; flattened XGB measures whether generic extra observations suffice. No claim that seven one-minute snapshots are tick-level data.

Compare final candidates against the actual promoted base bundle and frozen V5 on the reserved historical tail, with after-incumbent-calibration subset. Existing saved live evidence provides the final 480s checkpoint only, so full-sequence saved-live replay is explicitly unavailable. No new downloads for historical training, no prospective wait, no live model change, no order placement, no protected lockbox consumption or promotion. Historical cohorts have been reused; independent superiority is not established.
