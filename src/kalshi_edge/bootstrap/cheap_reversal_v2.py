"""Offline matched-cohort benchmark for cheap KXBTC15M settlement reversals.

No live predictor pointer, execution service, or protected evaluation data is changed.
"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import tempfile

from .cheap_reversal import NS, _number, inspect_cheap_side
from .cheap_reversal_model import FEATURES, features as v1_features
from .protected_holdout import is_reserved, load_windows

HORIZONS = (5, 15, 30, 60)
BANDS = ("<=5c", "5-10c", "10-15c", "15-20c")
FEATURE_NAMES = (*FEATURES, "signed_taker_flow", "flow_present",
                 "signed_trailing_gap", "trailing_present", "realized_path_sigma_bps",
                 "path_present",
                 *(f"{name}_{h}s" for h in HORIZONS for name in
                   ("quote_delta", "prob_delta", "brti_delta_bps", "quote_present", "brti_present")))
HURDLE = .02


def _healthy(row):
    h = row.get("feed_quality")
    return row.get("status") == "OK" and isinstance(h, dict) and h.get("healthy") is True


def _matching(row, now):
    t, ts = row.get("prediction_ts_ns"), now.get("prediction_ts_ns")
    remaining, current_remaining = row.get("seconds_remaining"), now.get("seconds_remaining")
    return (type(t) is int and type(ts) is int and 0 < ts-t <= 65*NS
            and _healthy(row) and row.get("market_ticker")==now.get("market_ticker")
            and row.get("model_hash")==now.get("model_hash")
            and row.get("market_stream_epoch")==now.get("market_stream_epoch")
            and row.get("strike")==now.get("strike")
            and _number(remaining) and _number(current_remaining)
            and 0 < remaining <= 900
            and abs((remaining-current_remaining)*NS-(ts-t))<=NS)


def _brti(row):
    v, t, ts = (row.get(k) for k in ("brti_value","brti_source_ts_ns","prediction_ts_ns"))
    return v if _number(v) and v>0 and type(t) is int and type(ts) is int and 0<=ts-t<=5*NS else None


def _quote(row, sign):
    b,a,p,q = (row.get(k) for k in ("kalshi_yes_bid","kalshi_yes_ask","p_yes","p_no"))
    if (not all(_number(v) for v in (b,a,p,q)) or not 0<=b<=a<=1
            or not 0<=p<=1 or not 0<=q<=1 or abs(p+q-1)>1e-6):
        return None
    mid=(b+a)/2
    return (mid,p) if sign==1 else (1-mid,q)


def causal_vector(row, history):
    """Use only timestamped, same-market, same-model observations available by now."""
    base=v1_features(row)
    if base is None:
        return None
    candidate=inspect_cheap_side(row,now_ns=row["prediction_ts_ns"],market_ticker=row["market_ticker"])
    sign=1 if candidate["side"]=="UP" else -1
    ts=row["prediction_ts_ns"]
    current=_quote(row,sign)
    brti=_brti(row)
    prior=sorted((r for r in history if _matching(r,row)),key=lambda r:r["prediction_ts_ns"])
    signed,total=(row.get(k) for k in ("kalshi_taker_signed_volume_10s","kalshi_taker_total_volume_10s"))
    flow_ok=_number(signed) and _number(total) and total>0 and abs(signed)<=total
    trail=row.get("brti_trailing_average")
    trail_ok=brti is not None and _number(trail) and trail>0
    values=[base[i] for i in range(len(FEATURES))]
    values.extend((sign*signed/total if flow_ok else 0.,float(flow_ok),
                   sign*(brti-trail)/trail*10000 if trail_ok else 0.,float(trail_ok)))
    # Realized path variation: use fresh distinct BRTI source observations only;
    # never fabricate a 1Hz path by duplicating the same index observation.
    points={}
    for r in [*prior,row]:
        v=_brti(r)
        if v is not None:
            points[r["brti_source_ts_ns"]]=v
    ordered=sorted(points.items())
    moves=[(b-a)/a*10000 for (_,a),(_,b) in zip(ordered,ordered[1:])]
    path_ok=len(moves)>=5 and ordered[-1][0]-ordered[0][0]>=15*NS
    sigma=math.sqrt(sum(v*v for v in moves)) if path_ok else 0.
    values.extend((sigma,float(path_ok)))
    for horizon in HORIZONS:
        target=ts-horizon*NS
        lag=next((r for r in reversed(prior) if target-3*NS<=r["prediction_ts_ns"]<=target),None)
        quote=_quote(lag,sign) if lag is not None else None
        old_brti=_brti(lag) if lag is not None else None
        b_ok=brti is not None and old_brti is not None
        q_ok=current is not None and quote is not None
        values.extend((current[0]-quote[0] if q_ok else 0.,
                       current[1]-quote[1] if q_ok else 0.,
                       sign*(brti-old_brti)/old_brti*10000 if b_ok else 0.,
                       float(q_ok),float(b_ok)))
    return values if all(math.isfinite(v) for v in values) else None


@dataclass(frozen=True)
class Example:
    ticker: str
    close: int
    ts: int
    model: str
    side: str
    ask: float
    depth: float | None
    standard: float
    won: int
    x: tuple[float,...]


def examples_for_market(rows, *, close, strike, actual):
    if type(close) is not int or not _number(strike) or strike<=0 or actual not in ("ABOVE","BELOW"):
        return []
    snapshots={}
    conflicting=set()
    for row in rows:
        t, remaining=row.get("prediction_ts_ns"),row.get("seconds_remaining")
        k=row.get("strike")
        if (type(t) is not int or not _number(remaining) or not 0<remaining<=900
                or not _number(k) or abs(k-strike)>.011 or not _healthy(row)
                or not 0<close-t<=900*NS or abs(close-t-round(remaining*NS))>NS
                or not isinstance(row.get("model_hash"),str) or not row["model_hash"]):
            continue
        if t in snapshots and snapshots[t]!=row:
            conflicting.add(t)
        else:
            snapshots[t]=row
    history=deque()
    buckets=set()
    output=[]
    for ts,row in sorted(snapshots.items()):
        if ts in conflicting:
            continue
        while history and ts-history[0]["prediction_ts_ns"]>65*NS:
            history.popleft()
        key=(row["model_hash"],ts//(15*NS))
        if key not in buckets:
            r=inspect_cheap_side(row,now_ns=ts,market_ticker=row.get("market_ticker"))
            if r["status"]=="CANDIDATE":
                x=causal_vector(row,history)
                if x is not None:
                    buckets.add(key)
                    output.append(Example(row["market_ticker"],close,ts,row["model_hash"],
                                          r["side"],r["quoted_ask"],r["quote_depth"],
                                          r["standard_probability"],
                                          int(r["side"]==("UP" if actual=="ABOVE" else "DOWN")),tuple(x)))
        history.append(row)
    return output


def stable_scale(x,w):
    """Centered weighted variance avoids cancellation on constant columns."""
    import numpy as np
    x=np.asarray(x,dtype=float)
    w=np.asarray(w,dtype=float)
    mean=np.average(x,axis=0,weights=w)
    var=np.average((x-mean)**2,axis=0,weights=w)
    scale=np.where(var>1e-20,np.sqrt(var),1.)
    return mean,scale


def price_band(ask):
    return next(name for limit,name in zip((.05,.10,.15,.20),BANDS) if ask<=limit)


def quoted_policy(examples, probabilities, *, fee, hurdle=HURDLE):
    """First qualifying quote per market, one hypothetical contract; not fills."""
    chosen={}
    for e,p in sorted(zip(examples,probabilities),key=lambda pair:(pair[0].close,pair[0].ts)):
        if (e.ticker in chosen or e.depth is None or e.depth<1 or not math.isfinite(p)
                or p-e.ask-fee<hurdle):
            continue
        chosen[e.ticker]=(e,float(p))
    def summary(pairs):
        n=len(pairs)
        cost=sum(e.ask+fee for e,p in pairs)
        net=sum(e.won-e.ask-fee for e,p in pairs)
        return dict(entries=n,wins=sum(e.won for e,p in pairs),
                    hypothetical_cost_dollars=cost,hypothetical_net_dollars=net,
                    hypothetical_roi=net/cost if cost else None,
                    average_predicted_net_edge=sum(p-e.ask-fee for e,p in pairs)/n if n else None)
    pairs=list(chosen.values())
    return dict(**summary(pairs),eligible_markets=len({e.ticker for e in examples}),
                coverage=len(pairs)/len({e.ticker for e in examples}) if examples else 0.,
                fee_per_contract=fee,minimum_net_edge=hurdle,verified_fills=False,
                by_price_band={b:summary([(e,p) for e,p in pairs if price_band(e.ask)==b]) for b in BANDS})


def _metrics(es,ps):
    if not es:
        return dict(observations=0,markets=0,brier=None,log_loss=None,observed_rate=None,mean_probability=None)
    counts=defaultdict(int)
    for e in es: counts[e.ticker]+=1
    weights=[1/counts[e.ticker] for e in es]
    total=sum(weights)
    # NumPy float32 predictions can otherwise propagate into non-JSON scalar metrics.
    ps=[float(p) for p in ps]
    clipped=[min(1-1e-9,max(1e-9,float(p))) for p in ps]
    return dict(observations=len(es),markets=len(counts),
                brier=sum(w*(p-e.won)**2 for e,p,w in zip(es,ps,weights))/total,
                log_loss=-sum(w*(e.won*math.log(p)+(1-e.won)*math.log1p(-p))
                              for e,p,w in zip(es,clipped,weights))/total,
                observed_rate=sum(w*e.won for e,w in zip(es,weights))/total,
                mean_probability=sum(w*p for p,w in zip(ps,weights))/total)


def evaluate(examples, *, reserved, fee=.01, threads=4):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from xgboost import XGBClassifier

    if not _number(fee) or not 0<=fee<=1 or type(threads) is not int or not 1<=threads<=16:
        raise ValueError("invalid fee assumption or thread count")
    groups=defaultdict(list)
    for e in examples:
        if reserved(e.close):
            continue
        groups[e.ticker].append(e)
    if not groups:
        raise ValueError("no nonprotected cheap-side observations")
    base=max((e.ts,e.model) for rows in groups.values() for e in rows)[1]
    groups={k:sorted((e for e in rows if e.model==base),key=lambda e:e.ts) for k,rows in groups.items()}
    groups=[rows for rows in groups.values() if rows]
    if any(len({e.close for e in rows})!=1 for rows in groups):
        raise ValueError("inconsistent close within market")
    groups.sort(key=lambda rows:rows[0].close)
    n=len(groups)
    if n<100:
        raise ValueError(f"need at least 100 nonprotected markets for latest Standard model; found {n}")
    cuts=(int(.6*n),int(.8*n))
    splits=(groups[:cuts[0]],groups[cuts[0]:cuts[1]],groups[cuts[1]:])
    if any(splits[i][-1][0].close>=splits[i+1][0][0].close for i in (0,1)):
        raise ValueError("chronological splits overlap")
    def unpack(gs):
        es=[e for rows in gs for e in rows]
        w=np.asarray([1/len(rows) for rows in gs for e in rows])
        x=np.asarray([e.x for e in es])
        y=np.asarray([e.won for e in es])
        if len(set(y))!=2 or not np.isfinite(x).all():
            raise ValueError("both settlement outcomes and finite features required in each split")
        return es,x,y,w
    _,tx,ty,tw=unpack(splits[0])
    _,cx,cy,cw=unpack(splits[1])
    es,ex,ey,ew=unpack(splits[2])
    # V1 refit on identical rows, with stable constant-feature handling.
    k=len(FEATURES)
    mean,scale=stable_scale(tx[:,:k],tw)
    lr=LogisticRegression(max_iter=1000).fit((tx[:,:k]-mean)/scale,ty,sample_weight=tw)
    def logit(p):
        p=np.clip(p,1e-6,1-1e-6)
        return np.log(p/(1-p))
    # Fixed parameters chosen before seeing development results.
    tree=XGBClassifier(n_estimators=160,max_depth=3,learning_rate=.045,
                       min_child_weight=5,subsample=.9,colsample_bytree=.9,
                       reg_lambda=5,random_state=42,n_jobs=threads,tree_method="hist",
                       objective="binary:logistic",eval_metric="logloss")
    tree.fit(tx,ty,sample_weight=tw)
    def calibrated(cal_margin,test_margin):
        fit=LogisticRegression(max_iter=1000).fit(cal_margin.reshape(-1,1),cy,sample_weight=cw)
        return fit.predict_proba(test_margin.reshape(-1,1))[:,1]
    predictions={
        "standard":np.asarray([e.standard for e in es]),
        "v1_refit":calibrated(lr.decision_function((cx[:,:k]-mean)/scale),
                              lr.decision_function((ex[:,:k]-mean)/scale)),
        "v2_xgboost":calibrated(logit(tree.predict_proba(cx)[:,1]),logit(tree.predict_proba(ex)[:,1])),
    }
    models={}
    for name,ps in predictions.items():
        models[name]=dict(metrics=_metrics(es,ps),policy=quoted_policy(es,ps,fee=fee),
                          by_price_band={b:_metrics([e for e in es if price_band(e.ask)==b],
                                                    [float(p) for e,p in zip(es,ps) if price_band(e.ask)==b])
                                         for b in BANDS})
    return dict(status="DEVELOPMENT_ONLY",base_model_hash=base,protected_markets_used=0,
                feature_names=list(FEATURE_NAMES),market_counts=dict(zip(
                    ("train","calibration","development_test"),map(len,splits))),
                development_test_first_close_ns=splits[2][0][0].close,
                development_test_last_close_ns=splits[2][-1][0].close,
                fee_assumption_dollars=fee,minimum_net_edge=HURDLE,models=models,
                live_orders_enabled=False,verified_profitability=False,
                notes="Matched market-weighted development cohort. Quoted policy assumes one contract at displayed ask plus fixed fee; no fills or slippage verified. No protected evaluation or live promotion.")


def load_examples(root, *, days, reserved):
    from .final_history import _forecasts, _close_ns, _load_saved_settlement
    outcomes={}
    for forecast in _forecasts(root):
        close=_close_ns(forecast)
        if reserved(close):
            continue
        outcome=_load_saved_settlement(root,forecast)
        if outcome is not None:
            outcomes[forecast.market_ticker]=(close,forecast.strike,outcome.actual_side)
    # Keep only one market of raw rows in memory. Daily files are append-only;
    # a market spanning midnight is carried across the adjacent day boundary.
    current=None
    rows=[]
    seen=set()
    for path in sorted((root/"predictions").glob("*/predictions.jsonl"))[-days:]:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    raw=json.loads(line)
                except ValueError:
                    continue
                if not isinstance(raw,dict):
                    continue
                ticker=raw.get("market_ticker")
                if not isinstance(ticker,str) or ticker not in outcomes:
                    continue
                if ticker!=current:
                    if current is not None:
                        if current in seen:
                            raise ValueError("noncontiguous market history; cannot establish causal cohort")
                        seen.add(current)
                        close,strike,actual=outcomes[current]
                        yield from examples_for_market(rows,close=close,strike=strike,actual=actual)
                    current=ticker
                    rows=[]
                rows.append(raw)
    if current is not None:
        if current in seen:
            raise ValueError("noncontiguous market history; cannot establish causal cohort")
        close,strike,actual=outcomes[current]
        yield from examples_for_market(rows,close=close,strike=strike,actual=actual)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--days",type=int,default=14)
    parser.add_argument("--fee",type=float,default=.01,help="Assumed fixed fee dollars per contract; not an exchange receipt")
    parser.add_argument("--threads",type=int,default=4)
    args=parser.parse_args()
    if not 1<=args.days<=90:
        parser.error("--days must be between 1 and 90")
    root=args.root.resolve()
    try:
        windows=load_windows(root)
        if not windows:
            raise ValueError("protected holdout manifest required; do not rotate or overwrite it")
        reserved=lambda close:is_reserved(windows,close)
        report=evaluate(load_examples(root,days=args.days,reserved=reserved),reserved=reserved,
                        fee=args.fee,threads=args.threads)
        folder=root/"research"/"cheap_reversal_v2"
        folder.mkdir(parents=True,exist_ok=True)
        tmp=None
        try:
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=folder,delete=False) as f:
                tmp=Path(f.name)
                json.dump(report,f,allow_nan=False,indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp,folder/"development_report.json")
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        print(json.dumps(report,allow_nan=False,indent=2))
    except (OSError,ValueError) as exc:
        parser.exit(1,f"REVERSAL_V2_BLOCKED: {exc}\n")


if __name__=="__main__":
    main()
