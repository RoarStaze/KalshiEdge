"""Development-only settlement challenger, fitted on recorded cheap-side snapshots."""
from __future__ import annotations

import json
import math
from .cheap_reversal import inspect_cheap_side, _number, NS

FEATURES = ("standard_logit", "ask_logit", "remaining_fraction", "signed_brti_bps",
            "brti_present", "spread", "depth_imbalance", "depth_present")
ARTIFACT_PATH = "research/cheap_reversal/model.json"


def _logit(p):
    p = min(.99999, max(.00001, p))
    return math.log(p / (1-p))


def _sigmoid(x):
    return 1 / (1 + math.exp(-max(-60., min(60., x))))


def features(row):
    ts = row.get("prediction_ts_ns")
    r = inspect_cheap_side(row, now_ns=ts, market_ticker=row.get("market_ticker"))
    if r["status"] != "CANDIDATE":
        return None
    sign = 1 if r["side"] == "UP" else -1
    strike, brti, bt = (row.get(k) for k in ("strike", "brti_value", "brti_source_ts_ns"))
    has_brti = (_number(strike) and strike > 0 and _number(brti) and brti > 0
                and type(bt) is int and 0 <= ts-bt <= 5*NS)
    bid, ask = (row.get(k) for k in ("kalshi_yes_bid_depth", "kalshi_yes_ask_depth"))
    has_depth = _number(bid) and _number(ask) and bid >= 0 and ask >= 0 and bid+ask > 0
    return [_logit(r["standard_probability"]), _logit(r["quoted_ask"]),
            row["seconds_remaining"]/900,
            max(-500., min(500., sign*(brti/strike-1)*10000)) if has_brti else 0.,
            float(has_brti), row["kalshi_yes_ask"]-row["kalshi_yes_bid"],
            sign*(bid-ask)/(bid+ask) if has_depth else 0., float(has_depth)]


def fit_candidate(samples, *, reserved):
    """One first cheap observation per 15s bucket; chronological market groups.

    samples: (record dict, verified close nanoseconds, cheap-side won bool).
    reserved: mandatory protected-holdout predicate. Never fit on reserved rows.
    """
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    groups = {}
    for row, close, won in samples:
        if type(close) is not int or reserved(close) or type(won) is not bool:
            continue
        x = features(row)
        ts, ticker, base = (row.get(k) for k in ("prediction_ts_ns", "market_ticker", "model_hash"))
        if x is None or not isinstance(base, str) or not base or abs(close-ts-round(row["seconds_remaining"]*NS)) > NS:
            continue
        g = groups.setdefault(ticker, {"close": close, "rows": {}})
        if g["close"] != close:
            raise ValueError("inconsistent market close")
        key = (base, ts//(15*NS))
        prior = g["rows"].get(key)
        if prior is None or ts < prior[0]:
            g["rows"][key] = (ts, x, int(won))
    if not groups:
        raise ValueError("not enough verified markets")
    # Select the most recently observed base model, never mix model identities.
    base = max((v[0], k[0]) for g in groups.values() for k,v in g["rows"].items())[1]
    groups = [(g["close"], [v for k,v in g["rows"].items() if k[0]==base]) for g in groups.values()]
    groups = sorted((close, rows) for close, rows in groups if rows)
    n = len(groups)
    if n < 100:
        raise ValueError(f"need at least 100 nonprotected markets for one base model; found {n}")
    splits = [groups[:int(n*.6)], groups[int(n*.6):int(n*.8)], groups[int(n*.8):]]
    if not all(splits[i][-1][0] < splits[i+1][0][0] for i in (0,1)):
        raise ValueError("market groups overlap at split boundary")
    def unpack(gs):
        x,y,w = [],[],[]
        for _,rows in gs:
            for _,vec,label in rows:
                x.append(vec); y.append(label); w.append(1/len(rows))
        if len(set(y)) != 2:
            raise ValueError("both settlement classes required in each market split")
        return x,y,w
    train, cal, test = [unpack(g) for g in splits]
    scaler = StandardScaler().fit(train[0], sample_weight=train[2])
    clf = LogisticRegression(max_iter=1000).fit(scaler.transform(train[0]), train[1], sample_weight=train[2])
    calibration = LogisticRegression(max_iter=1000).fit(clf.decision_function(scaler.transform(cal[0])).reshape(-1,1), cal[1], sample_weight=cal[2])
    probs = calibration.predict_proba(clf.decision_function(scaler.transform(test[0])).reshape(-1,1))[:,1]
    brier = sum(w*(float(p)-y)**2 for p,y,w in zip(probs,test[1],test[2]))/sum(test[2])
    baseline = sum(w*(_sigmoid(x[0])-y)**2 for x,y,w in zip(test[0],test[1],test[2]))/sum(test[2])
    return dict(status="DEVELOPMENT_ONLY", feature_names=list(FEATURES), base_model_hash=base,
                last_close_ns=groups[-1][0], market_counts=dict(zip(("train","calibration","development_test"),map(len,splits))),
                mean=scaler.mean_.tolist(), scale=scaler.scale_.tolist(), weights=clf.coef_[0].tolist(),
                intercept=float(clf.intercept_[0]), cal_weight=float(calibration.coef_[0,0]),
                cal_intercept=float(calibration.intercept_[0]), development_metrics={"brier":brier,"standard_brier":baseline})


def score_candidate(artifact, row):
    if not isinstance(artifact, dict) or artifact.get("status") != "DEVELOPMENT_ONLY" or artifact.get("feature_names") != list(FEATURES) or artifact.get("base_model_hash") != row.get("model_hash"):
        return None
    end, ts = artifact.get("last_close_ns"), row.get("prediction_ts_ns")
    if type(end) is not int or type(ts) is not int or ts <= end:
        return None
    x = features(row)
    if x is None:
        return None
    mean, scale, weights = (artifact.get(k) for k in ("mean","scale","weights"))
    if not all(isinstance(v,list) and len(v)==len(FEATURES) and all(_number(z) for z in v) for v in (mean,scale,weights)) or not all(s>0 for s in scale):
        return None
    bias, cw, cb = (artifact.get(k) for k in ("intercept","cal_weight","cal_intercept"))
    if not all(_number(v) for v in (bias,cw,cb)):
        return None
    z = bias + sum(w*(v-m)/s for w,v,m,s in zip(weights,x,mean,scale))
    out = cw*z+cb
    return _sigmoid(out) if math.isfinite(out) else None


def add_development_score(root, candidate, row):
    """Missing or invalid research artifacts never affect Standard or trading."""
    if candidate["status"] != "CANDIDATE":
        return candidate
    try:
        path = root / ARTIFACT_PATH
        if not path.is_file() or path.stat().st_size > 65536:
            return candidate
        artifact = json.loads(path.read_text(encoding="utf-8"))
        p = score_candidate(artifact, row)
    except (OSError, ValueError, TypeError, ArithmeticError):
        return candidate
    if p is not None:
        candidate.update(reversal_probability=p, model_status="DEVELOPMENT_ONLY")
    return candidate
