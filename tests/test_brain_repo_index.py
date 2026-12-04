import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

MODULE = 'kalshi_edge.bootstrap.brain_repo_index'


def git(root, *args):
    return subprocess.check_output(['git', '-C', str(root), *args], text=True).strip()


def put(root, name, text):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    git(root, 'init')
    git(root, 'config', 'user.email', 'test@example.invalid')
    git(root, 'config', 'user.name', 'Test')
    put(root, 'src/kalshi_edge/model.py', 'def reversal_probability():\n    return 0.5\n')
    put(root, 'src/kalshi_edge/other.py', 'def unrelated():\n    return 0\n')
    put(root, 'src/kalshi_edge/credentials.py', 'VALUE = "not for index"\n')
    put(root, 'src/kalshi_edge/unsafe.py', 'api_key = "synthetic-secret-value"\n')
    put(root, 'data/holdout.py', 'reserved outcomes\n')
    put(root, 'tests/fixtures/markets.py', 'reserved outcomes\n')
    put(root, 'README.md', 'Project documentation\n')
    git(root, 'add', '.')
    git(root, 'commit', '-m', 'fixture')
    put(root, 'src/kalshi_edge/model.py', 'DIRTY_UNCOMMITTED\n')
    put(root, 'src/kalshi_edge/untracked.py', 'LOCAL_SECRET\n')
    return root


def run(*args):
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'src'))
    return subprocess.run([sys.executable, '-m', MODULE, *map(str, args)], env=env, capture_output=True, text=True)


def test_index_committed_source_only_and_reproducible(repo, tmp_path):
    a, b = tmp_path / 'a.json', tmp_path / 'b.json'
    for out in (a, b):
        result = run('build', '--repo', repo, '--output', out)
        assert result.returncode == 0, result.stderr
    assert a.read_bytes() == b.read_bytes()
    payload = json.loads(a.read_text(encoding='utf-8'))
    assert payload['commit'] == git(repo, 'rev-parse', 'HEAD')
    assert {x['path'] for x in payload['chunks']} == {'README.md', 'src/kalshi_edge/model.py', 'src/kalshi_edge/other.py'}
    assert 'DIRTY_UNCOMMITTED' not in a.read_text(encoding='utf-8')
    result = run('query', '--index', a, 'reversal probability')
    assert result.returncode == 0, result.stderr
    hit = json.loads(result.stdout)[0]
    assert hit['path'] == 'src/kalshi_edge/model.py'
    assert hit['start_line'] == 1 and hit['end_line'] == 2
    assert hit['blob'] == git(repo, 'rev-parse', 'HEAD:src/kalshi_edge/model.py')


def test_output_must_be_new_and_outside_checkout(repo, tmp_path):
    existing = tmp_path / 'existing.json'
    existing.write_text('keep', encoding='utf-8')
    for target, message in ((existing, 'already exists'), (repo / 'new.json', 'outside the checkout')):
        result = run('build', '--repo', repo, '--output', target)
        assert result.returncode != 0
        assert message in result.stderr
    assert existing.read_text(encoding='utf-8') == 'keep'
    assert not (repo / 'new.json').exists()
