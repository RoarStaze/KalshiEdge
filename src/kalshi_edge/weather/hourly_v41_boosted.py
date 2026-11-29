"""V41: small regularized gradient-boosted temperature residual trees."""
from collections import Counter
import math
from .hourly_v26_pooled import features, stamp, finite, clip


def tree_features(city,lead,row,pred):
    x=features(city,lead,row,pred)
    if x is None:return None
    return (*x[1:],row['current']/20.,row['sigma'],row['mean']-row['current'])


def fit_boosted(pool,cutoff):
    import numpy as np
    samples=[];seen=set()
    for city,lead,r,p in pool:
        target=stamp(r['target_utc']);checked=stamp(r['checked_at'])
        if not stamp(r['asof'])<target<=checked:raise ValueError('INVALID_BOOSTED_CHRONOLOGY')
        if checked>cutoff:continue
        key=(city,lead,target)
        if key in seen:raise ValueError('DUPLICATE_BOOSTED_DONOR')
        seen.add(key)
        x=tree_features(city,lead,r,p)
        if x is not None and finite(r.get('actual'),-129,159):
            samples.append(((city,target),x,clip((r['actual']-r['mean'])/r['sigma'],-6.,6.)))
    counts=Counter(e for e,_,_ in samples)
    fit=dict(train_rows=len(samples),unique_settlements=len(counts),cutoff=cutoff.isoformat())
    if len(counts)<48:return dict(fit,status='INSUFFICIENT_EVIDENCE')
    X=np.asarray([x for _,x,_ in samples]);y=np.asarray([v for _,_,v in samples]);w=np.asarray([1/counts[e] for e,_,_ in samples])
    intercept=float(w@ y/(w.sum()+8.));pred=np.full(len(y),intercept)
    # Fixed quantile grid and regularization; no test-driven hyperparameter search.
    splits=[];masks=[]
    for j in range(X.shape[1]):
        col=X[:,j];unique=np.unique(col)
        if len(unique)<2:continue
        if len(unique)<=8:thresholds=(unique[:-1]+unique[1:])/2
        else:thresholds=np.unique(np.quantile(col,np.arange(1,8)/8))
        for threshold in thresholds:
            left=col<=threshold
            if w[left].sum()>=8 and w[~left].sum()>=8:
                splits.append((j,float(threshold)));masks.append(left)
    trees=[]
    if masks:
        M=np.asarray(masks,dtype=float);wl=M@w;wr=w.sum()-wl
        for _ in range(40):
            gradient=np.clip(y-pred,-1.5,1.5);weighted=w*gradient
            gl=M@weighted;gr=weighted.sum()-gl
            gain=gl**2/(wl+6)+gr**2/(wr+6)-weighted.sum()**2/(w.sum()+6)
            k=int(np.argmax(gain))
            if gain[k]<=1e-8:break
            left=float(.12*gl[k]/(wl[k]+6));right=float(.12*gr[k]/(wr[k]+6))
            j,t=splits[k];trees.append((j,t,left,right));pred+=np.where(M[k]>0,left,right)
    # Conservative shrinkage towards original uncertainty; residuals are in-fit.
    sigma=clip(math.sqrt((float(w@((y-pred)**2))+48)/(len(counts)+48)),.65,2.)
    return dict(fit,status='FITTED',intercept=intercept,trees=trees,sigma_scale=sigma)


def boosted_probability(city,lead,row,pred,fit):
    if fit.get('status')!='FITTED':return None
    x=tree_features(city,lead,row,pred)
    if x is None or not finite(row.get('strike'),-129,159):return None
    residual=fit['intercept']+sum(left if x[j]<=t else right for j,t,left,right in fit['trees'])
    mean=clip(row['mean']+clip(residual*row['sigma'],-6.,6.),-129,159)
    sigma=max(.05,row['sigma']*fit['sigma_scale'])
    return .5*math.erfc((row['strike']-mean)/(math.sqrt(2)*sigma))
