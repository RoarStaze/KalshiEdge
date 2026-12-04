"""Offline retrieval of committed source; never reads market data or live state."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile

SCHEMA = 1
MAX_BLOB = 512 * 1024
MAX_TOTAL = 64 * 1024 * 1024
SECRET = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----|\b(?:ghp_|github_pat_|sk-proj-|sk-live-)[A-Za-z0-9_-]{12,}|\b(?:api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*[\'\"][^\'\"\r\n]{8,}[\'\"]', re.I)


def _git(root: Path, *args: str) -> bytes:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('GIT_')}
    env['GIT_NO_LAZY_FETCH'] = '1'
    env['GIT_TERMINAL_PROMPT'] = '0'
    return subprocess.check_output(['git', '--no-replace-objects', '-C', str(root), *args], env=env, timeout=60, stderr=subprocess.DEVNULL)


def _allowed(name: str) -> bool:
    path = PurePosixPath(name)
    parts = path.parts
    if any(p.startswith('.') or re.search(r'credential|secret|password|private[_-]?key|(^|[_-])token([_.-]|$)|fixture|snapshot|artifact|cache|(^|[_-])data([_.-]|$)', p, re.I) for p in parts):
        return False
    if name in {'README.md', 'AGENTS.md', 'pyproject.toml'}:
        return True
    return (parts[:2] == ('src', 'kalshi_edge') or parts[:1] == ('tests',)) and path.suffix in {'.py', '.js', '.ts', '.css', '.html', '.md'}


def build(root: Path, output: Path) -> dict:
    root = Path(os.fsdecode(_git(root, 'rev-parse', '--show-toplevel').rstrip(b'\r\n'))).resolve()
    output = output.resolve()
    if output.is_relative_to(root):
        raise ValueError('output must be outside the checkout')
    if output.exists():
        raise ValueError('output already exists; choose a new filename')
    commit = _git(root, 'rev-parse', '--verify', 'HEAD^{commit}').decode().strip()
    chunks, skipped = [], 0
    total = 0
    for entry in _git(root, 'ls-tree', '-r', '-z', '-l', commit).split(b'\0'):
        if not entry:
            continue
        meta, name_raw = entry.split(b'\t', 1)
        mode, kind, blob, size = meta.decode('ascii').split()
        try:
            name = name_raw.decode('utf-8')
        except UnicodeDecodeError:
            skipped += 1
            continue
        if mode not in {'100644', '100755'} or kind != 'blob' or not _allowed(name) or int(size) > MAX_BLOB:
            skipped += 1
            continue
        raw = _git(root, 'cat-file', 'blob', blob)
        total += len(raw)
        if total > MAX_TOTAL:
            raise ValueError('source exceeds index byte budget')
        try:
            content = raw.decode('utf-8')
        except UnicodeDecodeError:
            skipped += 1
            continue
        lines = content.splitlines()
        if '\0' in content or SECRET.search(content) or any(len(line) > 4000 for line in lines):
            skipped += 1
            continue
        for start in range(0, len(lines), 60):
            end = min(start + 80, len(lines))
            chunks.append(dict(path=name, blob=blob, start_line=start + 1, end_line=end, text='\n'.join(lines[start:end])))
            if end == len(lines):
                break
    payload = dict(schema=SCHEMA, commit=commit, skipped_files=skipped, chunks=chunks)
    output.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=output.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(payload, f, ensure_ascii=True, sort_keys=True, separators=(',', ':'))
            f.write('\n')
        os.link(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return payload


def _terms(text: str) -> set[str]:
    return set(re.findall(r'[a-z0-9]+', text.lower()))


def query(index: Path, question: str, limit: int = 8) -> list[dict]:
    if not 1 <= limit <= 30 or not _terms(question):
        raise ValueError('query requires words and limit from 1 to 30')
    payload = json.loads(index.read_text(encoding='utf-8'))
    if payload['schema'] != SCHEMA:
        raise ValueError('unsupported index schema')
    terms = _terms(question)
    hits = []
    for chunk in payload['chunks']:
        score = len(terms & _terms(chunk['text'])) + 2 * len(terms & _terms(chunk['path']))
        if score:
            hits.append({**chunk, 'commit': payload['commit'], 'score': score})
    return sorted(hits, key=lambda x: (-x['score'], x['path'], x['start_line']))[:limit]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    b = commands.add_parser('build')
    b.add_argument('--repo', type=Path, required=True)
    b.add_argument('--output', type=Path, required=True)
    q = commands.add_parser('query')
    q.add_argument('--index', type=Path, required=True)
    q.add_argument('question')
    q.add_argument('--limit', type=int, default=8)
    args = parser.parse_args()
    try:
        if args.command == 'build':
            result = build(args.repo, args.output)
            print(json.dumps(dict(commit=result['commit'], chunks=len(result['chunks']), skipped_files=result['skipped_files'])))
        else:
            print(json.dumps(query(args.index, args.question, args.limit), ensure_ascii=True))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f'Index operation failed: {type(exc).__name__}: {exc}\n')


if __name__ == '__main__':
    main()
