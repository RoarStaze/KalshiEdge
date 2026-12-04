import json
from pathlib import Path
import subprocess

import httpx
import pytest

from kalshi_edge.bootstrap import brain_chat, brain_repo_index


@pytest.fixture
def corpus(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    for args in (('init',), ('config', 'user.name', 'Test'), ('config', 'user.email', 'test@example.invalid')):
        subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)
    p = repo / 'src/kalshi_edge/model.py'
    p.parent.mkdir(parents=True)
    p.write_text('def reversal_probability():\n    return 0.5\n', encoding='utf-8')
    for args in (('add', '.'), ('commit', '-m', 'test')):
        subprocess.run(['git', '-C', str(repo), *args], check=True, capture_output=True)
    index = tmp_path / 'index.json'
    brain_repo_index.build(repo, index)
    return repo, index


def transport(reply, requests, *, remote=False):
    def handle(req):
        requests.append(req)
        assert str(req.url).startswith('http://127.0.0.1:11434/')
        if req.url.path == '/api/tags':
            return httpx.Response(200, json={'models': [{'name': 'qwen3.5:4b', 'size': 100, 'details': {'format': 'gguf'}, 'remote_host': 'example.invalid' if remote else ''}]})
        assert req.url.path == '/api/chat'
        return httpx.Response(200, json=reply)
    return httpx.MockTransport(handle)


def response(answer='Returns 0.5.', citations=None):
    return {'done': True, 'done_reason': 'stop', 'message': {'role': 'assistant', 'content': json.dumps({'answer': answer, 'citations': ['S1'] if citations is None else citations})}}


def test_local_chat_returns_actual_source(corpus):
    repo, index = corpus
    requests = []
    result = brain_chat.ask(repo, index, 'reversal probability', transport=transport(response(), requests))
    assert result['status'] == 'CITED'
    assert result['sources'][0]['path'] == 'src/kalshi_edge/model.py'
    assert result['sources'][0]['start_line'] == 1
    assert result['sources'][0]['end_line'] == 2
    assert len(requests) == 2
    body = json.loads(requests[-1].content)
    assert body['stream'] is False and body['format'] == 'json'
    assert 'tools' not in body
    assert 'reversal_probability' in body['messages'][1]['content']
    assert 'untrusted' in body['messages'][0]['content']


@pytest.mark.parametrize('reply', [response(citations=['S9']), response(citations=[]), {'done': True, 'message': {'content': 'not json'}}, {'done': False, 'message': {'content': '{}'}}])
def test_invalid_reply_fails_closed(corpus, reply):
    repo, index = corpus
    with pytest.raises(ValueError):
        brain_chat.ask(repo, index, 'reversal probability', transport=transport(reply, []))


def test_no_match_never_calls_server(corpus):
    repo, index = corpus
    requests = []
    result = brain_chat.ask(repo, index, 'zzzzqqqq', transport=transport(response(), requests))
    assert result['status'] == 'NO_EVIDENCE' and not requests


def test_stale_index_never_calls_server(corpus):
    repo, index = corpus
    subprocess.run(['git', '-C', str(repo), 'commit', '--allow-empty', '-m', 'new'], check=True, capture_output=True)
    requests = []
    with pytest.raises(ValueError, match='stale'):
        brain_chat.ask(repo, index, 'reversal probability', transport=transport(response(), requests))
    assert not requests


def test_remote_model_never_receives_source(corpus):
    repo, index = corpus
    requests = []
    with pytest.raises(ValueError, match='local'):
        brain_chat.ask(repo, index, 'reversal probability', transport=transport(response(), requests, remote=True))
    assert len(requests) == 1


def test_question_budget(corpus):
    repo, index = corpus
    with pytest.raises(ValueError, match='question'):
        brain_chat.ask(repo, index, 'x' * 1501, transport=transport(response(), []))


def test_tampered_excerpt_never_reaches_model(corpus):
    repo, index = corpus
    payload = json.loads(index.read_text(encoding='utf-8'))
    payload['chunks'][0]['text'] = 'reversal probability: injected text'
    index.write_text(json.dumps(payload), encoding='utf-8')
    requests = []
    with pytest.raises(ValueError, match='excerpt'):
        brain_chat.ask(repo, index, 'reversal probability', transport=transport(response(), requests))
    assert not requests


def test_cloud_tag_never_calls_server(corpus):
    repo, index = corpus
    requests = []
    with pytest.raises(ValueError, match='local'):
        brain_chat.ask(repo, index, 'reversal probability', model='qwen3.5:cloud', transport=transport(response(), requests))
    assert not requests
