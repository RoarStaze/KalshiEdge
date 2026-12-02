"""V11 temporal sequence research on verified pre-480s checkpoints."""
from __future__ import annotations

import argparse
from collections import defaultdict
import copy
import json
from pathlib import Path
import sys

import numpy as np

from .platonic import _logit,_metrics,research_folds
from .xgb_v4 import split_calibration,choose_gate,gate_metrics
from .xgb_v5 import FILENAME,load_frozen
from .xgb_v5_historical import development_count,replay_frozen
from .xgb_v8 import _summaries
from .leakage import audit_dataset_rows

CHECKPOINTS=(840,780,720,660,600,540,480)
NS=1_000_000_000
SEED=73115
NEURAL=("snapshot_gru","gru","tcn","attention")


def _group(row):
    return row.split_group_id or row.market_ticker


def assemble_sequences(rows,names):
    rows=tuple(rows)
    if not rows or not audit_dataset_rows(rows).passed:
        raise ValueError("sequence leakage or identity audit failed")
    groups=defaultdict(list)
    for row in rows:
        groups[_group(row)].append(row)
    sequences=[]
    finals=[]
    for group in groups.values():
        ordered=sorted(group,key=lambda r:r.checkpoint_ts_ns)
        if (tuple(r.features["seconds_remaining"] for r in ordered)!=CHECKPOINTS
            or any(r.checkpoint_ts_ns+(s*NS)!=ordered[-1].checkpoint_ts_ns+480*NS
                   for r,s in zip(ordered,CHECKPOINTS))):
            raise ValueError("missing, duplicate or mistimed sequence checkpoint")
        sequences.append([[r.features[k] for k in names] for r in ordered])
        finals.append(ordered[-1])
    indices=sorted(range(len(finals)),key=lambda i:finals[i].checkpoint_ts_ns)
    a=np.asarray(sequences,dtype=np.float32)[indices]
    finals=[finals[i] for i in indices]
    if not np.isfinite(a).all() or any(a.checkpoint_ts_ns>=b.checkpoint_ts_ns for a,b in zip(finals,finals[1:])):
        raise ValueError("invalid sequence values or market chronology")
    return a,finals


def load_sequences(root,frozen):
    """Read one checkpoint at a time to bound peak memory; preserve exact V5 prefix."""
    import pyarrow.parquet as pq
    from .training import _verified_dataset_metadata,_metadata_groups,_previous_lockbox_end_ts_ns,_table_to_rows

    path,_,_,names,hashes=_verified_dataset_metadata(root)
    m=frozen.metadata
    groups=_metadata_groups(path)
    end=_previous_lockbox_end_ts_ns(root)
    if (end is None or hashes["derived/features.parquet"]!=m["dataset_sha256"]
        or list(names)!=m["feature_names"] or max(g[2] for g in groups)+900*NS!=m["trained_through_ns"]):
        raise ValueError("exact frozen historical dataset could not be verified")
    allowed={g[0] for g in groups if g[2]<=end}
    if not allowed:
        raise ValueError("no consumed history")
    cutoff=max(g[2] for g in groups if g[0] in allowed)
    if any(g[1]<=cutoff for g in groups if g[0] not in allowed):
        raise ValueError("consumed/protected group overlap")
    columns=["market_ticker","market_date","split_group_id","checkpoint_ts_ns","label_yes",*names]
    columns.extend(k for k in pq.read_schema(path).names if k.startswith("source_ts__"))

    def read(checkpoint):
        table=pq.read_table(path,columns=columns,filters=[
            ("checkpoint_ts_ns","<=",cutoff),("seconds_remaining","=",float(checkpoint))])
        rows=sorted((r for r in _table_to_rows(table,names) if _group(r) in allowed),
                    key=lambda r:r.checkpoint_ts_ns)
        if not rows or not audit_dataset_rows(rows).passed or len({_group(r) for r in rows})!=len(rows):
            raise ValueError("checkpoint integrity failure")
        return rows

    finals=read(480)
    n=development_count(m)
    if len(finals)<=n or any(a.checkpoint_ts_ns>=b.checkpoint_ts_ns for a,b in zip(finals,finals[1:])):
        raise ValueError("invalid historical prefix")
    data=np.empty((len(finals),len(CHECKPOINTS),len(names)),dtype=np.float32)
    for j,s in enumerate(CHECKPOINTS):
        print(f"V11: verify {s}s checkpoint",file=sys.stderr,flush=True)
        rows=finals if s==480 else read(s)
        if len(rows)!=len(finals):
            raise ValueError("incomplete sequence cohort; no padding or silent exclusions")
        for i,(row,final) in enumerate(zip(rows,finals)):
            if (_group(row)!=_group(final) or row.market_ticker!=final.market_ticker
                or row.market_date!=final.market_date or row.label_yes!=final.label_yes
                or row.checkpoint_ts_ns+s*NS!=final.checkpoint_ts_ns+480*NS):
                raise ValueError("sequence alignment mismatch")
            data[i,j]=[row.features[k] for k in names]
        del rows
    if not np.isfinite(data).all():
        raise ValueError("nonfinite sequence")
    return data,finals,n,names


