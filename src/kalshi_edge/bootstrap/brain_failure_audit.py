"""Read-only, development-only audit of immutable eight-minute BTC forecasts."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal
import json
import math
from pathlib import Path

NS = 10**9


@dataclass(frozen=True)
class Row:
    ticker: str
    p: float
    y: int
    call: str
    risk: float | None
    midpoint: float | None
    cost: Decimal | None


def collect(finals, cutoff, windows, load, fee):
    """Consume already-policy-eligible finals; never request reserved settlements."""
    if not windows:
        raise ValueError('protected holdout manifest required')
    rows, counts, seen = [], Counter(), set()
    for f in finals:
        close = f.scheduled_ts_ns + f.checkpoint_seconds * NS
        if any(w['first_close_ns'] <= close <= w['last_close_ns'] for w in windows):
            counts['reserved'] += 1
            continue
        if f.prediction_ts_ns >= cutoff or close >= cutoff:
            counts['outside_cutoff'] += 1
            continue
        if f.market_ticker in seen:
            raise ValueError('duplicate eligible market')
        seen.add(f.market_ticker)
        p = f.p_yes
        if not isinstance(p, (int, float)) or not 0 <= p <= 1 or f.forecast not in {'ABOVE','BELOW','SKIP'}:
            counts['invalid_forecast'] += 1
            continue
        try:
            s = load(f)
        except (OSError, ValueError):
            counts['invalid_settlement'] += 1
            continue
        if s is None:
            counts['missing_settlement'] += 1
            continue
        if not close < s.fetched_ts_ns < cutoff or s.result not in {'yes','no'}:
            counts['late_or_invalid_receipt'] += 1
            continue
        bid, ask = f.kalshi_yes_bid, f.kalshi_yes_ask
        midpoint = cost = None
        if bid is not None and ask is not None and 0 < bid <= ask < 1:
            midpoint = (Decimal(str(bid)) + Decimal(str(ask))) / 2
            if f.forecast != 'SKIP':
                above = f.forecast == 'ABOVE'
                price = Decimal(str(ask)) if above else 1 - Decimal(str(bid))
                total = price + fee(price, Decimal(1))
                prob = Decimal(str(p)) if above else 1 - Decimal(str(p))
                if prob > total:
                    cost = total
        risk = f.coin_flip_risk_z
        if risk is not None and (not math.isfinite(risk) or risk < 0):
            risk = None
        rows.append(Row(f.market_ticker, float(p), int(s.result == 'yes'), f.forecast,
                        risk, float(midpoint) if midpoint is not None else None, cost))
        counts['included'] += 1
    return rows, dict(counts)


def _direction(p):
    return 'ABOVE' if p > .5 else 'BELOW' if p < .5 else 'NEUTRAL'


def _confidence(p):
    c = max(Decimal(str(p)), 1 - Decimal(str(p)))
    return '50-60%' if c < Decimal('.60') else '60-69%' if c < Decimal('.69') else '69-80%' if c < Decimal('.80') else '80-90%' if c < Decimal('.90') else '90-100%'


def _risk(z):
    return 'missing' if z is None else '0-0.20' if z <= .20 else '0.20-1' if z < 1 else '1+'


def _agreement(row):
    if row.midpoint is None:
        return 'missing'
    a, b = _direction(row.p), _direction(row.midpoint)
    return 'neutral' if 'NEUTRAL' in (a,b) else 'same' if a == b else 'opposite'


def _summary(rows):
    n = len(rows)
    directions = [r for r in rows if _direction(r.p) != 'NEUTRAL']
    qualified = [r for r in rows if r.call != 'SKIP']
    actual = lambda r: 'ABOVE' if r.y else 'BELOW'
    wrong = sum(_direction(r.p) != actual(r) for r in directions)
    gate_wrong = sum(r.call != actual(r) for r in qualified)
    entries = [r for r in qualified if r.cost is not None]
    net = sum((Decimal(int(r.call == actual(r))) - r.cost for r in entries), Decimal(0))
    return dict(markets=n, directional_calls=len(directions), directional_wrong=wrong,
                directional_accuracy=1-wrong/len(directions) if directions else None,
                brier=math.fsum((r.p-r.y)**2 for r in rows)/n if n else None,
                qualified=len(qualified), qualified_wrong=gate_wrong,
                qualified_accuracy=1-gate_wrong/len(qualified) if qualified else None,
                coverage=len(qualified)/n if n else None,
                quote_scenario=dict(valid_quotes=sum(r.midpoint is not None for r in rows),
                                    entries=len(entries), net_dollars=float(net)))


def audit(rows):
    rows = sorted(rows, key=lambda r:r.ticker)
    groups = {axis:defaultdict(list) for axis in ('confidence','direction','risk','quote_agreement','issued_call')}
    for r in rows:
        for axis, key in zip(groups, (_confidence(r.p),_direction(r.p),_risk(r.risk),_agreement(r),r.call)):
            groups[axis][key].append(r)
    return dict(overall=_summary(rows), slices={axis:{k:_summary(v) for k,v in sorted(g.items())} for axis,g in groups.items()})


def run(root: Path, artifact: Path):
    from .confidence_harness_480 import _artifact_path, _eligible_finals, _load
    from .final_history import _load_saved_settlement
    from .protected_holdout import load_windows
    from ..trading.risk import taker_fee_reserve
    frozen = _load(_artifact_path(root, artifact))
    cutoff = frozen['development']['first_validation_checkpoint_ns']
    windows = load_windows(root)
    if not windows:
        raise ValueError('protected holdout manifest required')
    finals = _eligible_finals(root, frozen['model_hash'], frozen['fusion_hash'])
    rows, counts = collect(finals, cutoff, windows, lambda f:_load_saved_settlement(root,f), taker_fee_reserve)
    if load_windows(root) != windows:
        raise ValueError('holdout manifests changed during audit; retry')
    return dict(status='HISTORICAL_DEVELOPMENT' if rows else 'NO_ELIGIBLE_HISTORY',
                artifact_sha256=frozen['sha256'], model_hash=frozen['model_hash'], fusion_hash=frozen['fusion_hash'],
                exclusive_cutoff_ns=cutoff, protected_windows=len(windows), eligible_finals=len(finals), counts=counts,
                caveat='Descriptive associations, not causes; quote scenario assumes one contract at checkpoint ask plus estimated fee reserve, held to settlement; fills and depth unverified.',
                **audit(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--artifact', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.root, args.artifact), indent=2, allow_nan=False))


if __name__ == '__main__':
    main()
