from types import SimpleNamespace

import pytest
import httpx

from kalshi_edge.bootstrap import local_d1_480 as d


def example(i=1, actual=1):
    return SimpleNamespace(ticker=f"PRIVATE-{i}", checkpoint_ts_ns=i,
                           actual_yes=actual, probability=.7, issued_p_yes=.8,
                           vector=(.8, 1., 2., 3., 4., 5., 6., .2, 8., .1))


def test_payload_excludes_future_and_identity():
    a = d.payload(example(actual=0))
    assert a == d.payload(example(actual=1))
    assert "PRIVATE" not in str(a)
    assert a["model"] == "d1:3b"
    assert a["state"]["seconds_remaining"] == 480
    assert a["state"]["incumbent_p_yes"] == .8
    assert a["questions"]["settlement"]["type"] == "choice"


def answer(p):
    return {"answers": {"settlement": {"type": "choice",
            "probabilities": {"above": p, "below": 1-p}}}}


@pytest.mark.parametrize("bad", [None, {}, {"answers": {}},
    {"answers": {"settlement": {"type": "choice", "probabilities":
     {"above": .8, "below": .8}}}}, answer(float("nan")), answer(True)])
def test_invalid_response_rejected(bad):
    with pytest.raises(ValueError):
        d.parse_probability(bad)


def test_local_request():
    def handle(req):
        assert str(req.url) == "http://127.0.0.1:11434/v1/systemone"
        return httpx.Response(200, json=answer(.9))
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert d.infer(client, example()) == .9


def test_matched_metrics():
    rows = [example(1, 1), example(2, 0)]
    scores = iter([.9, .1])
    result = d.evaluate(rows, lambda row: next(scores), limit=2)
    assert result["evaluated"] == 2
    assert result["d1"]["accuracy"] == 1
    assert result["incumbent"]["accuracy"] == .5
    assert result["d1"]["brier"] == pytest.approx(.01)


def test_failure_not_silently_dropped():
    def fail(row):
        raise ValueError("bad response")
    with pytest.raises(ValueError):
        d.evaluate([example()], fail, limit=1)


def test_empty_cohort_does_not_call_model():
    result = d.evaluate([], lambda row: pytest.fail("unexpected call"), limit=10)
    assert result["status"] == "NO_ELIGIBLE_DATA"
    assert result["evaluated"] == 0
