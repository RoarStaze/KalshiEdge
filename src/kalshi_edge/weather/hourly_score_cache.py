"""Content-addressed offline scoring cache; never use for live predictions."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time


def _default(value):
    if isinstance(value, datetime) and value.utcoffset() is not None:
        return {'__utc_timestamp__': value.isoformat()}
    raise TypeError(f'Unsupported cache input: {type(value).__name__}')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False, default=_default)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class CachedScorer:
    def __init__(self, directory, revision, scorer, *, progress=None):
        self.directory=Path(directory)
        self.revision=revision
        self.scorer=scorer
        self.progress=progress or (lambda _: None)

    def __call__(self, pairs, **kwargs):
        started=time.perf_counter()
        key=digest(dict(schema='V41_SCORE_CACHE_V1',revision=self.revision,pairs=pairs,kwargs=kwargs))
        path=self.directory/(key+'.json')
        label=f"{kwargs.get('city','group')} {kwargs.get('lead','?')}m {'walk-forward' if kwargs.get('audit') else 'legacy'}"
        try:
            if path.stat().st_size>100_000_000:raise ValueError('OVERSIZED_SCORE_CACHE')
            record=json.loads(path.read_text(encoding='utf-8'))
            if record['key']!=key or record['sha256']!=digest(dict(key=key,result=record['result'])):
                raise ValueError('INVALID_SCORE_CACHE')
            if not isinstance(record['result'],dict):raise ValueError('INVALID_SCORE_RESULT')
        except (OSError,ValueError,KeyError,TypeError):
            pass
        else:
            self.progress(f'Score cache HIT: {label} ({time.perf_counter()-started:.2f}s)')
            return record['result']
        self.progress(f'Scoring: {label} ({len(pairs)} pairs)')
        result=self.scorer(pairs,**kwargs)
        record=dict(key=key,result=result)
        record['sha256']=digest(record)
        self.directory.mkdir(parents=True,exist_ok=True)
        temp=None
        try:
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=self.directory,delete=False) as f:
                temp=f.name;f.write(canonical(record))
            os.replace(temp,path)
        finally:
            if temp and os.path.exists(temp):os.unlink(temp)
        self.progress(f'Score cache SAVED: {label} ({time.perf_counter()-started:.2f}s)')
        return result
