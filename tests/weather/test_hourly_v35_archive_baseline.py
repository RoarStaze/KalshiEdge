from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v35_archive_baseline import training_rows, resolve_policy, merge_diurnal

T=datetime(2026,11,28,2,tzinfo=timezone.utc)
def case(i):
    t=T-timedelta(hours=i)
    return dict(target_utc=t.isoformat(),label_received_at=(t+timedelta(minutes=10)).isoformat(),diurnal_delta_f=1.)

def test_archive_training_uses_only_earlier_eligible_labels():
    rows=[case(i) for i in range(1,100) if i!=30]+[case(0),case(-1)]
    result,mode=training_rows(rows,T)
    assert len(result)==98 and mode=='GAPPED_ARCHIVE'
    assert all(r['target_utc']<T.isoformat() for r in result)
    result,mode=training_rows([case(i) for i in range(1,100)],T)
    assert len(result)==99 and mode=='CONTIGUOUS_ARCHIVE'
    with pytest.raises(ValueError,match='DUPLICATE'):
        training_rows(rows+[case(1)],T)

def test_fallback_does_not_borrow_another_horizon():
    a=dict(selection_label_cutoff=T.isoformat(),policies={'nyc:30':{'kind':'V30_CHAIN'}})
    assert resolve_policy(a,'nyc',30)=={'kind':'V30_CHAIN'}
    assert resolve_policy(a,'nyc',15)=={'kind':'V14','selection_cutoff':T.isoformat()}

def test_archive_points_never_replace_live_or_current_observations():
    ms=int(T.timestamp()*1000); old=ms-86400000
    live=[(old,old+1000,42.,'normal'),(ms-60000,ms-1000,50.,'normal')]
    archive=[(old,old+600000,99.,'normal'),(old-60000,old+540000,40.,'normal'),(ms-600000,ms,99.,'normal'),(old-120000,ms+1,99.,'normal')]
    combined=merge_diurnal(live,archive,T)
    assert combined==[archive[1],*live]


def test_baseline_pack_requires_exact_config_horizon_and_fresh_cutoff():
    from kalshi_edge.weather.hourly_v35_archive_baseline import baseline_entry
    entry=dict(city='chicago',config='c1',lead=30,parameters={})
    pack=dict(cutoff=T.isoformat(),entries=[entry],analogues=[dict(city='chicago',config='c1',points=[[1,2,50.,'normal']])])
    assert baseline_entry(pack,'chicago','c1',30,T)==(entry,[[1,2,50.,'normal']])
    assert baseline_entry(pack,'chicago','c2',30,T)==(None,[])
    assert baseline_entry(pack,'chicago','c1',15,T)[0] is None
    assert baseline_entry(pack,'chicago','c1',30,T+timedelta(days=9))==(None,[])
    assert baseline_entry(pack,'chicago','c1',30,T-timedelta(seconds=1))==(None,[])
