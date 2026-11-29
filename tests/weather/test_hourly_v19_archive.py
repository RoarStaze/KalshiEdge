from datetime import datetime,timedelta,timezone
import pytest
from kalshi_edge.weather.hourly_v19_archive import parse_mos,parse_asos,make_evidence,score_group

T=datetime(2026,11,28,12,tzinfo=timezone.utc)
IDS=("KAAA1M","KBBB1M","KCCC1M")
CFG={"version":"a","effective_at_ms":int((T-timedelta(days=1)).timestamp()*1000),
     "published_at_ms":int((T-timedelta(days=1)).timestamp()*1000),
     "stations":[{"station_id":s,"weight":w,"offset_c":0.} for s,w in zip(IDS,(.5,.3,.2))],"city_reference_c":0.}
def row(t=T):
    return dict(target_utc=t.isoformat(),asof=(t-timedelta(minutes=30)).isoformat(),
        checked_at=(t+timedelta(minutes=10)).isoformat(),source_config_version="a",
        current=50.,mean=51.,sigma=1.2,p=.7,strike=51.,actual=50.,outcome=0)
def test_archive_parses_real_schema_and_rejects_wrong_identity():
    raw="station,model,runtime,ftime,tmp\nKAAA,LAV,2026-11-28 09:00:00,2026-11-28 12:00:00,50.0\n"
    assert parse_mos(raw,"KAAA")[T][T-timedelta(hours=3)]==50.
    with pytest.raises(ValueError):
        parse_mos(raw,"KBBB")
    obs=parse_asos("station,valid,tmpf\nAAA,2026-11-28 11:00,49.0\n",{"KAAA"})
    assert obs["KAAA"]==[(T-timedelta(hours=1),49.)]

def test_cutoff_excludes_later_model_and_observation():
    mos={s[:-2]:{T:{T-timedelta(hours=3):50.,T-timedelta(hours=1):90.}} for s in IDS}
    obs={s[:-2]:[(T-timedelta(hours=1),49.),(T-timedelta(minutes=31),99.)] for s in IDS}
    e=make_evidence(row(),[CFG],mos,obs)
    assert e["fields"]["LAMP"]["run"]==(T-timedelta(hours=3)).isoformat()
    assert all(len(v)==1 and v[0]["temp_f"]==49. for v in e["observations"].values())
    del mos["KAAA"][T][T-timedelta(hours=3)]
    with pytest.raises(ValueError,match="NO_COMPLETE"):
        make_evidence(row(),[CFG],mos,obs)

def test_fixed_and_selected_models_use_same_final_rows():
    rows=[]
    for i in range(150):
        r=row(T+timedelta(hours=i))
        rows.append((r,dict(mean_f=50.,sigma_f=1.,observed_weight=1.)))
    result=score_group(rows)
    assert result["status"]=="RESEARCH_SCORED"
    assert result["incumbent"]["hours"]==result["fixed_v19"]["hours"]==result["selected_blend"]["hours"]==30
    assert result["selected_blend"]["brier"]<result["incumbent"]["brier"]
    assert result["eligible_for_live_promotion"] is False


def test_v20_selection_never_uses_final_labels():
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        # Both agreement and disagreement occur before every cutoff.
        r.update(current=50.,mean=51.,sigma=1.,p=.5,strike=51.,
                 actual=52.,outcome=1)
        pred=dict(mean_f=52. if i%2==0 else 48.,sigma_f=.5,observed_weight=1.)
        pairs.append((r,pred))
    first=score_group(pairs)
    assert first["v20_regime"]["selected_final"]["hours"]==36
    assert first["v20_regime"]["selected"]=="REGIME"
    changed=[]
    for i,(r,pred) in enumerate(pairs):
        changed.append((dict(r,actual=49.,outcome=0) if i>=144 else r,pred))
    second=score_group(changed)
    a,b=first["v20_regime"],second["v20_regime"]
    assert a["fit"]==b["fit"]
    assert a["selected"]==b["selected"]
    assert a["validation_regime"]==b["validation_regime"]
    assert a["selected_final"]["brier"]!=b["selected_final"]["brier"]
    assert a["eligible_for_live_promotion"] is False


