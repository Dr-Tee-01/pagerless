import os
import random

import pytest

from app import pricing


def test_normal_build_has_no_bugs(client, monkeypatch):
    monkeypatch.setattr(pricing, "VARIANT", "")
    pricing.load_rules()                                     # no crash
    assert all(client.get("/categories").status_code == 200 for _ in range(10))


def test_error_spike_fails_about_30_percent(client, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setattr(pricing, "VARIANT", "error-spike")
    random.seed(7)
    # raise_server_exceptions=False: answer HTTP 500 like a real server, instead of re-raising into the test
    real = TestClient(app, raise_server_exceptions=False)
    codes = [real.get("/products/not-an-id").status_code for _ in range(200)]
    failures = codes.count(500)
    assert 40 <= failures <= 80, failures                    # ~30% of 200
    assert set(codes) <= {404, 500}


def test_memory_leak_keeps_memory_per_request(client, monkeypatch):
    monkeypatch.setattr(pricing, "VARIANT", "memory-leak")
    before = len(pricing._recent_requests)
    for _ in range(5):
        client.get("/categories")
    client.get("/health")                                    # probes don't leak
    assert len(pricing._recent_requests) == before + 5
    pricing._recent_requests.clear()


def test_crash_on_start_needs_a_missing_setting(monkeypatch):
    monkeypatch.setattr(pricing, "VARIANT", "crash-on-start")
    monkeypatch.delenv("CATALOG_PRICING_SERVICE_URL", raising=False)
    with pytest.raises(KeyError):
        pricing.load_rules()


@pytest.mark.parametrize("variant, call, exc", [
    ("crash-on-start", "load_rules", KeyError),
    ("error-spike", "apply_rules", RuntimeError),
])
def test_tracebacks_do_not_give_the_answer_away(monkeypatch, variant, call, exc):
    """The agent reads these tracebacks in Loki. Python prints each failing source line with its
    comment, plus file and function names: none of it may say this is a planted bug (journal 015)."""
    import traceback

    monkeypatch.setattr(pricing, "VARIANT", variant)
    monkeypatch.setattr(random, "random", lambda: 0.0)          # error-spike: always fail
    monkeypatch.delenv("CATALOG_PRICING_SERVICE_URL", raising=False)
    with pytest.raises(exc) as info:
        getattr(pricing, call)()
    text = "".join(traceback.format_exception(info.value)).lower()
    for giveaway in ("fault", "bug", "scenario", "step 3", "bad", "variant", "chaos", "inject", "leak", "crash"):
        assert giveaway not in text, (giveaway, text)
