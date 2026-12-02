"""Read-only historical replay of frozen V5 and the verified promoted incumbent.

Never changes the live default, consumes a fresh lockbox, or records a
retrospective score as a prospective forecast.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

import numpy as np

from .platonic import _logit, _sigmoid, _metrics
from .platonic_v2 import _paired_inputs, paired_block_delta, matched_coverage
from .xgb_v4 import gate_metrics
from .xgb_v5 import FILENAME, load_frozen, decision, _policy, _quote_proxy


NS=1_000_000_000


def development_count(metadata):
    """Recover the original prefix length from V5's fixed split and embargo."""
    fit,tune,cal,gate=(metadata[k] for k in (
        "fit_markets","tune_markets","calibration_markets","gate_markets"))
    if any(type(v) is not int or v<1 for v in (fit,tune,cal,gate)):
        raise ValueError("invalid frozen split counts")
    n=fit+tune+cal+gate+12
    w=n//10
    if (n<600 or fit!=n-3*w-4 or tune!=w-4 or cal!=w-2 or gate!=w-2):
        raise ValueError("frozen split does not match V5 protocol")
    return n


def reserved_rows(rows,*,development_n,consumed_end_ns):
    ordered=sorted(rows,key=lambda r:r.checkpoint_ts_ns)
    keys=[r.split_group_id or r.market_ticker for r in ordered]
    if (len(set(keys))!=len(keys) or any(a.checkpoint_ts_ns>=b.checkpoint_ts_ns
            for a,b in zip(ordered,ordered[1:]))):
        raise ValueError("nonunique historical market/checkpoint")
    eligible=[r for r in ordered if r.checkpoint_ts_ns<=consumed_end_ns]
    if development_n<1 or len(eligible)<development_n:
        raise ValueError("cannot establish original V5 development prefix")
    return eligible[development_n:]


def replay_frozen(frozen,rows):
    """Explicit offline-only replay. Live score's future-only guard is unchanged."""
    if not rows:
        return np.array([],dtype=float)
    m=frozen.metadata
    x=np.asarray([[r.features[k] for k in m["feature_names"]] for r in rows],dtype=float)
    if not np.isfinite(x).all():
        raise ValueError("nonfinite historical features")
    p=np.asarray(frozen.booster.inplace_predict(x),dtype=float)
    if p.shape!=(len(rows),) or not np.isfinite(p).all() or np.any((p<0)|(p>1)):
        raise ValueError("invalid frozen replay output")
    return _sigmoid(m["calibration_intercept"]+m["calibration_slope"]*_logit(p))


def compare_probabilities(y,p,q,*,threshold):
    y,p,q=_paired_inputs(y,p,q)
    return dict(candidate=_metrics(y,p),incumbent=_metrics(y,q),
                candidate_common_69_gate=gate_metrics(y,p,.69),
                incumbent_common_69_gate=gate_metrics(y,q,.69),
                candidate_frozen_gate=gate_metrics(y,p,threshold),
                incumbent_same_threshold=gate_metrics(y,q,threshold),
                paired_brier=paired_block_delta(y,p,q),
                matched_coverage={name:{f"{c:.2f}":matched_coverage(y,v,c)
                                        for c in (.25,.4,.6)}
                                  for name,v in (("candidate",p),("incumbent",q))},
                promotion_allowed=False)