def test_v21_keeps_identical_holdout_and_never_selects_using_final_labels():
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        r.update(current=50.,mean=49.,sigma=1.,p=.2,strike=51.,actual=52.,outcome=1)
        pred=dict(mean_f=49.,sigma_f=1.,observed_weight=1.,v21_delta_f=2.)
        pairs.append((r,pred))
    first=score_group(pairs)
    a=first["v21_tendency"]
    assert a["selected"]=="TENDENCY"
    assert a["selected_final"]["hours"]==first["v20_regime"]["selected_final"]["hours"]==36
    changed=[(dict(r,actual=49.,outcome=0) if i>=144 else r,pred)
             for i,(r,pred) in enumerate(pairs)]
    b=score_group(changed)["v21_tendency"]
    assert a["selected"]==b["selected"]
    assert a["fitted_weight"]==b["fitted_weight"]
    assert a["validation_tendency"]==b["validation_tendency"]
    assert a["selected_final"]["brier"]!=b["selected_final"]["brier"]
    assert a["eligible_for_live_promotion"] is False


def test_v22_missing_fields_fall_back_and_holdout_labels_do_not_change_selection():
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        r.update(current=50.,mean=49.,sigma=1.,p=.2,strike=51.,actual=52.,outcome=1)
        p=dict(mean_f=49.,sigma_f=1.,observed_weight=1.,v21_delta_f=-1.,
               v22_deltas={"HRRR":2.,"NBM":1.5} if i%10 else {})
        pairs.append((r,p))
    a=score_group(pairs)
    v=a["v22_nwp"]
    assert v["selected"]!="V21"
    assert v["selected_final"]["hours"]==a["v21_tendency"]["selected_final"]["hours"]==36
    assert v["selected_final"]["brier"]<a["v21_tendency"]["selected_final"]["brier"]
    changed=[(dict(r,actual=49.,outcome=0) if i>=144 else r,p)
             for i,(r,p) in enumerate(pairs)]
    b=score_group(changed)["v22_nwp"]
    assert v["fit"]==b["fit"]
    assert v["selected"]==b["selected"]
    assert v["validation_nwp"]==b["validation_nwp"]
    assert v["eligible_for_live_promotion"] is False


def test_fast_mode_cache_hit_never_calls_historical_network(tmp_path,monkeypatch):
    import hashlib
    import kalshi_edge.weather.hourly_v19_archive as archive
    from kalshi_edge.weather.hourly_v23_fast import canonical,write_pairs
    start=T-timedelta(days=1)
    identity=dict(start=start.isoformat(),end=T.isoformat(),cities=["chicago"],leads=[30],
                  feature_version="V23_ASOS_LAMP_V1")
    path=tmp_path/"fast_pairs_v23"/(hashlib.sha256(canonical(identity).encode()).hexdigest()+".json")
    write_pairs(path,identity,{"metadata":{"source_errors":{}},"groups":[
        {"meta":{"city":"chicago","lead_minutes":30},"pairs":[]}]})
    def forbidden(*args,**kwargs):
        raise AssertionError("NETWORK_OR_RECONSTRUCTION")
    monkeypatch.setattr(archive,"run_market_backtest",forbidden)
    result=archive.run(None,cities=("chicago",),start=start,end=T,leads=(30,),
                       cache_dir=tmp_path,offline=True)
    assert result["pair_cache"]=="HIT"
    assert result["matched_hours"]==0


