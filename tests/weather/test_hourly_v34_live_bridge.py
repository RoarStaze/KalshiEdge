from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_v34_live_bridge import select_strike, lamp_delta, admissible_training

T = datetime(2026,11,28,12,tzinfo=timezone.utc)

def test_strike_matches_historical_current_index_rule():
    candidates=[dict(ticker='B',threshold_f=51.,close_time_utc=T.isoformat()),
                dict(ticker='A',threshold_f=49.,close_time_utc=T.isoformat()),
                dict(ticker='C',threshold_f=50.,close_time_utc=(T-timedelta(hours=1)).isoformat())]
    assert select_strike(candidates,50.,T-timedelta(minutes=30),T)['ticker']=='A'
    assert select_strike(candidates,50.,T,T) is None

def test_lamp_anchor_uses_same_cycle_and_all_members():
    anchor=T-timedelta(minutes=30); run=T-timedelta(hours=3)
    weights={'KAAA1M':.6,'KBBB1M':.4}
    fields={T-timedelta(hours=1):{'KAAA1M':49.,'KBBB1M':51.},T:{'KAAA1M':51.,'KBBB1M':55.}}
    assert lamp_delta(fields,weights,run,anchor,T)==pytest.approx(1.4)
    assert lamp_delta({T:fields[T]},weights,run,anchor,T) is None
    assert lamp_delta(fields,weights,T,anchor,T) is None
    assert lamp_delta(fields,{'KAAA1M':.6,'KCCC1M':.4},run,anchor,T) is None

def test_training_only_uses_recent_contiguous_received_labels():
    def row(t, delay=10):
        return dict(target_utc=t.isoformat(),label_received_at=(t+timedelta(minutes=delay)).isoformat())
    rows=[row(T-timedelta(hours=i)) for i in reversed(range(1,100))]
    rows.append(row(T+timedelta(hours=1)))
    rows.append(row(T-timedelta(hours=102)))
    eligible=admissible_training(rows,T)
    assert len(eligible)==99
    assert eligible[-1]['target_utc']==(T-timedelta(hours=1)).isoformat()
    assert len(admissible_training(rows+[row(T-timedelta(hours=1))],T))==0
