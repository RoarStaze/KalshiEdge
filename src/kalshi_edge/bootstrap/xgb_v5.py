"""Read-only prospective BTC15M XGBoost V5 challenger. No promotion or orders."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import time

import numpy as np

from .platonic import _logit, _sigmoid, _metrics, load_development
from .xgb_v4 import _configurations, choose_gate, gate_metrics, split_calibration
from .platonic_v2 import paired_block_delta, matched_coverage

NS = 1_000_000_000
FILENAME = Path("research/480_xgb_v5/frozen.json")
SHADOW_DIR = Path("research/480_xgb_v5/shadow")
MODEL = "KXBTC15M_XGB_V5_TUNED_FROZEN"
SHA = re.compile(r"[0-9a-f]{64}")
MAX_CAPTURE_NS = 15*NS


def _hash(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",",":"),
                                     allow_nan=False).encode()).hexdigest()


def _seal(payload):
    return {**payload,"sha256":_hash(payload)}


def _verified(payload):
    if not isinstance(payload,dict) or payload.get("sha256") != _hash(
        {k:v for k,v in payload.items() if k!="sha256"}):
        raise ValueError("SHA-256 integrity failure")
    return payload


def _write_once(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    data = json.dumps(payload,sort_keys=True,separators=(",",":"),allow_nan=False).encode()+b"\n"
    with path.open("xb") as stream:
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            path.unlink(missing_ok=True)
            raise
    return path


def decision(p, threshold):
    if not math.isfinite(p) or not 0 <= p <= 1:
        raise ValueError("invalid probability")
    if threshold is None or max(p,1-p)<threshold:
        return "SKIP"
    return "ABOVE" if p>=.5 else "BELOW"


def fit_frozen(x,y,names,*,dataset_sha256,trained_through_ns,rounds=160,threads=4):
    """Fit on verified historical development data, never on forward records."""
    from sklearn.linear_model import LogisticRegression
    from xgboost import XGBClassifier
    from threadpoolctl import threadpool_limits

    x,y=np.asarray(x,dtype=float),np.asarray(y)
    names=list(names)
    if (x.ndim!=2 or len(x)<600 or y.shape!=(len(x),) or not np.isfinite(x).all()
        or not np.isin(y,[0,1]).all() or len(names)!=x.shape[1]
        or not names or len(set(names))!=len(names)
        or any(not re.fullmatch(r"[a-z][a-z0-9_]*",n) for n in names)
        or not SHA.fullmatch(dataset_sha256) or threads<1 or rounds<1
        or not 0<trained_through_ns<time.time_ns()):
        raise ValueError("invalid verified training data or provenance")
    n=len(y)
    width=n//10
    enc=np.arange(0,n-3*width-4)
    tune=np.arange(n-3*width,n-2*width-4)
    # Last 20% of the historical development cohort: separate calibration and gate.
    cal,gate=split_calibration(np.arange(n-2*width,n))
    if any(len(np.unique(y[idx]))!=2 for idx in (enc,tune,cal)):
        raise ValueError("training/calibration requires both classes")
    candidates=[]
    with threadpool_limits(limits=threads):
        for name,config in _configurations(rounds):
            model=XGBClassifier(**config,tree_method="hist",n_jobs=threads,
                                 random_state=73115,eval_metric="logloss").fit(x[enc],y[enc])
            p=model.predict_proba(x[tune])[:,1].astype(float)
            candidates.append((float(np.mean((p-y[tune])**2)),name,model,config))
        loss,name,model,config=min(candidates,key=lambda item:(item[0],item[1]))
        raw=model.predict_proba(x[cal])[:,1].astype(float)
        calibrator=LogisticRegression(max_iter=500).fit(_logit(raw).reshape(-1,1),y[cal])
        p_gate=calibrator.predict_proba(_logit(model.predict_proba(x[gate])[:,1]).reshape(-1,1))[:,1]
        selection=choose_gate(y[gate],p_gate)
    return _seal(dict(model=MODEL,feature_names=names,dataset_sha256=dataset_sha256,
                      trained_through_ns=int(trained_through_ns),frozen_at_ns=time.time_ns(),
                      parameter_name=name,parameters=config,tuning_brier=loss,
                      fit_markets=len(enc),tune_markets=len(tune),
                      calibration_markets=len(cal),gate_markets=len(gate),
                      calibration_slope=float(calibrator.coef_[0,0]),
                      calibration_intercept=float(calibrator.intercept_[0]),
                      threshold=selection["threshold"],gate_selection=selection,
                      booster_json=bytes(model.get_booster().save_raw(raw_format="json")).decode("utf-8")))


@dataclass(frozen=True)
class FrozenXGB:
    metadata: dict
    booster: object

    def score(self, features, timestamp_ns):
        m=self.metadata
        if timestamp_ns<=m["frozen_at_ns"]:
            raise ValueError("not a future checkpoint")
        if any(name not in features for name in m["feature_names"]):
            raise ValueError("missing frozen feature")
        x=np.asarray([[features[name] for name in m["feature_names"]]],dtype=float)
        if not np.isfinite(x).all():
            raise ValueError("nonfinite frozen features")
        p=float(self.booster.inplace_predict(x)[0])
        return float(_sigmoid(m["calibration_intercept"]+m["calibration_slope"]*_logit(p)))


def _validate_model(m):
    _verified(m)
    if (m["model"]!=MODEL or not SHA.fullmatch(m["dataset_sha256"])
        or not 0<m["trained_through_ns"]<m["frozen_at_ns"]
        or not m["feature_names"] or len(set(m["feature_names"]))!=len(m["feature_names"])
        or any(not re.fullmatch(r"[a-z][a-z0-9_]*",n) for n in m["feature_names"])
        or any(not math.isfinite(m[k]) for k in ("calibration_slope","calibration_intercept"))
        or (m["threshold"] is not None and not .69<=m["threshold"]<=.95)):
        raise ValueError("invalid frozen model metadata")
    return m


def save_frozen(path,artifact):
    _validate_model(artifact)
    return _write_once(path,artifact)


def load_frozen(path):
    from xgboost import Booster
    with Path(path).open("rb") as stream:
        raw=stream.read(20_000_001)
    if len(raw)>20_000_000:
        raise ValueError("frozen model too large")
    m=_validate_model(json.loads(raw))
    booster=Booster()
    booster.load_model(bytearray(m["booster_json"].encode("utf-8")))
    booster.set_param({"nthread":1,"device":"cpu"})
    if booster.num_features()!=len(m["feature_names"]):
        raise ValueError("booster feature width mismatch")
    return FrozenXGB(m,booster)


def _record_path(root,final):
    from .forward_feature_evidence_480 import _day
    from .final_history import _close_ns
    if not re.fullmatch(r"KXBTC15M-[A-Z0-9-]+",final.market_ticker):
        raise ValueError("invalid ticker")
    return Path(root)/SHADOW_DIR/_day(_close_ns(final))/f"{final.market_ticker}.json"


def capture(root,frozen,final,*,now_ns=time.time_ns):
    """Only invoked on a newly persisted live final, after its causal snapshot."""
    from .final_forecast import FINAL_CHECKPOINT_SECONDS,MAX_CHECKPOINT_LATENESS_NS
    from .forward_feature_evidence_480 import load_forward_snapshot
    from .features import derive_causal_interactions

    m=frozen.metadata
    if (final.checkpoint_seconds!=FINAL_CHECKPOINT_SECONDS
        or final.scheduled_ts_ns<=m["frozen_at_ns"]
        or not final.scheduled_ts_ns<=final.prediction_ts_ns<=final.scheduled_ts_ns+MAX_CHECKPOINT_LATENESS_NS
        or not final.prediction_ts_ns<=now_ns()<=final.scheduled_ts_ns+MAX_CAPTURE_NS):
        return None
    p=None
    reason=None
    snapshot=None
    try:
        snapshot=load_forward_snapshot(Path(root),final)
        if snapshot.status!="FEATURES_OK":
            raise ValueError("unavailable causal snapshot")
        values={**snapshot.features,**derive_causal_interactions(snapshot.features)}
        p=frozen.score(values,final.prediction_ts_ns)
    except (OSError,ValueError,TypeError,KeyError):
        reason="CAUSAL_FEATURES_UNAVAILABLE_OR_INCOMPATIBLE"
    recorded=now_ns()
    if not final.prediction_ts_ns<=recorded<=final.scheduled_ts_ns+MAX_CAPTURE_NS:
        return None
    payload=_seal(dict(model_sha256=m["sha256"],market_ticker=final.market_ticker,
                       scheduled_ts_ns=final.scheduled_ts_ns,prediction_ts_ns=final.prediction_ts_ns,
                       recorded_ts_ns=recorded,incumbent_model_hash=final.model_hash,
                       incumbent_fusion_hash=final.fusion_hash,incumbent_p_yes=final.p_yes,
                       incumbent_decision=final.forecast,
                       snapshot_sha256=None if snapshot is None else snapshot.snapshot_sha256,
                       p_yes=p,forecast="SKIP" if p is None else decision(p,m["threshold"]),
                       reason=reason))
    return _write_once(_record_path(root,final),payload)


def _policy(rows,field):
    selected=[r for r in rows if r[field] in ("ABOVE","BELOW")]
    correct=sum(r[field]==r["actual"] for r in selected)
    return dict(qualified=len(selected),correct=correct,wrong=len(selected)-correct,
                coverage=len(selected)/len(rows) if rows else None,
                accuracy=correct/len(selected) if selected else None)


def _quote_proxy(rows,field,cost):
    selected=[r for r in rows if r[field] in ("ABOVE","BELOW")]
    priced=[r for r in selected if r["bid"] is not None and r["ask"] is not None
            and 0<=r["bid"]<=r["ask"]<=1]
    gross=sum(float(r[field]==r["actual"])-(r["ask"] if r[field]=="ABOVE" else 1-r["bid"])
              for r in priced)
    return dict(qualified=len(selected),priced=len(priced),gross_quote_proxy_dollars=gross,
                assumed_cost_per_contract=cost,
                net_assumed_cost_proxy_dollars=None if cost is None else gross-cost*len(priced),
                executable_returns_verified=False)


def report(root,frozen,*,cost=None):
    """Read persisted official settlements; never score historical snapshots anew."""
    from .final_history import _forecasts,_load_saved_settlement,_close_ns
    from .forward_feature_evidence_480 import load_forward_snapshot
    root=Path(root)
    m=frozen.metadata
    if cost is not None and (not math.isfinite(cost) or cost<0):
        raise ValueError("invalid assumed cost")
    counts=Counter(pending=0,paired_settled=0,missing_shadow=0,invalid_shadow=0,
                   unavailable_shadow=0,invalid_settlement=0,eligible_finals=0)
    rows=[]
    for final in reversed(_forecasts(root)):
        if final.checkpoint_seconds!=480 or final.scheduled_ts_ns<=m["frozen_at_ns"]:
            continue
        counts["eligible_finals"]+=1
        path=_record_path(root,final)
        if not path.exists():
            counts["missing_shadow"]+=1
            continue
        try:
            r=_verified(json.loads(path.read_text(encoding="utf-8")))
            if (r["model_sha256"]!=m["sha256"] or r["market_ticker"]!=final.market_ticker
                or r["scheduled_ts_ns"]!=final.scheduled_ts_ns
                or r["prediction_ts_ns"]!=final.prediction_ts_ns
                or not final.scheduled_ts_ns<=final.prediction_ts_ns<=final.scheduled_ts_ns+2*NS
                or not final.prediction_ts_ns<=r["recorded_ts_ns"]<=final.scheduled_ts_ns+MAX_CAPTURE_NS
                or r["incumbent_model_hash"]!=final.model_hash
                or r["incumbent_fusion_hash"]!=final.fusion_hash
                or r["incumbent_p_yes"]!=final.p_yes or r["incumbent_decision"]!=final.forecast):
                raise ValueError("shadow identity mismatch")
            if r["p_yes"] is None:
                if r["forecast"]!="SKIP" or not r["reason"]:
                    raise ValueError("invalid unavailable shadow")
                counts["unavailable_shadow"]+=1
                continue
            snap=load_forward_snapshot(root,final)
            if (snap.status!="FEATURES_OK" or snap.snapshot_sha256!=r["snapshot_sha256"]
                or r["reason"] is not None or r["forecast"]!=decision(r["p_yes"],m["threshold"])):
                raise ValueError("invalid shadow evidence")
        except (OSError,ValueError,TypeError,KeyError):
            counts["invalid_shadow"]+=1
            continue
        try:
            outcome=_load_saved_settlement(root,final)
            if outcome is not None and outcome.fetched_ts_ns<_close_ns(final):
                raise ValueError("settlement predates close")
        except (OSError,ValueError,TypeError):
            counts["invalid_settlement"]+=1
            continue
        if outcome is None:
            counts["pending"]+=1
            continue
        if final.p_yes is None or not math.isfinite(final.p_yes):
            counts["incumbent_probability_missing"]+=1
            continue
        counts["paired_settled"]+=1
        rows.append(dict(actual=outcome.actual_side,label=int(outcome.result=="yes"),
                         incumbent=final.forecast,challenger=r["forecast"],
                         incumbent_p=final.p_yes,challenger_p=r["p_yes"],
                         bid=final.kalshi_yes_bid,ask=final.kalshi_yes_ask,
                         incumbent_id=f"{final.model_hash}:{final.fusion_hash}"))
    ids=Counter(r["incumbent_id"] for r in rows)
    result=dict(status="PROSPECTIVE_SHADOW_ONLY",model_sha256=m["sha256"],
                frozen_at_ns=m["frozen_at_ns"],threshold=m["threshold"],counts=dict(counts),
                incumbent_identities=dict(ids),incumbent_policy=_policy(rows,"incumbent"),
                challenger_policy=_policy(rows,"challenger"),
                quote_proxy={k:_quote_proxy(rows,k,cost) for k in ("incumbent","challenger")},
                incumbent_compared=bool(rows),promotion_allowed=False,live_model_changed=False)
    if rows:
        y=np.array([r["label"] for r in rows])
        p=np.array([r["challenger_p"] for r in rows])
        q=np.array([r["incumbent_p"] for r in rows])
        result.update(challenger_probability_metrics=_metrics(y,p),incumbent_probability_metrics=_metrics(y,q),
                      paired_brier=paired_block_delta(y,p,q),
                      matched_coverage={name:{f"{c:.2f}":matched_coverage(y,v,c) for c in (.25,.4,.6)}
                                        for name,v in (("challenger",p),("incumbent",q))})
    return result


def freeze_from_root(root,threads):
    from .training import _verified_dataset_metadata,_metadata_groups
    path=Path(root)/FILENAME
    if path.exists():
        return load_frozen(path).metadata
    x,y,_,digest=load_development(root)
    dataset,_,_,names,hashes=_verified_dataset_metadata(root)
    if hashes["derived/features.parquet"]!=digest or len(names)!=x.shape[1]:
        raise ValueError("verified dataset changed during freeze")
    # Conservative provenance bound: even the newest dataset checkpoint must
    # precede freeze by a full market. No new cohort labels are loaded here.
    cutoff=max(group[2] for group in _metadata_groups(dataset))+900*NS
    if cutoff>=time.time_ns():
        raise ValueError("dataset contains too-recent or future market metadata")
    model=fit_frozen(x,y,names,dataset_sha256=digest,trained_through_ns=cutoff,threads=threads)
    save_frozen(path,model)
    return model


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("freeze","report"))
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--assumed-cost",type=float,default=None,
                        help="hypothetical total dollars per contract; not actual fees")
    args=parser.parse_args()
    if args.action=="freeze":
        m=freeze_from_root(args.root,args.threads)
        result={k:v for k,v in m.items() if k!="booster_json"}
        result.update(status="FROZEN_SHADOW_ONLY",path=str(args.root/FILENAME),
                      promotion_allowed=False,live_model_changed=False)
    else:
        result=report(args.root,load_frozen(args.root/FILENAME),cost=args.assumed_cost)
    print(json.dumps(result,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