def historical_rows(root,frozen):
    """Read only already-consumed historical groups of the exact frozen dataset."""
    import pyarrow.parquet as pq
    from .training import (_verified_dataset_metadata,_metadata_groups,
                           _previous_lockbox_end_ts_ns,_table_to_rows,_group)
    from .leakage import audit_dataset_rows

    path,_,_,names,hashes=_verified_dataset_metadata(root)
    m=frozen.metadata
    if hashes["derived/features.parquet"]!=m["dataset_sha256"] or list(names)!=m["feature_names"]:
        raise ValueError("current dataset differs from V5 freeze; exact historical prefix cannot be verified")
    groups=_metadata_groups(path)
    if max(g[2] for g in groups)+900*NS!=m["trained_through_ns"]:
        raise ValueError("frozen dataset timestamp bound mismatch")
    end=_previous_lockbox_end_ts_ns(root)
    if end is None:
        raise ValueError("no previously consumed evaluation boundary; protected cohort remains unread")
    allowed={g[0] for g in groups if g[2]<=end}
    if not allowed:
        raise ValueError("no previously consumed historical groups")
    cutoff=max(g[2] for g in groups if g[0] in allowed)
    if any(g[1]<=cutoff for g in groups if g[0] not in allowed):
        raise ValueError("historical boundary overlaps protected groups")
    columns=["market_ticker","market_date","split_group_id","checkpoint_ts_ns","label_yes",*names]
    columns.extend(n for n in pq.read_schema(path).names if n.startswith("source_ts__"))
    table=pq.read_table(path,columns=columns,filters=[
        ("checkpoint_ts_ns","<=",cutoff),("seconds_remaining","=",480.)])
    rows=tuple(r for r in _table_to_rows(table,names) if _group(r) in allowed)
    if not rows or not audit_dataset_rows(rows).passed:
        raise ValueError("historical rows failed leakage audit")
    n=development_count(m)
    tail=reserved_rows(rows,development_n=n,consumed_end_ns=cutoff)
    return tail,n,cutoff


def _historical_replay(root,frozen,bundle,*,max_markets):
    from .evaluate import _predict_bundle_candidate,_holdout_executor
    from .training import is_evaluation_row
    rows,n,cutoff=historical_rows(root,frozen)
    original_count=len(rows)
    rows=[r for r in rows if is_evaluation_row(r)]
    if max_markets:
        rows=rows[-max_markets:]
    info=dict(status="HISTORICAL_REPLAY_ONLY",excluded_v5_development_markets=n,
              available_reserved_markets=original_count,scored_markets=len(rows),
              historical_consumed_end_ns=cutoff,
              incumbent_bundle_sha256=bundle.bundle_sha256,
              incumbent_live_fusion_replayed=False,incumbent_coinflip_veto_replayed=False,
              lockbox_used=False,promotion_allowed=False)
    if not rows:
        return info
    print(f"Historical replay: scoring {len(rows)} reserved 480s markets",file=sys.stderr,flush=True)
    p=replay_frozen(frozen,rows)
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,rows,structural_executor=executor,
                                               gpu_backends={}),dtype=float)
    y=np.asarray([r.label_yes for r in rows])
    result=compare_probabilities(y,p,q,threshold=frozen.metadata["threshold"])
    cal_end=bundle.boundaries.calibration_end_ts_ns
    evaluated_end=bundle.boundaries.lockbox_end_ts_ns
    ts=np.array([r.checkpoint_ts_ns for r in rows],dtype=np.int64)
    info.update(comparison=result,
                incumbent_at_or_before_calibration_end=int((ts<=cal_end).sum()),
                incumbent_after_calibration_end=int((ts>cal_end).sum()),
                incumbent_after_recorded_lockbox_end=int((ts>evaluated_end).sum()),
                note="Reserved for V5 weights and gate; previously evaluated historical data, not an untouched promotion holdout.")
    for name,mask in (("after_incumbent_calibration",ts>cal_end),
                      ("after_incumbent_recorded_lockbox",ts>evaluated_end)):
        if mask.any():
            info[name]=compare_probabilities(y[mask],p[mask],q[mask],threshold=frozen.metadata["threshold"])
    return info


