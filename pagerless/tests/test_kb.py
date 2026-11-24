"""Knowledge base: chunking, the answer-key guard, and that runbooks don't leak the eval (no cluster/API)."""

import re

import pytest

from pagerless.kb import store

SCENARIO_WORDS = ["chaos", "partition-", "delay-catalog", "bad-deploy", "pod-kill", "cpu-stress", "sre_bench",
                  "ground_truth", "BUILD_VARIANT", "0.10.1", "0.10.2", "0.10.3", "pricing rule"]


def test_runbooks_are_chunked_by_section_with_their_title():
    cs = store.chunks(store.RUNBOOKS / "redis.md")
    assert len(cs) == 3 and all(c["text"].startswith("Redis (carts, rate limits) — ") for c in cs)


def test_runbooks_never_name_scenarios_or_the_answer_key():
    for p in store.RUNBOOKS.glob("*.md"):
        text = p.read_text().lower()
        hits = [w for w in SCENARIO_WORDS if w.lower() in text and p.name != "README.md"]
        assert not hits, f"{p.name} mentions {hits}"


@pytest.mark.parametrize("url", ["mongodb://localhost:27018", "mongodb://localhost:27028", "mongodb://x/sre_bench"])
def test_the_knowledge_base_refuses_the_answer_keys_database(monkeypatch, url):
    monkeypatch.setenv("KB_MONGO_URL", url)
    with pytest.raises(PermissionError):
        store._client()
