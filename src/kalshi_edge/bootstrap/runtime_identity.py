"""Frozen-on-start build identity for the unified local dashboard.

A newly started launcher must not silently reuse a previously started
server that still contains the old paper scalp UI or 480-second gate.

This is diagnostic source-version identity, NOT a security attestation.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Iterable


# These modules contain the loaded unified server, browser UI and paper
# trading entry/exit paths. The source digest works in editable installs and
# installed packages, including local changes without a new git commit.
_DASHBOARD_FILES = (
    "bootstrap/final_history.py",
    "bootstrap/current_history.py",
    "bootstrap/live.py",
    "bootstrap/event_chart.py",
    "bootstrap/round_price_ui.py",
    "bootstrap/dashboard_ui.py",
    "bootstrap/arctic_theme.py",
    "bootstrap/workspace_ui.py",
    "bootstrap/pbr_theme.py",
    "bootstrap/pbr_assets/scene.js",
    "bootstrap/pbr_assets/three.core.min.js",
    "bootstrap/pbr_assets/three.module.min.js",
    "bootstrap/pbr_assets/Reflector.js",
    "bootstrap/pbr_assets/LICENSE",
    "bootstrap/site_pages.py",
    "bootstrap/cheap_reversal.py",
    "bootstrap/cheap_reversal_model.py",
    "bootstrap/cheap_reversal_ui.py",
    "bootstrap/live_dashboard.py",
    "bootstrap/polymarket_us.py",
    "bootstrap/polymarket_forecast.py",
    "bootstrap/polymarket_ui.py",
    "bootstrap/polymarket_credentials.py",
    "bootstrap/polymarket_trade.py",
    "bootstrap/btc_quote_momentum.py",
    "bootstrap/joint_momentum.py",
    "bootstrap/joint_momentum_v2.py",
    "bootstrap/strat_ui.py",
    "bootstrap/strat_value_ui.py",
    "trading/strat_value_policy.py",
    "trading/strat_value.py",
    "trading/strat_policy.py",
    "trading/strat_paper.py",
    "trading/strat_tape.py",
    "trading/strat_replay.py",
    "trading/strat_evidence.py",
    "bootstrap/scalp_paper_ui.py",
    "trading/paper_scalper.py",
    "trading/scalp_policy.py",
)


def source_build_id(paths: Iterable[Path]) -> str:
    """Fingerprint actual source bytes, including path identity and order."""
    h = sha256()
    for path in paths:
        path = Path(path)
        h.update(path.name.encode("utf-8"))
        h.update(b"\x00")
        h.update(path.read_bytes())
        h.update(b"\x00")
    return h.hexdigest()[:16]


def dashboard_build_id() -> str:
    """Compute the local dashboard source build at process startup."""
    package_root = Path(__file__).resolve().parent.parent
    return source_build_id(package_root / file for file in _DASHBOARD_FILES)