def normalize(x,fit):
    x=np.asarray(x,dtype=np.float32)
    fit=np.asarray(fit,dtype=int)
    if x.ndim!=3 or x.shape[1]!=len(CHECKPOINTS) or not np.isfinite(x).all() or not len(fit):
        raise ValueError("invalid sequence matrix")
    mean=x[fit].mean(axis=(0,1),dtype=np.float64).astype(np.float32)
    scale=x[fit].std(axis=(0,1),dtype=np.float64).astype(np.float32)
    scale=np.where(scale>1e-6,scale,1.).astype(np.float32)
    return np.clip((x-mean)/scale,-8,8),mean,scale


def _torch(device,threads):
    try:
        import torch
    except ImportError as exc:
        raise RuntimeError("V11 requires optional PyTorch; install torch in the existing research environment") from exc
    if device=="auto":
        device="cuda" if torch.cuda.is_available() else "cpu"
    if device not in ("cpu","cuda") or (device=="cuda" and not torch.cuda.is_available()):
        raise ValueError("requested PyTorch device unavailable")
    torch.set_num_threads(threads)
    return torch,device


def _network(torch,kind,width):
    nn=torch.nn
    hidden=32
    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.kind=kind
            self.embed=nn.Sequential(nn.Linear(width,hidden),nn.LayerNorm(hidden),nn.GELU())
            if kind in ("gru","snapshot_gru"):
                self.core=nn.GRU(hidden,hidden,batch_first=True)
            elif kind=="tcn":
                self.conv1=nn.Conv1d(hidden,hidden,3,dilation=1)
                self.conv2=nn.Conv1d(hidden,hidden,3,dilation=2)
            elif kind=="attention":
                self.pos=nn.Parameter(torch.zeros(1,len(CHECKPOINTS),hidden))
                nn.init.normal_(self.pos,std=.02)
                self.core=nn.MultiheadAttention(hidden,4,batch_first=True,dropout=.1)
                self.norm=nn.LayerNorm(hidden)
            else:
                raise ValueError("unknown neural architecture")
            self.head=nn.Sequential(nn.LayerNorm(hidden),nn.Dropout(.1),nn.Linear(hidden,1))
        def forward(self,x):
            if self.kind=="snapshot_gru":
                x=x[:,-1:,:].expand(-1,len(CHECKPOINTS),-1)
            a=self.embed(x)
            if self.kind in ("gru","snapshot_gru"):
                h=self.core(a)[0][:,-1]
            elif self.kind=="tcn":
                a=a.transpose(1,2)
                f=torch.nn.functional
                a=a+f.gelu(self.conv1(f.pad(a,(2,0))))
                a=a+f.gelu(self.conv2(f.pad(a,(4,0))))
                h=a[:,:,-1]
            else:
                a=a+self.pos
                mask=torch.triu(torch.ones(len(CHECKPOINTS),len(CHECKPOINTS),dtype=torch.bool,device=a.device),diagonal=1)
                h=self.norm(a+self.core(a,a,a,attn_mask=mask,need_weights=False)[0])[:,-1]
            return self.head(h).squeeze(-1)
    return Net()


def _predict_nn(torch,model,x,device,batch_size):
    model.eval()
    with torch.inference_mode():
        return np.concatenate([torch.sigmoid(model(torch.as_tensor(x[i:i+batch_size],
                dtype=torch.float32,device=device))).cpu().numpy()
                for i in range(0,len(x),batch_size)]).astype(float)