def test_v23_observation_trend_selection_is_independent_of_final_labels():
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        r.update(current=50.,mean=49.,sigma=1.,p=.2,strike=51.,actual=52.,outcome=1)
        p=dict(mean_f=49.,sigma_f=1.,observed_weight=1.,
               v21_delta_f=-1.,v23_obs_delta_f=2.)
        pairs.append((r,p))
    first=score_group(pairs)
    a=first["v23_fast"]
    assert a["selected"]!="V21"
    assert a["selected_final"]["hours"]==first["v21_tendency"]["selected_final"]["hours"]==36
    assert a["selected_final"]["brier"]<first["v21_tendency"]["selected_final"]["brier"]
    changed=[(dict(r,actual=49.,outcome=0) if i>=144 else r,p)
             for i,(r,p) in enumerate(pairs)]
    b=score_group(changed)["v23_fast"]
    assert a["fit"]==b["fit"] and a["selected"]==b["selected"]
    assert a["validation_fast"]==b["validation_fast"]
    assert a["selected_final"]["brier"]!=b["selected_final"]["brier"]


def test_fast_baseline_resumes_completed_cities(tmp_path,monkeypatch):
    import kalshi_edge.weather.hourly_v19_archive as archive
    calls=[]
    def baseline(client,*,cities,leads,archive_ensemble_rows,**kwargs):
        city=cities[0]
        calls.append(city)
        failed=city=="nyc" and calls.count(city)==1
        return {"groups":[dict(city=city,lead_minutes=lead,
            status="HISTORICAL_SOURCE_UNAVAILABLE" if failed else "HISTORICAL_RECONSTRUCTION_SCORED",
            reason="simulated timeout" if failed else "") for lead in leads]}
    monkeypatch.setattr(archive,"run_market_backtest",baseline)
    monkeypatch.setattr(archive.Archive,"get",lambda *a:"{}")
    monkeypatch.setattr(archive,"parse_calibrations",lambda *a:[])
    args=dict(cities=("chicago","nyc"),start=T-timedelta(days=1),end=T,
              leads=(30,),cache_dir=tmp_path,fast=True)
    first=archive.run(None,**args)
    assert first["status"]=="FAST_REPLAY_INCOMPLETE"
    assert "BASELINE:nyc:30" in first["source_errors"]
    second=archive.run(None,**args)
    assert calls==["chicago","nyc","nyc"]
    assert "BASELINE:nyc:30" not in second["source_errors"]


def test_v24_residual_selection_uses_training_and_validation_not_final():
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        r.update(current=50.,mean=50.,sigma=1.,p=.15865525393145707,
                 strike=51.,actual=52.,outcome=1)
        p=dict(mean_f=50.,sigma_f=1.,observed_weight=1.,
               v21_delta_f=0.,v23_obs_delta_f=0.)
        pairs.append((r,p))
    a=score_group(pairs)
    first=a["v24_residual"]
    assert first["selected"]=="ROBUST_RIDGE"
    assert first["selected_final"]["hours"]==a["v23_fast"]["selected_final"]["hours"]==36
    assert first["selected_final"]["brier"]<a["v23_fast"]["selected_final"]["brier"]
    changed=[(dict(r,actual=48.,outcome=0) if i>=144 else r,p)
             for i,(r,p) in enumerate(pairs)]
    second=score_group(changed)["v24_residual"]
    assert first["fit"]==second["fit"]
    assert first["selected"]==second["selected"]
    assert first["validation_residual"]==second["validation_residual"]
    assert first["selected_final"]["brier"]!=second["selected_final"]["brier"]
    assert first["eligible_for_live_promotion"] is False


def test_offline_requires_cache_and_cannot_reconstruct(tmp_path,monkeypatch):
    import kalshi_edge.weather.hourly_v19_archive as archive
    def forbidden(*args,**kwargs):
        raise AssertionError("NETWORK_OR_RECONSTRUCTION")
    monkeypatch.setattr(archive,"run_market_backtest",forbidden)
    with pytest.raises(ValueError,match="OFFLINE_FEATURE_CACHE_MISS"):
        archive.run(None,cities=("chicago",),start=T-timedelta(days=1),end=T,
                    leads=(30,),cache_dir=tmp_path,offline=True)


