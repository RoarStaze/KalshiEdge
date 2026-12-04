"""Research-only incumbent-anchored residual probability benchmark."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import json
import math
from pathlib import Path

import numpy as np
from scipy.optimize import minimize, minimize_scalar
from scipy.special import expit, logit
from xgboost import XGBClassifier

NS = 10**9
EMBARGO = 1800*NS


@dataclass(frozen=True)
class Row:
    ts: int
    receipt: int
    bid: float
    ask: float
    incumbent: float
    risk: float | None
    y: int
    ticker: str


def collect(finals, cutoff, windows, load):
    if not windows:
        raise ValueError('protected holdout manifest required')
    rows, counts, seen = [], Counter(), set()
    for f in finals:
        close = f.scheduled_ts_ns + f.checkpoint_seconds*NS
        if any(w['first_close_ns'] <= close <= w['last_close_ns'] for w in windows):
            counts['reserved'] += 1
            continue
        if close >= cutoff or f.prediction_ts_ns >= cutoff:
            counts['outside_cutoff'] += 1
            continue
        if f.market_ticker in seen:
            raise ValueError('duplicate eligible ticker')
        seen.add(f.market_ticker)
        p, bid, ask, risk = f.p_yes, f.kalshi_yes_bid, f.kalshi_yes_ask, f.coin_flip_risk_z
        if p is None or not 0 <= p <= 1 or bid is None or ask is None or not 0 < bid <= ask < 1 or (risk is not None and (not math.isfinite(risk) or risk < 0)):
            counts['invalid_features'] += 1
            continue
        try:
            s = load(f)
        except (OSError, ValueError):
            counts['invalid_settlement'] += 1
            continue
        if s is None or not close < s.fetched_ts_ns < cutoff or s.result not in {'yes','no'}:
            counts['missing_or_late_settlement'] += 1
            continue
        rows.append(Row(f.prediction_ts_ns,s.fetched_ts_ns,bid,ask,p,risk,int(s.result=='yes'),f.market_ticker))
        counts['included'] += 1
    return sorted(rows,key=lambda r:(r.ts,r.ticker)),dict(counts)


def folds(rows):
    rows = sorted(rows,key=lambda r:(r.ts,r.ticker))
    if len({r.ticker for r in rows}) != len(rows) or len({r.ts for r in rows}) != len(rows):
        raise ValueError('duplicate market or checkpoint')
    # End-align complete 100-market blocks, with an expanding purged history.
    for start in range(300+len(rows)%100,len(rows)-99,100):
        test=rows[start:start+100]
        history=[r for r in rows[:start] if r.receipt<test[0].ts-EMBARGO]
        if len(history)<260:
            continue
        cal=history[-60:]
        fit=[r for r in history[:-60] if r.receipt<cal[0].ts-EMBARGO]
        if len(fit)>=200 and len({r.y for r in fit})==2 and len({r.y for r in cal})==2:
            yield fit,cal,test


def _matrix(rows):
    p=np.asarray([r.incumbent for r in rows],dtype=float)
    mid=np.asarray([(r.bid+r.ask)/2 for r in rows],dtype=float)
    z=logit(np.clip(p,1e-5,1-1e-5))
    market=logit(np.clip(mid,1e-5,1-1e-5))
    risk=np.asarray([0 if r.risk is None else min(r.risk,5) for r in rows])
    x=np.column_stack([np.ones(len(rows)),z,(market-z),[10*(r.ask-r.bid) for r in rows],np.sign(z),risk,z*risk,[r.risk is None for r in rows]])
    return z,x


def predict(fit,cal,test):
    z,x=_matrix(fit); cz,cx=_matrix(cal); tz,tx=_matrix(test)
    y=np.asarray([r.y for r in fit]); cy=np.asarray([r.y for r in cal])
    def calibrate(cm,tm):
        opt=minimize_scalar(lambda b:np.logaddexp(0,cm+b).sum()-cy@(cm+b)+5*b*b,bounds=(-1.5,1.5),method='bounded')
        if not opt.success:
            raise ValueError('calibration failed')
        return expit(tm+opt.x)
    def objective(w):
        margin=z+x@w
        return np.logaddexp(0,margin).sum()-y@margin+10*(w@w),x.T@(expit(margin)-y)+20*w
    opt=minimize(objective,np.zeros(x.shape[1]),jac=True,method='L-BFGS-B')
    if not opt.success:
        raise ValueError('residual fit failed')
    tree=XGBClassifier(n_estimators=40,max_depth=2,learning_rate=.04,min_child_weight=10,reg_lambda=15,n_jobs=1,tree_method='hist',random_state=480)
    tree.fit(x[:,1:],y,base_margin=z)
    return dict(incumbent=np.array([r.incumbent for r in test]),midpoint=np.array([(r.bid+r.ask)/2 for r in test]),intercept=calibrate(cz,tz),ridge_residual=calibrate(cz+cx@opt.x,tz+tx@opt.x),tree_residual=calibrate(tree.predict(cx[:,1:],base_margin=cz,output_margin=True),tree.predict(tx[:,1:],base_margin=tz,output_margin=True)))


def evaluate(rows):
    from .market_residual_480 import _metrics, _paired_interval
    blocks, scored, pooled = [], [], {}
    for fit,cal,test in folds(rows):
        probs=predict(fit,cal,test)
        blocks.append(dict(start_ns=test[0].ts,end_ns=test[-1].ts,fit=len(fit),calibration=len(cal),metrics={k:_metrics(test,v.tolist()) for k,v in probs.items()}))
        scored.extend(test)
        for k,v in probs.items():
            pooled.setdefault(k,[]).extend(v.tolist())
    report=dict(status='HISTORICAL_DEVELOPMENT' if scored else 'INSUFFICIENT_HISTORY',markets=len(scored),folds=blocks)
    if scored:
        y=np.array([r.y for r in scored]); base=np.asarray(pooled['incumbent'])
        report.update(pooled={k:_metrics(scored,v) for k,v in pooled.items()},paired_brier_reduction_vs_incumbent={k:_paired_interval((base-y)**2-(np.asarray(v)-y)**2) for k,v in pooled.items() if k!='incumbent'})
    return report


def run(root: Path,artifact: Path):
    from .confidence_harness_480 import _artifact_path,_eligible_finals,_load
    from .final_history import _load_saved_settlement
    from .protected_holdout import load_windows
    frozen=_load(_artifact_path(root,artifact)); windows=load_windows(root)
    if not windows:
        raise ValueError('protected holdout manifest required')
    cutoff=frozen['development']['first_validation_checkpoint_ns']
    rows,counts=collect(_eligible_finals(root,frozen['model_hash'],frozen['fusion_hash']),cutoff,windows,lambda f:_load_saved_settlement(root,f))
    if load_windows(root)!=windows:
        raise ValueError('holdout manifests changed; retry')
    return dict(artifact_sha256=frozen['sha256'],model_hash=frozen['model_hash'],fusion_hash=frozen['fusion_hash'],exclusive_cutoff_ns=cutoff,counts=counts,eligible=len(rows),scenario='Development only; assumed one contract at side ask plus fee reserve and $0.01 friction; quote age, depth and fills unverified. No promotion.',**evaluate(rows))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',required=True,type=Path)
    parser.add_argument('--artifact',required=True,type=Path)
    args=parser.parse_args()
    print(json.dumps(run(args.root,args.artifact),indent=2,allow_nan=False))


if __name__=='__main__':
    main()
