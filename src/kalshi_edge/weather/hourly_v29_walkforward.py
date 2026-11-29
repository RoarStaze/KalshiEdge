"""Offline audit with common chronological boundaries across all groups."""
from collections import defaultdict
from datetime import datetime, timezone
import math
import time

VERSIONS=('V14','V19','V20','V21','V23','V24','V25','V26','V27','V28')
WINDOWS=((.30,.50,.65),(.45,.65,.80),(.60,.80,1.))


def stamp(value):
    dt=datetime.fromisoformat(value.replace('Z','+00:00'))
    if dt.utcoffset() is None:
        raise ValueError('NAIVE_WALKFORWARD_TIME')
    return dt.astimezone(timezone.utc)


def summarize(rows, versions=VERSIONS):
    events=defaultdict(list)
    seen=set()
    for r in rows:
        key=(r['city'],stamp(r['target_utc']))
        pair=(*key,r['lead_minutes'])
        if pair in seen:
            raise ValueError('DUPLICATE_WALKFORWARD_PAIR')
        seen.add(pair)
        if r['outcome'] not in (0,1) or set(r['probabilities'])!=set(versions):
            raise ValueError('INVALID_WALKFORWARD_ROW')
        for p in r['probabilities'].values():
            if type(p) not in (int,float) or not math.isfinite(p) or not 0<=p<=1:
                raise ValueError('INVALID_WALKFORWARD_PROBABILITY')
        events[key].append(r)
    if not rows:
        return dict(status='INSUFFICIENT_EVIDENCE',pairs=0,unique_city_hours=0,models={})
    models={}
    for version in versions:
        def values(r):
            p=r['probabilities'][version];y=r['outcome']
            q=max(1e-6,min(1-1e-6,p))
            return ((p-y)**2,int((p>=.5)==bool(y)),-math.log(q if y else 1-q))
        totals=[values(r) for r in rows]
        balanced=[tuple(sum(c)/len(v) for c in zip(*(values(r) for r in v))) for v in events.values()]
        m={k:sum(col)/len(rows) for k,col in zip(('brier','accuracy','log_loss'),zip(*totals))}
        m.update({k:sum(col)/len(events) for k,col in zip(('balanced_brier','balanced_accuracy','balanced_log_loss'),zip(*balanced))})
        models[version]=m
    return dict(status='RESEARCH_SCORED',pairs=len(rows),unique_city_hours=len(events),models=models)


