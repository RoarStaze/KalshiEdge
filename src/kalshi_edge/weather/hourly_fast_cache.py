"""Recover a compatible ASOS response using a previous replay's source manifest."""
import hashlib
import json
import re
from collections import Counter


def _query(params):
    if not isinstance(params, (tuple, list)):
        raise ValueError('INVALID_ASOS_QUERY')
    station = set()
    other = []
    for key, value in params:
        if not isinstance(key, str) or not isinstance(value, str):
            raise ValueError('INVALID_ASOS_QUERY')
        if key == 'station':
            if not re.fullmatch(r'[A-Z0-9]{3}', value):
                raise ValueError('INVALID_ASOS_STATION')
            station.add('K'+value)
        else:
            other.append((key, value))
    if not station:
        raise ValueError('EMPTY_ASOS_STATIONS')
    return station, Counter(other)


def recover_asos(cache, url, params):
    wanted, query = _query(params)
    # Earlier reports name the original cache query and response hash.
    # Do not guess from arbitrary raw files or mix different query windows.
    root = cache.parent.parent
    paths = sorted(root.glob('v*-historical*.json'), reverse=True)[:30]
    for report_path in paths:
        try:
            if report_path.stat().st_size > 20_000_000:
                continue
            report = json.loads(report_path.read_text(encoding='utf-8'))
            if report.get('mode') != 'V19_ARCHIVED_LAMP_ASOS_RESEARCH':
                continue
            for source in report.get('sources', []):
                if source.get('url') != url:
                    continue
                original = source['params']
                stations, other = _query(original)
                if not wanted <= stations or other != query:
                    continue
                key = hashlib.sha256(json.dumps([url, original], sort_keys=True).encode()).hexdigest()
                file = cache/(key+'.raw')
                if not file.is_file() or not 0 < file.stat().st_size <= 40_000_000:
                    continue
                raw = file.read_bytes()
                if hashlib.sha256(raw).hexdigest() != source.get('sha256'):
                    continue
                return raw, stations, original
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    raise ValueError('FAST_STATION_CACHE_MISS: no compatible verified ASOS response')
