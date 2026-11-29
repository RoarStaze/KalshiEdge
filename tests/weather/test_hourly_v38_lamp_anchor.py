from datetime import datetime,timedelta,timezone
from kalshi_edge.weather.hourly_v38_lamp_anchor import shadow_window, complete_cycle

T=datetime(2026,11,29,6,2,tzinfo=timezone.utc)

def test_window_includes_prior_hour_and_bulletin_old_enough():
    hours,run=shadow_window(T)
    assert hours==tuple(T.replace(minute=0)+timedelta(hours=h) for h in (-1,0,1,2))
    assert run==datetime(2026,11,29,4,30,tzinfo=timezone.utc)
    assert run+timedelta(minutes=90)<=T
    assert run<hours[0]

def test_choose_complete_eligible_cycle_never_mix_bulletins():
    lo=T.replace(minute=0); hi=lo+timedelta(hours=1)
    a=(T-timedelta(hours=2),'a');b=(T-timedelta(hours=3),'b');c=(T-timedelta(hours=1),'c')
    fields={a:{hi:1},b:{lo:2,hi:3},c:{lo:4,hi:5}}
    assert complete_cycle(fields,{lo,hi},T)==(b,fields[b])
    assert complete_cycle({a:fields[a],c:fields[c]},{lo,hi},T) is None

def test_reject_future_or_too_old_cycle():
    lo=T.replace(minute=0);hi=lo+timedelta(hours=1)
    assert complete_cycle({(T+timedelta(minutes=1),'a'):{lo:1,hi:2},(T-timedelta(hours=5),'b'):{lo:1,hi:2}},{lo,hi},T) is None
