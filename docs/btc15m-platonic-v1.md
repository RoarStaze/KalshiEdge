# BTC15M Platonic Engine V1

Source inspiration: Stanford Hazy Research, [Plato's Key](https://hazyresearch.stanford.edu/blog/2026-11-25-platos-key).
This is an adaptation to numerical financial feature encoders, not a reproduction of the LLM factual recall experiment.

## Run

From the repository root with the existing research-enabled virtual environment:

```powershell
& .\.venv\Scripts\python.exe -m pytest -q tests/test_btc15m_platonic.py
& .\.venv\Scripts\python.exe -m kalshi_edge.bootstrap.platonic
```

Optional `--root` points to a verified bootstrap data directory. Default is the existing BootstrapSettings location. No network calls, new archive downloads, bundle writes, live forecasting changes, or order submission. CPU-only scikit-learn MLPs avoid new dependencies. Existing research dependencies are required.

## Predeclared comparison

- One row per market at 480 seconds remaining, in a hash-verified historical development subset (exclude all groups newer than the latest consumed lockbox, when present, plus the trailing 20% of historical groups). A fresh promotion lockbox is not required. The 480s setting is an experimental checkpoint, not a change to the production checkpoint.
- Three expanding chronological folds; each separates encoder fitting, alignment and fusion fitting, probability calibration, and validation with four-market embargoes.
- Independently trained momentum, volatility and Kalshi-market MLPs; shared 16-dimensional hidden width.
- Closed-form scaled orthogonal Procrustes from matched fusion-window activations, applied to later unseen activations.
- Same held-out validation cases for full-feature MLP, conventional probability ensemble, raw latent mean, aligned latent mean, raw latent concatenation, and frozen-recipient hidden-state swaps.
- All candidates receive equivalent later logistic probability calibration. Report accuracy, Brier, log loss, ECE, coverage, and accuracy at the 69% confidence threshold.

A smaller Brier and log loss for aligned mean versus raw mean is initial evidence, not proof of deployable improvement. Concatenation can retain information that alignment and mean pooling lose. Fold dependence and repeated development tuning preclude treating this as independent final evidence. No dedicated coinflip classifier: confidence under 69% means abstention, not proof of a fair coin. This does not compare the deployed incumbent, measure executable P&L, or read/consume the protected lockbox. It cannot promote a model. The next stage requires a frozen protocol, paired incumbent predictions on the exact same markets, uncertainty estimates, genuinely untouched evaluation, and executable costs before any deployment decision.