def test_v25_preserves_final_cohort_and_calibration_is_training_only():
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        r.update(current=50.,mean=50.,sigma=1.,p=.15865525393145707,
                 strike=51.,actual=52.,outcome=1)
        p=dict(mean_f=50.,sigma_f=1.,observed_weight=1.,
               v21_delta_f=0.,v23_obs_delta_f=0.)
        pairs.append((r,p))
    report=score_group(pairs)
    a=report["v25_distribution"]
    assert a["fit"]["n"]>=24
    assert a["selected_final"]["hours"]==report["v24_residual"]["selected_final"]["hours"]==36
    changed=[(dict(r,actual=48.,outcome=0) if i>=144 else r,p)
             for i,(r,p) in enumerate(pairs)]
    b=score_group(changed)["v25_distribution"]
    assert a["fit"]==b["fit"]
    assert a["selected"]==b["selected"]
    assert a["validation_distribution"]==b["validation_distribution"]
    assert a["eligible_for_live_promotion"] is False


def test_v26_pooled_preserves_cohort_and_ignores_heldout_labels():
    from kalshi_edge.weather.hourly_v26_pooled import training_pool
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        r.update(current=50.,mean=50.,sigma=1.,p=.5,strike=50.,
                 actual=52.,outcome=1)
        p=dict(mean_f=50.,sigma_f=1.,observed_weight=1.,
               v21_delta_f=1.,v23_obs_delta_f=1.)
        pairs.append((r,p))
    def compare(data):
        groups=[dict(meta=dict(city=c,lead_minutes=30),pairs=data)
                for c in ("chicago","miami")]
        return score_group(data,pool=training_pool(groups),city="chicago",lead=30)
    a=compare(pairs)
    changed=[(dict(r,actual=48.,outcome=0) if i>=144 else r,p)
             for i,(r,p) in enumerate(pairs)]
    b=compare(changed)
    v=a["v26_pooled"];w=b["v26_pooled"]
    assert v["fit"]["status"]=="FITTED"
    assert v["selected_final"]["hours"]==a["v25_distribution"]["selected_final"]["hours"]==36
    assert v["fit"]==w["fit"] and v["selected"]==w["selected"]
    assert v["validation_pooled"]==w["validation_pooled"]
    assert v["eligible_for_live_promotion"] is False


def test_v27_nonlinear_keeps_v26_cohort_and_does_not_fit_final_labels():
    from kalshi_edge.weather.hourly_v26_pooled import training_pool
    from kalshi_edge.weather.hourly_v27_nonlinear import balanced_metrics
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        lamp=float(i%9-4)
        actual=50.+.2*lamp**2
        r.update(current=50.,mean=50.,sigma=1.,p=.5,strike=51.,
                 actual=actual,outcome=int(actual>=51.))
        p=dict(mean_f=50.,sigma_f=1.,observed_weight=1.,
               v21_delta_f=lamp,v23_obs_delta_f=0.)
        pairs.append((r,p))
    def compare(data):
        groups=[dict(meta=dict(city=c,lead_minutes=30),pairs=data)
                for c in ("chicago","miami")]
        return score_group(data,pool=training_pool(groups),city="chicago",lead=30)
    first=compare(pairs)
    a=first["v27_nonlinear"]
    changed=[(dict(r,actual=48.,outcome=0) if i>=144 else r,p)
             for i,(r,p) in enumerate(pairs)]
    b=compare(changed)["v27_nonlinear"]
    assert a["fit"]==b["fit"] and a["selected"]==b["selected"]
    assert a["validation_nonlinear"]==b["validation_nonlinear"]
    assert a["selected_final"]["hours"]==first["v26_pooled"]["selected_final"]["hours"]==36
    audit=balanced_metrics(a["paired_settlement_rows"])
    assert audit["unique_settlements"]==audit["pairs"]==36
    assert audit["old"]["accuracy"]==pytest.approx(first["v26_pooled"]["selected_final"]["accuracy"])
    assert audit["new"]["brier"]==pytest.approx(a["selected_final"]["brier"])
    assert a["eligible_for_live_promotion"] is False