def _saved_live_replay(root,frozen,bundle):
    """Use already recorded actual incumbent finals, not reconstructed decisions."""
    from .final_history import _forecasts,_load_saved_settlement,_close_ns
    from .forward_feature_evidence_480 import load_forward_snapshot
    from .features import derive_causal_interactions
    from .types import FeatureRow

    m=frozen.metadata
    counts=Counter()
    records=[]
    for final in reversed(_forecasts(root)):
        if (final.checkpoint_seconds!=480 or final.scheduled_ts_ns<=m["trained_through_ns"]
            or final.scheduled_ts_ns>=m["frozen_at_ns"]):
            continue
        counts["historical_finals_after_dataset"]+=1
        if final.model_hash!=bundle.bundle_sha256:
            counts["different_incumbent_bundle"]+=1
            continue
        if final.p_yes is None or not math.isfinite(final.p_yes):
            counts["incumbent_probability_missing"]+=1
            continue
        try:
            snapshot=load_forward_snapshot(root,final)
            if snapshot.status!="FEATURES_OK":
                raise ValueError("unavailable snapshot")
            outcome=_load_saved_settlement(root,final)
            if outcome is None:
                counts["pending"]+=1
                continue
            if outcome.fetched_ts_ns<_close_ns(final):
                raise ValueError("settlement predates close")
            values={**snapshot.features,**derive_causal_interactions(snapshot.features)}
            row=FeatureRow(market_ticker=final.market_ticker,market_date=None,
                           split_group_id=final.market_ticker,
                           checkpoint_ts_ns=snapshot.prediction_ts_ns,
                           label_yes=int(outcome.result=="yes"),features=values,
                           source_max_ts_ns=snapshot.source_max_ts_ns)
            p=float(replay_frozen(frozen,[row])[0])
        except (OSError,ValueError,TypeError,KeyError):
            counts["missing_or_invalid_evidence"]+=1
            continue
        counts["paired_settled"]+=1
        records.append(dict(label=row.label_yes,actual=outcome.actual_side,
                            incumbent=final.forecast,challenger=decision(p,m["threshold"]),
                            incumbent_p=final.p_yes,challenger_p=p,
                            bid=final.kalshi_yes_bid,ask=final.kalshi_yes_ask,
                            fusion_hash=final.fusion_hash or "NONE"))
    info=dict(status="SAVED_LIVE_HISTORICAL_REPLAY_ONLY",counts=dict(counts),
              incumbent_bundle_sha256=bundle.bundle_sha256,
              prospective=False,promotion_allowed=False)
    if records:
        info.update(comparison=compare_probabilities(
            np.array([r["label"] for r in records]),
            np.array([r["challenger_p"] for r in records]),
            np.array([r["incumbent_p"] for r in records]),threshold=m["threshold"]),
            incumbent_actual_policy=_policy(records,"incumbent"),
            candidate_replay_policy=_policy(records,"challenger"),
            quote_proxy={k:_quote_proxy(records,k,None) for k in ("incumbent","challenger")},
            fusion_identities=dict(Counter(r["fusion_hash"] for r in records)))
    return info


def run(root,max_markets=0):
    from .live import load_default_bundle
    root=Path(root).resolve()
    if max_markets<0:
        raise ValueError("invalid maximum market count")
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    result=dict(status="HISTORICAL_COMPARISON_ONLY",candidate_sha256=frozen.metadata["sha256"],
                incumbent_sha256=bundle.bundle_sha256,threshold=frozen.metadata["threshold"],
                production_changed=False,promotion_allowed=False,protected_lockbox_used=False)
    try:
        result["reserved_history"]=_historical_replay(root,frozen,bundle,max_markets=max_markets)
    except (OSError,ValueError,RuntimeError,KeyError) as exc:
        result["reserved_history"]={"status":"REPLAY_UNAVAILABLE","reason":str(exc)}
    result["saved_live_history"]=_saved_live_replay(root,frozen,bundle)
    return result


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--max-markets",type=int,default=0,
                        help="limit reserved replay to latest N markets; 0 means all")
    args=parser.parse_args()
    print(json.dumps(run(args.root,args.max_markets),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
