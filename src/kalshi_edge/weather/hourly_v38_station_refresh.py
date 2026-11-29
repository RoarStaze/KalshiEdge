"""Bounded opt-in collection of shadow station inputs, without trading."""
import asyncio
import sqlite3

import httpx


async def refresh_station_inputs(path, *, lamp=None, metar=None):
    if lamp is None:
        from .hourly_lamp import collect_lamp_once
        lamp=collect_lamp_once
    if metar is None:
        from .collection import collect_constituent_metars_once
        metar=collect_constituent_metars_once
    out={'real_orders_enabled':False}
    for name, call in (('lamp',lambda:lamp(path,shadow_anchors=True)),('metar',lambda:metar(path))):
        try:
            out[name]=await asyncio.wait_for(call(),timeout=180 if name=='lamp' else 60)
        except (OSError,ValueError,TypeError,KeyError,sqlite3.Error,httpx.HTTPError,asyncio.TimeoutError) as exc:
            out[name]=dict(state='UNAVAILABLE',reason=f'{type(exc).__name__}: {exc}'[:200])
    return out