def _train_nn(torch,kind,x,y,enc,tune,*,device,epochs,batch_size):
    torch.manual_seed(SEED)
    if device=="cuda":
        torch.cuda.manual_seed_all(SEED)
    model=_network(torch,kind,x.shape[2]).to(device)
    opt=torch.optim.AdamW(model.parameters(),lr=.001,weight_decay=.01)
    loss_fn=torch.nn.BCEWithLogitsLoss()
    rng=np.random.default_rng(SEED)
    best=None
    best_loss=float("inf")
    best_epoch=0
    for epoch in range(epochs):
        model.train()
        order=rng.permutation(enc)
        for i in range(0,len(order),batch_size):
            ids=order[i:i+batch_size]
            a=torch.as_tensor(x[ids],dtype=torch.float32,device=device)
            b=torch.as_tensor(y[ids],dtype=torch.float32,device=device)
            opt.zero_grad(set_to_none=True)
            loss=loss_fn(model(a),b)
            if not torch.isfinite(loss):
                raise ValueError("nonfinite neural loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
            opt.step()
        p=_predict_nn(torch,model,x[tune],device,batch_size)
        score=float(np.mean((p-y[tune])**2))
        if score<best_loss-1e-7:
            best_loss=score
            best_epoch=epoch+1
            best=copy.deepcopy(model.state_dict())
        elif epoch+1-best_epoch>=4:
            break
    if best is None:
        raise ValueError("neural fitting failed")
    model.load_state_dict(best)
    return model,dict(best_epoch=best_epoch,tuning_brier=best_loss,parameters=sum(p.numel() for p in model.parameters()))


def _raw(stage,x):
    torch,device,bs,mean,scale,trees,models,_,_,_=stage
    a=np.clip((np.asarray(x,dtype=np.float32)-mean)/scale,-8,8)
    result={"binary_xgb":trees[0].predict_proba(x[:,-1,:])[:,1].astype(float),
            "flattened_xgb":trees[1].predict_proba(x.reshape(len(x),-1))[:,1].astype(float)}
    result.update({k:_predict_nn(torch,m,a,device,bs) for k,m in models.items()})
    return result


def _fit(x,y,enc,tune,cal,gate,*,epochs,threads,device,batch_size):
    from sklearn.linear_model import LogisticRegression
    from xgboost import XGBClassifier
    torch,device=_torch(device,threads)
    a,mean,scale=normalize(x,enc)
    params=dict(n_estimators=160,max_depth=4,learning_rate=.035,min_child_weight=20,
                reg_lambda=12.,subsample=.85,colsample_bytree=.85,tree_method="hist",
                n_jobs=threads,random_state=SEED,eval_metric="logloss")
    trees=(XGBClassifier(**params).fit(x[enc,-1,:],y[enc]),
           XGBClassifier(**params).fit(x[enc].reshape(len(enc),-1),y[enc]))
    models={}
    training={}
    for kind in NEURAL:
        models[kind],training[kind]=_train_nn(torch,kind,a,y,enc,tune,device=device,
                                             epochs=epochs,batch_size=batch_size)
    stage=(torch,device,batch_size,mean,scale,trees,models,{},training,{})
    pc,pg=_raw(stage,x[cal]),_raw(stage,x[gate])
    calibrators={k:LogisticRegression(max_iter=500).fit(_logit(p).reshape(-1,1),y[cal]) for k,p in pc.items()}
    thresholds={k:choose_gate(y[gate],calibrators[k].predict_proba(_logit(p).reshape(-1,1))[:,1])["threshold"]
                for k,p in pg.items()}
    return (*stage[:7],calibrators,training,thresholds)


def _score(stage,x):
    return {k:stage[7][k].predict_proba(_logit(p).reshape(-1,1))[:,1]
            for k,p in _raw(stage,x).items()}


def run_experiment(x,y,*,epochs=15,threads=4,device="auto",batch_size=256):
    x,y=np.asarray(x,dtype=np.float32),np.asarray(y)
    if (x.ndim!=3 or x.shape[1]!=len(CHECKPOINTS) or y.shape!=(len(x),)
        or not np.isfinite(x).all() or not np.isin(y,[0,1]).all() or min(epochs,threads,batch_size)<1):
        raise ValueError("invalid sequence experiment inputs")
    pooled={}
    labels=[]
    reports=[]
    for enc,tune,cal,val in research_folds(len(y)):
        calibration,gate=split_calibration(cal)
        print(f"V11: fold {len(reports)+1}/3, fitting {len(enc)} markets",file=sys.stderr,flush=True)
        stage=_fit(x,y,enc,tune,calibration,gate,epochs=epochs,threads=threads,
                   device=device,batch_size=batch_size)
        values=_score(stage,x[val])
        for k,p in values.items():
            pooled.setdefault(k,[]).extend(p)
        labels.extend(y[val])
        reports.append(dict(fit=len(enc),tuning=len(tune),calibration=len(calibration),gate=len(gate),
                            validation=len(val),device=stage[1],training=stage[8],thresholds=stage[-1],
                            metrics={k:_metrics(y[val],p) for k,p in values.items()},
                            gate_metrics={k:gate_metrics(y[val],p,stage[-1][k]) for k,p in values.items()}))
    values={k:np.asarray(v) for k,v in pooled.items()}
    labels=np.asarray(labels)
    from .platonic_v2 import paired_block_delta
    return dict(status="HISTORICAL_DEVELOPMENT_ONLY",promotion_allowed=False,
                evaluated_markets=len(labels),folds=reports,
                paired_gru_vs_same_capacity_snapshot=paired_block_delta(labels,values["gru"],values["snapshot_gru"]),
                **_summaries(labels,values,"binary_xgb"))


def run(root,*,epochs=15,threads=4,device="auto",batch_size=256):
    from .live import load_default_bundle
    from .evaluate import _predict_bundle_candidate,_holdout_executor
    root=Path(root).resolve()
    _torch(device,threads)
    frozen=load_frozen(root/FILENAME)
    bundle=load_default_bundle(root)
    x,rows,n,names=load_sequences(root,frozen)
    y=np.asarray([r.label_yes for r in rows])
    development=run_experiment(x[:n],y[:n],epochs=epochs,threads=threads,device=device,batch_size=batch_size)
    w=n//10
    enc=np.arange(n-3*w-4)
    tune=np.arange(n-3*w,n-2*w-4)
    cal,gate=split_calibration(np.arange(n-2*w,n))
    print("V11: final historical refit and actual incumbent replay",file=sys.stderr,flush=True)
    stage=_fit(x[:n],y[:n],enc,tune,cal,gate,epochs=epochs,threads=threads,
               device=device,batch_size=batch_size)
    tail=rows[n:]
    with _holdout_executor() as executor:
        q=np.asarray(_predict_bundle_candidate(bundle,tail,structural_executor=executor,gpu_backends={}))
    values=_score(stage,x[n:])
    values.update(incumbent=q,v5=replay_frozen(frozen,tail))
    historical=dict(**_summaries(y[n:],values,"incumbent"),scored_markets=len(tail),
                    frozen_gate={k:gate_metrics(y[n:],values[k],t) for k,t in stage[-1].items()},
                    live_fusion_replayed=False)
    mask=np.asarray([r.checkpoint_ts_ns>bundle.boundaries.calibration_end_ts_ns for r in tail])
    if mask.any():
        historical["after_incumbent_calibration"]=_summaries(y[n:][mask],{k:v[mask] for k,v in values.items()},"incumbent")
    return dict(status="HISTORICAL_RESEARCH_ONLY",promotion_allowed=False,production_changed=False,
                protected_lockbox_used=False,device=stage[1],epochs=epochs,checkpoints=list(CHECKPOINTS),
                development_markets=n,feature_count=len(names),development=development,
                final_training=stage[8],reserved_history=historical,
                saved_live_history=dict(status="UNAVAILABLE_FULL_SEQUENCE",
                    reason="Saved 480s snapshots do not prove earlier checkpoints; no synthetic history replayed"),
                dataset_sha256=frozen.metadata["dataset_sha256"],v5_sha256=frozen.metadata["sha256"],
                incumbent_sha256=bundle.bundle_sha256)


def main():
    from .config import BootstrapSettings
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,default=BootstrapSettings().bootstrap_dir)
    parser.add_argument("--epochs",type=int,default=15)
    parser.add_argument("--threads",type=int,default=4)
    parser.add_argument("--batch-size",type=int,default=256)
    parser.add_argument("--device",choices=("auto","cpu","cuda"),default="auto")
    args=parser.parse_args()
    print(json.dumps(run(args.root,epochs=args.epochs,threads=args.threads,
                         device=args.device,batch_size=args.batch_size),indent=2,allow_nan=False))


if __name__=="__main__":
    main()
