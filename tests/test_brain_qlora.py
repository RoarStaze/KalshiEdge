import json
import subprocess
from pathlib import Path

import pytest
from kalshi_edge.bootstrap import brain_qlora as m


def test_seed_is_deterministic_and_disjoint():
    a = m.curriculum()
    assert a == m.curriculum()
    assert len(a['train']) >= 16 and len(a['evaluation']) >= 6
    assert {x['id'] for x in a['train']}.isdisjoint(x['id'] for x in a['evaluation'])
    assert {x['question'] for x in a['train']}.isdisjoint(x['question'] for x in a['evaluation'])
    assert all(x['source'] in m.SOURCES for x in a['train']+a['evaluation'])
    assert a['scope'] == 'CURATED_SEED_ONLY_NO_MARKET_OUTCOMES'


def test_completion_labels_and_length_guard():
    assert m.mask_tokens([1,2], [3,4], 4) == ([1,2,3,4], [-100,-100,3,4])
    with pytest.raises(ValueError):
        m.mask_tokens([1,2], [3,4], 3)
    with pytest.raises(ValueError):
        m.mask_tokens([1,2], [], 4)


def test_verify_git_source_and_detect_wrong_blob(tmp_path):
    repo=tmp_path/'repo'; repo.mkdir()
    def git(*args):
        return subprocess.check_output(['git','-C',str(repo),*args],stderr=subprocess.DEVNULL).decode().strip()
    git('init'); git('config','user.name','Test'); git('config','user.email','test@example.invalid')
    (repo/'source.md').write_text('reviewed',encoding='utf-8')
    git('add','.'); git('commit','-m','source')
    revision=git('rev-parse','HEAD'); blob=git('rev-parse','HEAD:source.md')
    m.verify_sources(repo,revision,{'source.md':blob})
    with pytest.raises(ValueError,match='source'):
        m.verify_sources(repo,revision,{'source.md':'0'*40})


def test_external_output_is_exclusive(tmp_path):
    repo=tmp_path/'repo'; repo.mkdir()
    out=tmp_path/'seed.json'
    m.write_seed(repo,out)
    assert json.loads(out.read_text(encoding='utf-8')) == m.curriculum()
    with pytest.raises(FileExistsError):
        m.write_seed(repo,out)
    with pytest.raises(ValueError):
        m.write_seed(repo,repo/'seed.json')


def test_tampered_corpus_is_rejected(tmp_path):
    p=tmp_path/'seed.json'
    corpus=m.curriculum(); corpus['train'][0]['answer']='unreviewed replacement'
    p.write_text(json.dumps(corpus),encoding='utf-8')
    with pytest.raises(ValueError,match='curated'):
        m.read_seed(p)
