"""Time-safe same-bulletin anchor selection for prospective shadow inference."""
from datetime import timedelta


def shadow_window(asof):
    if asof.utcoffset()!=timedelta(0):
        raise ValueError('SHADOW_WINDOW_REQUIRES_UTC')
    hour=asof.replace(minute=0,second=0,microsecond=0)
    hours=tuple(hour+timedelta(hours=h) for h in (-1,0,1,2))
    cutoff=min(asof-timedelta(minutes=90),hours[0]-timedelta(minutes=1))
    run=cutoff.replace(minute=30,second=0,microsecond=0)
    if run>cutoff:run-=timedelta(hours=1)
    return hours,run


def complete_cycle(fields, required, asof):
    eligible=[(key,values) for key,values in fields.items()
              if timedelta(minutes=90)<=asof-key[0]<=timedelta(hours=4,minutes=30)
              and key[0]<min(required) and required<=set(values)]
    return max(eligible,key=lambda item:item[0],default=None)
