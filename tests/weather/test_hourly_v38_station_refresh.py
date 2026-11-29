import asyncio
from pathlib import Path
from kalshi_edge.weather.hourly_v38_station_refresh import refresh_station_inputs


def test_refresh_orders_calibrations_before_constituent_metars():
    calls=[]
    async def lamp(path,*,shadow_anchors):
        calls.append(('lamp',path,shadow_anchors))
        return {'state':'READY_RESEARCH'}
    async def metar(path):
        calls.append(('metar',path))
        return {'state':'READY'}
    p=Path('test.sqlite')
    out=asyncio.run(refresh_station_inputs(p,lamp=lamp,metar=metar))
    assert calls==[('lamp',p,True),('metar',p)]
    assert out['lamp']['state']=='READY_RESEARCH'
    assert out['metar']['state']=='READY'
    assert out['real_orders_enabled'] is False


def test_one_failed_feed_does_not_block_other_feed():
    async def lamp(path,*,shadow_anchors):
        raise OSError('unavailable')
    async def metar(path):
        return {'state':'READY'}
    out=asyncio.run(refresh_station_inputs(Path('test.sqlite'),lamp=lamp,metar=metar))
    assert out['lamp']['state']=='UNAVAILABLE'
    assert out['metar']['state']=='READY'