def walkforward(groups, scorer, *, full_coverage=False, analogue=False, boosted=False, selective=False, lab=False, progress=None, state_history=None, atmosphere_history=None, official_membership=None):
    progress=progress or (lambda _: None)
    if (analogue or boosted or selective or lab) and not full_coverage:raise ValueError('ANALOGUE_REQUIRES_FULL_COVERAGE')
    tagged=[];seen=set()
    for g in groups:
        city,lead=g['meta']['city'],g['meta']['lead_minutes']
        for r,p in g['pairs']:
            t=stamp(r['target_utc']);key=(city,lead,t)
            if key in seen or not stamp(r['asof'])<t<=stamp(r['checked_at']):
                raise ValueError('DUPLICATE_OR_INVALID_WALKFORWARD_PAIR')
            seen.add(key);tagged.append((city,lead,r,p))
    times=sorted({stamp(r['target_utc']) for _,_,r,_ in tagged})
    decision_times={(city,lead,stamp(r['target_utc'])):r['asof'] for city,lead,r,p in tagged}
    folds=[];all_rows=[];planned=0;complete=[];analogue_rows=[];boosted_rows=[];lab_rows=[];temporal_rows=[];pooled_temporal_rows=[];ensemble_rows=[];trajectory_rows=[];spatial_rows=[];calibration_rows=[];stack_rows=[];state_rows=[];atmosphere_rows=[];dense_rows=[];combined_rows=[]
    if len(times)>=20:
        for fold_number,(v,s,e) in enumerate(WINDOWS,1):
            started=time.perf_counter()
            progress(f'Walk-forward fold {fold_number}/{len(WINDOWS)}: scoring existing models')
            vs,ts=times[int(v*len(times))],times[int(s*len(times))]
            stop=times[int(e*len(times))] if e<1 else None
            before_end=lambda r:stop is None or stamp(r['target_utc'])<stop
            val=[r for _,_,r,_ in tagged if vs<=stamp(r['target_utc'])<ts]
            test=[r for _,_,r,_ in tagged if ts<=stamp(r['target_utc']) and before_end(r)]
            planned+=len(test);rows=[];coverage=[];analogue_validation=[]
            tc=min(stamp(r['asof']) for r in val);sc=min(stamp(r['asof']) for r in test)
            pool=[(c,l,r,p) for c,l,r,p in tagged if stamp(r['target_utc'])<vs and stamp(r['checked_at'])<=tc]
            for g in groups:
                city,lead=g['meta']['city'],g['meta']['lead_minutes']
                pairs=[(r,p) for r,p in g['pairs'] if before_end(r)]
                expected={stamp(r['target_utc']):r['outcome'] for r,p in pairs if stamp(r['target_utc'])>=ts}
                if not expected:
                    continue
                result=scorer(pairs,pool=pool,city=city,lead=lead,boundaries=(vs,ts,tc,sc),audit=True)
                scored=result.get('walkforward_rows',[])
                if scored and (len(scored)!=len(expected) or any(r['city']!=city or r['lead_minutes']!=lead or expected.get(stamp(r['target_utc']))!=r['outcome'] for r in scored)):
                    raise ValueError('WALKFORWARD_COHORT_MISMATCH')
                rows.extend(scored)
                if analogue or boosted or selective or lab:analogue_validation.extend(result.get('v40_validation_rows',[]))
                coverage.append(dict(city=city,lead_minutes=lead,planned=len(expected),scored=len(scored),status=result.get('status','INSUFFICIENT_EVIDENCE')))
            folds.append(dict(validation_start=vs.isoformat(),test_start=ts.isoformat(),test_end_exclusive=stop.isoformat() if stop else None,train_label_cutoff=tc.isoformat(),validation_label_cutoff=sc.isoformat(),planned_pairs=len(test),metrics=summarize(rows),coverage=coverage))
            all_rows.extend(rows)
            if full_coverage:
                from .hourly_v30_coverage import complete_rows
                progress(f'Fold {fold_number}: completing sparse V30 coverage')
                filled, audit=complete_rows(groups,pool,(vs,ts,tc,sc),stop,rows,VERSIONS,summarize)
                if len(filled)!=len(test):
                    raise ValueError('INCOMPLETE_COVERAGE')
                folds[-1]['coverage_complete']=dict(audit,metrics=summarize(filled,(*VERSIONS,'V30')))
                complete.extend(filled)
                if lab:
                    progress(f'Fold {fold_number}: V43 residual model lab')
                    from .hourly_v43_lab import evaluate_lab, MODELS
                    candidate,details=evaluate_lab(groups,pool,tc,sc,analogue_validation,filled)
                    folds[-1]['v43_lab']=dict(details,metrics=summarize(candidate,(*VERSIONS,'V30',*MODELS,'V43')))
                    lab_rows.extend(candidate)
                    progress(f'Fold {fold_number}: V44 causal recent-error lab')
                    from .hourly_v44_temporal import evaluate_temporal, MODELS as TEMPORAL_MODELS
                    candidate,details=evaluate_temporal(groups,sc,analogue_validation,filled)
                    folds[-1]['v44_temporal']=dict(details,metrics=summarize(candidate,(*VERSIONS,'V30',*TEMPORAL_MODELS,'V44')))
                    temporal_rows.extend(candidate)
                    progress(f'Fold {fold_number}: V45 pooled recent-error lab')
                    from .hourly_v45_pooled_temporal import evaluate_pooled, MODELS as POOLED_TEMPORAL_MODELS
                    candidate,details=evaluate_pooled(groups,sc,analogue_validation,filled)
                    folds[-1]['v45_pooled_temporal']=dict(details,metrics=summarize(candidate,(*VERSIONS,'V30',*POOLED_TEMPORAL_MODELS,'V45')))
                    pooled_temporal_rows.extend(candidate)
                    progress(f'Fold {fold_number}: V46 constrained temperature ensemble')
                    from .hourly_v46_ensemble import evaluate_ensemble, MODELS as ENSEMBLE_MODELS
                    candidate,details=evaluate_ensemble(groups,pool,tc,sc,analogue_validation,filled)
                    folds[-1]['v46_ensemble']=dict(details,metrics=summarize(candidate,(*VERSIONS,'V30',*ENSEMBLE_MODELS,'V46')))
                    ensemble_rows.extend(candidate)
                    progress(f'Fold {fold_number}: V47 causal index trajectory')
                    from .hourly_v47_trajectory import evaluate_trajectory, MODELS as TRAJECTORY_MODELS
                    candidate,details=evaluate_trajectory(groups,pool,tc,sc,analogue_validation,filled)
                    folds[-1]['v47_trajectory']=dict(details,metrics=summarize(candidate,(*VERSIONS,'V30',*TRAJECTORY_MODELS,'V47')))
                    trajectory_rows.extend(candidate)
                    progress(f'Fold {fold_number}: V48 station spatial model')
                    from .hourly_v48_spatial import evaluate_spatial, MODELS as SPATIAL_MODELS
                    candidate,details=evaluate_spatial(groups,pool,tc,sc,analogue_validation,filled)
                    folds[-1]['v48_spatial']=dict(details,metrics=summarize(candidate,(*VERSIONS,'V30',*SPATIAL_MODELS,'V48')))
                    spatial_rows.extend(candidate)
                    progress(f'Fold {fold_number}: V50 probability calibration')
                    from .hourly_v50_calibration import evaluate_calibration
                    calibration_input=[dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))]) for r in filled]
                    calibrated,details=evaluate_calibration(analogue_validation,sc,calibration_input)
                    folds[-1]['v50_calibration']=dict(details,metrics=summarize(calibrated,(*VERSIONS,'V30','V50A','V50')))
                    calibration_rows.extend(calibrated)
                    progress(f'Fold {fold_number}: V52 residual and calibration stack')
                    from .hourly_v52_stack import evaluate_stack
                    stacked,details=evaluate_stack(groups,pool,tc,sc,analogue_validation,filled)
                    folds[-1]['v52_stack']=dict(details,metrics=summarize(stacked,(*VERSIONS,'V30','V52A','V52')))
                    stack_rows.extend(stacked)
                    if atmosphere_history is not None:
                        progress(f'Fold {fold_number}: V55 atmospheric features')
                        from .hourly_v55_atmosphere import evaluate_atmosphere
                        atmospheric,details=evaluate_atmosphere(atmosphere_history,groups,pool,tc,sc,analogue_validation,filled)
                        folds[-1]['v55_atmosphere']=dict(details,metrics=summarize(atmospheric,(*VERSIONS,'V30','V55A','V55')))
                        atmosphere_rows.extend(atmospheric)
                    if state_history is not None:
                        progress(f'Fold {fold_number}: V54 full minute-index state-space')
                        from .hourly_v54_state import evaluate_state, MODELS as STATE_MODELS
                        state,details=evaluate_state(state_history,groups,pool,tc,sc,analogue_validation,filled)
                        folds[-1]['v54_state']=dict(details,metrics=summarize(state,(*VERSIONS,'V30',*STATE_MODELS,'V54')))
                        state_rows.extend(state)
                        progress(f'Fold {fold_number}: V56 dense index training')
                        from .hourly_v56_dense import evaluate_dense
                        dense,details=evaluate_dense(state_history,groups,pool,tc,sc,analogue_validation,filled)
                        folds[-1]['v56_dense']=dict(details,metrics=summarize(dense,(*VERSIONS,'V30','V56A','V56')))
                        dense_rows.extend(dense)
                        if atmosphere_history is not None:
                            progress(f'Fold {fold_number}: V57 dense nonlinear atmospheric learning')
                            from .hourly_v57_nonlinear import evaluate_combined
                            combined,details=evaluate_combined(state_history,atmosphere_history,groups,pool,tc,sc,analogue_validation,filled,official_membership=official_membership)
                            folds[-1]['v57_combined']=dict(details,metrics=summarize(combined,(*VERSIONS,'V30','V57A','V57')))
                            combined_rows.extend(combined)
                    from .hourly_v51_risk_policy import evaluate_risk_policy
                    folds[-1]['v51_risk_policy']=evaluate_risk_policy(analogue_validation,sc,calibration_input)
                if selective:
                    from .hourly_v42_selective import select_policy, evaluate
                    selection=select_policy(analogue_validation,sc)
                    final=[dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))]) for r in filled]
                    folds[-1]['v42_selective']=dict(selection,
                        V30_ONLY=evaluate(final,'V30_ONLY',[]),
                        V42=evaluate(final,selection['selected'],selection['supported_groups']))
                if analogue:
                    progress(f'Fold {fold_number}: V40 analogue validation')
                    from .hourly_v40_analogue import evaluate_fold
                    candidate,details=evaluate_fold(groups,pool,tc,sc,analogue_validation,filled)
                    folds[-1]['v40_analogue']=dict(details,metrics=summarize(candidate,(*VERSIONS,'V30','V40')))
                    analogue_rows.extend(candidate)
                if boosted:
                    progress(f'Fold {fold_number}: V41 boosted validation')
                    from .hourly_v40_analogue import evaluate_fold
                    from .hourly_v41_boosted import fit_boosted, boosted_probability
                    candidate,details=evaluate_fold(groups,pool,tc,sc,analogue_validation,filled,
                        fitter=fit_boosted,predictor=boosted_probability,version='V41')
                    folds[-1]['v41_boosted']=dict(details,metrics=summarize(candidate,(*VERSIONS,'V30','V41')))
                    boosted_rows.extend(candidate)
            progress(f'Fold {fold_number}/{len(WINDOWS)} complete in {time.perf_counter()-started:.2f}s')
    report=dict(mode='EXPLORATORY_CACHED_WALKFORWARD',eligible_for_live_promotion=False,real_orders_enabled=False,planned_pairs=planned,scored_pairs=len(all_rows),folds=folds,metrics=summarize(all_rows))
    if full_coverage:
        report['coverage_complete']=dict(planned_pairs=planned,scored_pairs=len(complete),
            fallback_pairs=len(complete)-len(all_rows),metrics=summarize(complete,(*VERSIONS,'V30')))
        from .hourly_v31_confidence import confidence_audit
        report['confidence_audit']=confidence_audit(complete)
        from .hourly_v32_decision import decision_audit
        decision_times={(city,lead,stamp(r['target_utc'])):r['asof'] for city,lead,r,p in tagged}
        report['single_decision_audit']=decision_audit([
            dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
            for r in complete])
    if analogue:
        from .hourly_v32_decision import decision_audit
        decision_times={(city,lead,stamp(r['target_utc'])):r['asof'] for city,lead,r,p in tagged}
        if len(analogue_rows)!=planned:raise ValueError('ANALOGUE_INCOMPLETE_COHORT')
        report['v40_analogue']=dict(
            metrics=summarize(analogue_rows,(*VERSIONS,'V30','V40')),
            selected_groups=sum(f['v40_analogue']['selected_groups'] for f in folds),
            applied_pairs=sum(f['v40_analogue']['applied_pairs'] for f in folds),
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in analogue_rows],models=('V24','V30','V40')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if boosted:
        from .hourly_v32_decision import decision_audit
        decision_times={(city,lead,stamp(r['target_utc'])):r['asof'] for city,lead,r,p in tagged}
        if len(boosted_rows)!=planned:raise ValueError('BOOSTED_INCOMPLETE_COHORT')
        report['v41_boosted']=dict(metrics=summarize(boosted_rows,(*VERSIONS,'V30','V41')),
            selected_groups=sum(f['v41_boosted']['selected_groups'] for f in folds),
            applied_pairs=sum(f['v41_boosted']['applied_pairs'] for f in folds),
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in boosted_rows],models=('V24','V30','V41')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if selective:
        from .hourly_v42_selective import aggregate
        selected=[f['v42_selective'] for f in folds]
        report['v42_selective']=dict(status='RESEARCH_SCORED' if selected else 'INSUFFICIENT_EVIDENCE',
            folds=selected,metrics=aggregate(selected),eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        from .hourly_v43_lab import MODELS
        from .hourly_v32_decision import decision_audit
        if len(lab_rows)!=planned:raise ValueError('LAB_INCOMPLETE_COHORT')
        report['v43_lab']=dict(metrics=summarize(lab_rows,(*VERSIONS,'V30',*MODELS,'V43')),
            selected_groups=sum(f['v43_lab']['selected_groups'] for f in folds),
            applied_pairs={v:sum(f['v43_lab']['applied_pairs'][v] for f in folds) for v in (*MODELS,'V43')},
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in lab_rows],models=('V24','V30',*MODELS,'V43')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        from .hourly_v44_temporal import MODELS as TEMPORAL_MODELS
        if len(temporal_rows)!=planned:raise ValueError('TEMPORAL_INCOMPLETE_COHORT')
        report['v44_temporal']=dict(metrics=summarize(temporal_rows,(*VERSIONS,'V30',*TEMPORAL_MODELS,'V44')),
            selected_groups=sum(f['v44_temporal']['selected_groups'] for f in folds),
            applied_pairs={v:sum(f['v44_temporal']['applied_pairs'][v] for f in folds) for v in (*TEMPORAL_MODELS,'V44')},
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in temporal_rows],models=('V24','V30',*TEMPORAL_MODELS,'V44')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        from .hourly_v45_pooled_temporal import MODELS as POOLED_TEMPORAL_MODELS
        if len(pooled_temporal_rows)!=planned:raise ValueError('POOLED_TEMPORAL_INCOMPLETE_COHORT')
        report['v45_pooled_temporal']=dict(metrics=summarize(pooled_temporal_rows,(*VERSIONS,'V30',*POOLED_TEMPORAL_MODELS,'V45')),
            selected_groups=sum(f['v45_pooled_temporal']['selected_groups'] for f in folds),
            applied_pairs={v:sum(f['v45_pooled_temporal']['applied_pairs'][v] for f in folds) for v in (*POOLED_TEMPORAL_MODELS,'V45')},
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in pooled_temporal_rows],models=('V24','V30',*POOLED_TEMPORAL_MODELS,'V45')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        from .hourly_v46_ensemble import MODELS as ENSEMBLE_MODELS
        if len(ensemble_rows)!=planned:raise ValueError('ENSEMBLE_INCOMPLETE_COHORT')
        report['v46_ensemble']=dict(metrics=summarize(ensemble_rows,(*VERSIONS,'V30',*ENSEMBLE_MODELS,'V46')),
            selected_groups=sum(f['v46_ensemble']['selected_groups'] for f in folds),
            applied_pairs={v:sum(f['v46_ensemble']['applied_pairs'][v] for f in folds) for v in (*ENSEMBLE_MODELS,'V46')},
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in ensemble_rows],models=('V24','V30',*ENSEMBLE_MODELS,'V46')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        from .hourly_v47_trajectory import MODELS as TRAJECTORY_MODELS
        if len(trajectory_rows)!=planned:raise ValueError('TRAJECTORY_INCOMPLETE_COHORT')
        report['v47_trajectory']=dict(metrics=summarize(trajectory_rows,(*VERSIONS,'V30',*TRAJECTORY_MODELS,'V47')),
            selected_groups=sum(f['v47_trajectory']['selected_groups'] for f in folds),
            applied_pairs={v:sum(f['v47_trajectory']['applied_pairs'][v] for f in folds) for v in (*TRAJECTORY_MODELS,'V47')},
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in trajectory_rows],models=('V24','V30',*TRAJECTORY_MODELS,'V47')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        from .hourly_v48_spatial import MODELS as SPATIAL_MODELS
        if len(spatial_rows)!=planned:raise ValueError('SPATIAL_INCOMPLETE_COHORT')
        report['v48_spatial']=dict(metrics=summarize(spatial_rows,(*VERSIONS,'V30',*SPATIAL_MODELS,'V48')),
            selected_groups=sum(f['v48_spatial']['selected_groups'] for f in folds),
            applied_pairs={v:sum(f['v48_spatial']['applied_pairs'][v] for f in folds) for v in (*SPATIAL_MODELS,'V48')},
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in spatial_rows],models=('V24','V30',*SPATIAL_MODELS,'V48')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        from .hourly_v49_errors import audit as error_audit
        def key(r):
            return r['city'],r['lead_minutes'],stamp(r['target_utc'])
        source={(city,lead,stamp(r['target_utc'])):r for city,lead,r,p in tagged}
        candidates=[('V43A',lab_rows),('V44',temporal_rows),('V48',spatial_rows)]
        indexed={m:{key(r):r for r in rr} for m,rr in candidates}
        keys={key(r) for r in complete}
        if len(keys)!=len(complete) or any(len(indexed[m])!=len(rr) or set(indexed[m])!=keys for m,rr in candidates):
            raise ValueError('ERROR_AUDIT_COHORT_MISMATCH')
        joined=[]
        for r in complete:
            k=key(r);original=source[k];probs=dict(r['probabilities'])
            for m,rr in candidates:
                candidate=indexed[m][k]
                if candidate['outcome']!=r['outcome'] or candidate['probabilities']['V30']!=probs['V30']:
                    raise ValueError('ERROR_AUDIT_PAIR_MISMATCH')
                probs[m]=candidate['probabilities'][m]
            joined.append(dict(r,asof=original['asof'],strike=original['strike'],
                actual=original['actual'],current=original['current'],probabilities=probs))
        report['v49_errors']=error_audit(joined)
    if lab:
        if len(calibration_rows)!=planned:raise ValueError('CALIBRATION_INCOMPLETE_COHORT')
        report['v50_calibration']=dict(metrics=summarize(calibration_rows,(*VERSIONS,'V30','V50A','V50')),
            applied_pairs=sum(f['v50_calibration']['applied_pairs'] for f in folds),
            parameters_by_fold=[f['v50_calibration']['parameters'] for f in folds],
            single_decision=decision_audit(calibration_rows,models=('V24','V30','V50A','V50')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        from .hourly_v51_risk_policy import aggregate
        risk_folds=[f['v51_risk_policy'] for f in folds]
        report['v51_risk_policy']=dict(folds=risk_folds,metrics=aggregate(risk_folds),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab:
        if len(stack_rows)!=planned:raise ValueError('STACK_INCOMPLETE_COHORT')
        report['v52_stack']=dict(metrics=summarize(stack_rows,(*VERSIONS,'V30','V52A','V52')),
            applied_pairs=sum(f['v52_stack']['applied_pairs'] for f in folds),
            selections=[{k:f['v52_stack'][k] for k in ('weight','blend_city_hours','blend_cutoff','blend_validation','calibration_city_hours','parameters')} for f in folds],
            single_decision=decision_audit(stack_rows,models=('V24','V30','V52A','V52')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab and state_history is not None:
        from .hourly_v54_state import MODELS as STATE_MODELS
        if len(state_rows)!=planned:raise ValueError('STATE_INCOMPLETE_COHORT')
        report['v54_state']=dict(metrics=summarize(state_rows,(*VERSIONS,'V30',*STATE_MODELS,'V54')),
            selected_groups=sum(f['v54_state']['selected_groups'] for f in folds),
            applied_pairs={v:sum(f['v54_state']['applied_pairs'][v] for f in folds) for v in (*STATE_MODELS,'V54')},
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in state_rows],models=('V24','V30',*STATE_MODELS,'V54')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab and atmosphere_history is not None:
        if len(atmosphere_rows)!=planned:raise ValueError('ATMOSPHERE_INCOMPLETE_COHORT')
        report['v55_atmosphere']=dict(metrics=summarize(atmosphere_rows,(*VERSIONS,'V30','V55A','V55')),
            selected_groups=sum(f['v55_atmosphere']['selected_groups'] for f in folds),
            applied_pairs=sum(f['v55_atmosphere']['applied_pairs']['V55'] for f in folds),
            training_city_hours=[f['v55_atmosphere']['unique_settlements'] for f in folds],
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in atmosphere_rows],models=('V24','V30','V55')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab and state_history is not None:
        if len(dense_rows)!=planned:raise ValueError('DENSE_INCOMPLETE_COHORT')
        report['v56_dense']=dict(metrics=summarize(dense_rows,(*VERSIONS,'V30','V56A','V56')),
            selected_groups=sum(f['v56_dense']['selected_groups'] for f in folds),
            applied_pairs=sum(f['v56_dense']['applied_pairs']['V56'] for f in folds),
            training_examples=[f['v56_dense']['train_rows'] for f in folds],
            training_city_hour_clusters=[f['v56_dense']['unique_settlements'] for f in folds],
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in dense_rows],models=('V24','V30','V56')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    if lab and state_history is not None and atmosphere_history is not None:
        if len(combined_rows)!=planned:raise ValueError('COMBINED_INCOMPLETE_COHORT')
        report['v57_combined']=dict(metrics=summarize(combined_rows,(*VERSIONS,'V30','V57A','V57')),
            selected_groups=sum(f['v57_combined']['selected_groups'] for f in folds),
            applied_pairs=sum(f['v57_combined']['applied_pairs']['V57'] for f in folds),
            training_examples=[f['v57_combined']['train_rows'] for f in folds],
            training_city_hour_clusters=[f['v57_combined']['unique_settlements'] for f in folds],
            single_decision=decision_audit([
                dict(r,asof=decision_times[(r['city'],r['lead_minutes'],stamp(r['target_utc']))])
                for r in combined_rows],models=('V24','V30','V57')),
            eligible_for_live_promotion=False,real_orders_enabled=False)
    return report