def test_v28_direct_preserves_final_cohort_and_training_cutoff():
    from kalshi_edge.weather.hourly_v26_pooled import training_pool
    from kalshi_edge.weather.hourly_v27_nonlinear import balanced_metrics
    pairs=[]
    for i in range(180):
        r=row(T+timedelta(hours=i))
        lamp=2. if i%2 else -2.
        actual=50.+lamp
        r.update(current=50.,mean=50.,sigma=1.,p=.5,strike=50.,
                 actual=actual,outcome=int(actual>=50.))
        p=dict(mean_f=50.,sigma_f=1.,observed_weight=1.,
               v21_delta_f=lamp,v23_obs_delta_f=0.)
        pairs.append((r,p))
    def compare(data):
        groups=[dict(meta=dict(city=c,lead_minutes=30),pairs=data)
                for c in ("chicago","miami")]
        return score_group(data,pool=training_pool(groups),city="chicago",lead=30)
    first=compare(pairs)
    a=first["v28_direct"]
    changed=[(dict(r,actual=52. if not r["outcome"] else 48.,outcome=1-r["outcome"]) if i>=144 else r,p)
             for i,(r,p) in enumerate(pairs)]
    b=compare(changed)["v28_direct"]
    assert a["fit"]["status"]=="FITTED"
    assert a["fit"]==b["fit"] and a["selected"]==b["selected"]
    assert a["validation_direct"]==b["validation_direct"]
    assert a["selected_final"]["hours"]==first["v27_nonlinear"]["selected_final"]["hours"]==36
    audit=balanced_metrics(a["paired_settlement_rows"])
    assert audit["pairs"]==36
    assert audit["old"]["brier"]==pytest.approx(first["v27_nonlinear"]["selected_final"]["brier"])
    assert audit["new"]["brier"]==pytest.approx(a["selected_final"]["brier"])
    assert a["eligible_for_live_promotion"] is False


def test_v29_walkforward_real_model_chain_uses_common_time_boundaries():
    from kalshi_edge.weather.hourly_v29_walkforward import walkforward, VERSIONS
    groups=[]
    for city in ("chicago","miami"):
        for lead in (5,30):
            pairs=[]
            for i in range(200):
                target=T+timedelta(hours=i)
                r=row(target)
                lamp=float(i%9-4)/2
                actual=50.+lamp
                r.update(asof=(target-timedelta(minutes=lead)).isoformat(),
                         current=50.,mean=50.,sigma=1.,p=.5,strike=50.,
                         actual=actual,outcome=int(actual>=50.))
                p=dict(mean_f=50.,sigma_f=1.,observed_weight=1.,
                       v21_delta_f=lamp,v23_obs_delta_f=0.)
                pairs.append((r,p))
            groups.append(dict(meta=dict(city=city,lead_minutes=lead),pairs=pairs))
    audit=walkforward(groups,score_group,full_coverage=True)
    full=audit["coverage_complete"]
    assert full["planned_pairs"]==full["scored_pairs"]==400
    assert full["fallback_pairs"]==0
    assert set(full["metrics"]["models"])==set((*VERSIONS,"V30"))
    assert audit["planned_pairs"]==audit["scored_pairs"]==400
    assert audit["metrics"]["unique_city_hours"]==200
    assert set(audit["metrics"]["models"])==set(VERSIONS)
    assert len(audit["folds"])==3
    assert audit["eligible_for_live_promotion"] is False
    for fold in audit["folds"]:
        assert fold["metrics"]["pairs"]==fold["planned_pairs"]
        assert fold["train_label_cutoff"]<=fold["validation_start"]
        assert fold["validation_label_cutoff"]<=fold["test_start"]

    from kalshi_edge.weather.hourly_v33_shadow_policy import build_policy
    artifact=build_policy(groups,score_group,"a"*64)
    assert artifact["parity"]["pairs"]==audit["folds"][-1]["planned_pairs"]==160
    assert artifact["parity"]["max_abs_probability_error"]<=1e-12
    assert artifact["live_ready"] is False
    assert artifact["real_orders_enabled"] is False
