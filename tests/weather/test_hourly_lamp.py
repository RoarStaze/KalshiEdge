from datetime import datetime, timedelta, timezone
import pytest
from kalshi_edge.weather.hourly_lamp import parse_lamp_bulletin, lamp_url

RUN=datetime(2026,11,28,23,30,tzinfo=timezone.utc)
TEXT=""" KAAA   GFS LAMP GUIDANCE   11/28/2026  2330 UTC
 UTC  00 01 02
 TMP  42 41 40
 KBBB   GFS LAMP GUIDANCE   11/28/2026  2330 UTC
 UTC  00 01 02
 TMP  45 44 43
"""

def test_bulletin_uses_exact_station_cycle_and_next_day_validity():
    out=parse_lamp_bulletin(TEXT,RUN,{"KAAA","KBBB"})
    t=RUN.replace(minute=0)+timedelta(hours=1)
    assert out["KAAA"][t]==42.
    assert out["KBBB"][t+timedelta(hours=1)]==44.
    assert lamp_url(RUN)==("https://nomads.ncep.noaa.gov/pub/data/nccf/com/lmp/prod/"
                           "lmp.20261128/lmp.t2330z.lavtxt.ascii")

def test_wrong_cycle_missing_or_inconsistent_temperature_rows_not_accepted():
    assert parse_lamp_bulletin(TEXT,RUN-timedelta(hours=1),{"KAAA"})=={}
    assert parse_lamp_bulletin(TEXT.replace("42 41 40","42 999 40"),RUN,{"KAAA"})["KAAA"].get(RUN.replace(minute=0)+timedelta(hours=2)) is None
    assert parse_lamp_bulletin(TEXT.replace("00 01 02","00 02 03"),RUN,{"KAAA"})=={}
