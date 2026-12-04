"""Read-only Polymarket US BTC 15m market normalization; no model or order authority."""
from datetime import datetime, timezone
import math

BASE = 'https://gateway.polymarket.us'
BUCKET = 'ASSET_PRICE_BUCKET_1S'
ASSET = {'assetClass': 'ASSET_CLASS_CRYPTO', 'symbol': 'btc'}


def round_slug(now):
    start = int(now) // 900 * 900
    return 'cpc-btc-updown-15m-' + datetime.fromtimestamp(start, timezone.utc).strftime('%Y-%m-%d-%H%Mz')


def _number(value, *, positive=False):
    if isinstance(value, bool):
        raise ValueError('boolean is not a price')
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('invalid price') from exc
    if not math.isfinite(n) or (positive and n <= 0):
        raise ValueError('invalid price')
    return n


def _usd(obj, *, positive=False):
    if not isinstance(obj, dict) or obj.get('currency') != 'USD':
        raise ValueError('expected USD quote')
    return _number(obj.get('value'), positive=positive)


def _time(value):
    if not isinstance(value, str):
        raise ValueError('missing timestamp')
    d = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if d.tzinfo is None or d.microsecond:
        raise ValueError('expected whole-second timezone-aware timestamp')
    return int(d.timestamp())


def parse_market(payload, slug, now):
    m = payload.get('market') or {}
    t = m.get('assetPriceTerms') or {}
    if slug != round_slug(now) or m.get('slug') != slug or t.get('asset') != ASSET:
        raise ValueError('wrong market or asset')
    start, end = _time(t.get('windowStart')), _time(t.get('windowEnd'))
    if start != int(now)//900*900 or end != start+900 or not start <= now < end:
        raise ValueError('wrong round window')
    if m.get('active') is not True or m.get('closed', False) is not False:
        raise ValueError('inactive market')
    sides = m.get('marketSides') or []
    mapping = {str(s.get('description', '')).strip().lower(): s.get('long', False) for s in sides}
    if len(sides) != 2 or set(mapping) != {'up', 'down'} or type(mapping['up']) is not bool or type(mapping['down']) is not bool or mapping['up'] == mapping['down']:
        mapping = {}
    strike = None if t.get('priceToBeat') is None else _usd(t['priceToBeat'], positive=True)
    return {'slug': slug, 'start': start, 'end': end, 'seconds_remaining': end-now,
            'strike': strike, 'up_is_long': mapping.get('up'), 'index_symbol': t.get('indexSymbol'),
            'rules': m.get('description')}


def _integer(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit() and len(value) <= 19:
        return int(value)
    return None


def parse_reference(payload, now):
    matches = [s for s in payload.get('series', []) if s.get('asset') == ASSET and s.get('currency') == 'USD' and s.get('bucket') == BUCKET]
    if len(matches) != 1:
        return None, None
    candles = matches[0].get('candles', [])
    eligible = []
    for c in candles:
        ts, ticks = _integer(c.get('timestamp')), _integer(c.get('tickCount', 0))
        if type(ts) is int and type(ticks) is int and ticks > 0 and 0 <= now-(ts+1) <= 6:
            eligible.append((ts+1, _number(c.get('close'), positive=True)))
    if not eligible:
        return None, None
    latest = max(t for t, _ in eligible)
    values = [v for t, v in eligible if t == latest]
    if len(values) != 1:
        raise ValueError('ambiguous reference candle')
    return values[0], latest


def parse_book(payload, slug, up_is_long):
    if type(up_is_long) is not bool:
        raise ValueError('unverified outcome mapping')
    b = payload.get('marketData') or {}
    if b.get('marketSlug') != slug or b.get('state') != 'MARKET_STATE_OPEN':
        raise ValueError('wrong or inactive order book')
    bid, ask = _usd(b.get('bestBid')), _usd(b.get('bestAsk'))
    if not 0 <= bid <= ask <= 1:
        raise ValueError('invalid or crossed order book')
    # Decimal complement avoids binary float residue at fractional tick sizes.
    from decimal import Decimal
    bid, ask = Decimal(str(bid)), Decimal(str(ask))
    if not up_is_long:
        bid, ask = 1-ask, 1-bid
    return {'up_bid': float(bid), 'up_ask': float(ask), 'down_bid': float(1-ask), 'down_ask': float(1-bid)}
