import builtins

from kalshi_edge.bootstrap.momentum_archive import benchmark


def test_benchmark_without_previous_research_modules(monkeypatch):
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name.rsplit('.', 1)[-1] in {'momentum_research_v3', 'momentum_research_v4'}:
            raise ModuleNotFoundError(name)
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded)
    assert benchmark([], [])['status'] == 'INSUFFICIENT_ARCHIVE_EVIDENCE'
    examples, bounds = [], []
    for m in range(60):
        ticker = f'KXBTC15M-{m}'
        bounds.append((ticker, m*100, m*100+90))
        for j in range(8):
            c, a = (j//2)%2, j%2
            examples.append((ticker, m*100+j, {'mid': .55+.02*j}, {'depth': float(j)}, (c,a)))
    result = benchmark(examples, bounds)
    assert result['status'] == 'RESEARCH_ONLY'
    assert len(result['folds']) == 3
    assert set(result['results']) == {'TOP1_3pct','TOP1_10pct','TOP10_3pct','TOP10_10pct'}
    assert result['features'] == {'TOP1':1,'TOP10':2}
