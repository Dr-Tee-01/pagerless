"""Investigation loop tests (step 4.3): MockClient + a fake toolbox. No network, no quota."""

import json

import httpx2
import pytest

from pagerless.agent import prompts
from pagerless.agent.investigate import investigate
from pagerless.llm import FallbackClient, Message, RateLimited, Response, ToolCall, Usage
from pagerless.llm.gemini import GeminiClient
from pagerless.llm.mock import MockClient, tool_call
from pagerless.tools.registry import SPECS

REPORT = {"fault_type": "bad_deploy", "root_cause_service": "catalog", "root_cause_component": "release catalog 0.9.2",
          "summary": "s", "evidence": ["e"], "confidence": 0.9, "suggested_fix": "roll back"}


class FakeToolbox:
    specs = SPECS

    def __init__(self, results=None):
        self.results = results or {}
        self.calls: list[ToolCall] = []

    def run(self, call):
        self.calls.append(call)
        return self.results.get(call.name, {"ok": True})


def quiet(_msg):
    pass


def test_happy_path_gathers_evidence_then_writes_a_structured_report():
    llm = MockClient([tool_call("get_deploy_history", {"service": "catalog"}),
                      tool_call("search_logs", {"service": "catalog", "level": "ERROR"}),
                      "The 0.9.2 release raises RuntimeError on product reads.",
                      json.dumps(REPORT)])
    box = FakeToolbox({"search_logs": {"lines": [{"msg": "boom"}]}})
    inv = investigate(llm, box, "gateway 5xx high", log=quiet)
    assert inv.report == REPORT and inv.error is None
    assert inv.stop_reason == "model finished"
    assert [(s.step, s.tool) for s in inv.steps] == [(1, "get_deploy_history"), (2, "search_logs")]
    assert inv.model_calls == 4 and inv.notes == ["The 0.9.2 release raises RuntimeError on product reads."]
    final = llm.requests[-1]
    assert final.tool_choice == "none" and final.response_schema == prompts.REPORT_SCHEMA
    assert final.messages[-1].text == prompts.FINAL
    first = llm.requests[0]
    assert first.system == prompts.SYSTEM and first.tools == SPECS and "gateway 5xx high" in first.messages[0].text
    tool_msgs = [m for m in llm.requests[2].messages if m.role == "tool"]
    assert json.loads(tool_msgs[-1].text) == {"lines": [{"msg": "boom"}]}


def test_step_limit_still_produces_a_report():
    llm = MockClient([tool_call("get_pods", {"service": "cart"})] * 3 + [json.dumps(REPORT | {"confidence": 0.4})])
    inv = investigate(llm, FakeToolbox(), "x", max_steps=3, log=quiet)
    assert inv.stop_reason == "step limit (3)" and len(inv.steps) == 3 and inv.report["confidence"] == 0.4


def test_token_budget_stops_gathering():
    big = Response("", (ToolCall("c", "get_pods", {"service": "cart"}),), Usage(150_000, 10), "m", "STOP", 0.0,
                   Message(role="assistant", tool_calls=(ToolCall("c", "get_pods", {"service": "cart"}),)))
    llm = MockClient([big, big, json.dumps(REPORT)])
    inv = investigate(llm, FakeToolbox(), "x", max_input_tokens=200_000, log=quiet)
    assert inv.stop_reason.startswith("token budget") and len(inv.steps) == 2 and inv.report


def test_tool_errors_are_recorded_and_shown_to_the_model():
    llm = MockClient([tool_call("query_metrics", {"promql": "rate("}), "done", json.dumps(REPORT)])
    box = FakeToolbox({"query_metrics": {"error": "Prometheus: bad_data: parse error"}})
    inv = investigate(llm, box, "x", log=quiet)
    assert inv.steps[0].error == "Prometheus: bad_data: parse error"
    assert "parse error" in [m for m in llm.requests[1].messages if m.role == "tool"][0].text


@pytest.mark.parametrize("bad", [{"fault_type": "aliens"}, REPORT | {"root_cause_service": "mongo-ish"}, ["not", "a", "dict"]])
def test_reports_outside_the_vocabulary_are_rejected(bad):
    inv = investigate(MockClient(["done", json.dumps(bad)]), FakeToolbox(), "x", log=quiet)
    assert inv.report is None and inv.error.startswith("ValueError")


def test_confidence_is_clamped():
    inv = investigate(MockClient(["done", json.dumps(REPORT | {"confidence": 7})]), FakeToolbox(), "x", log=quiet)
    assert inv.report["confidence"] == 1.0


def test_llm_failure_is_recorded_not_raised():
    class Down:
        name = "down"

        def complete(self, *a, **k):
            raise RateLimited("quota", 60000)

    inv = investigate(Down(), FakeToolbox(), "x", log=quiet)
    assert inv.report is None and inv.error.startswith("RateLimited")


def test_the_prompt_contains_nothing_from_the_answer_key():
    text = (prompts.SYSTEM + prompts.FINAL + json.dumps(prompts.REPORT_SCHEMA)).lower()
    for leak in ("sre_bench", "ground_truth", "scenario", "chaos", "sb-", "0.9.1", "0.9.3", "0.10.1", "0.10.3", "build_variant",
                 "pod-kill", "partition-catalog", "memory-leak", "error-spike", "crash-on-start"):
        assert leak not in text, leak
    assert set(prompts.FAULT_TYPES) >= {"pod_crash", "network_latency", "network_partition", "cpu_saturation", "bad_deploy"}


# ---- LLM-layer changes made for the loop ----------------------------------------------------------

def test_gemini_tool_choice_none_and_text_after_tool_results_share_a_turn():
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx2.Response(200, json={"candidates": [{"content": {"role": "model", "parts": [{"text": "{}"}]}}]})

    c = GeminiClient("m", api_key="k" * 20, transport=httpx2.MockTransport(handler))
    call = ToolCall("c1", "get_pods", {"service": "cart"})
    c.complete([Message.user("go"), Message(role="assistant", tool_calls=(call,)), Message.tool_result(call, {"ok": 1}),
                Message.user("write the report")], tools=SPECS, tool_choice="none")
    body = seen[0]
    assert body["toolConfig"] == {"functionCallingConfig": {"mode": "NONE"}}
    last = body["contents"][-1]
    assert last["role"] == "user" and "functionResponse" in last["parts"][0] and last["parts"][1] == {"text": "write the report"}


def test_fallback_sticks_to_the_model_that_answered():
    class Flaky:
        def __init__(self, name, fail_times):
            self.name, self.fail_times, self.calls = name, fail_times, 0

        def complete(self, messages, **kw):
            self.calls += 1
            if self.calls <= self.fail_times:
                raise RateLimited("quota")
            return MockClient([self.name]).complete(messages)

    a, b = Flaky("a", 1), Flaky("b", 0)
    fb = FallbackClient([a, b])
    assert fb.complete([Message.user("1")]).text == "b"         # a failed → b
    assert fb.complete([Message.user("2")]).text == "b"         # stays on b (a would work now, but signatures)
    assert a.calls == 1


def test_events_tell_the_story_in_order_and_a_broken_listener_changes_nothing():
    script = [tool_call("get_pods", {"service": "cart"}), "cart pods are fine", json.dumps(REPORT)]
    seen = []
    investigate(MockClient(list(script)), FakeToolbox(), "gateway 5xx high", log=quiet, events=seen.append)
    assert [e["kind"] for e in seen] == ["started", "tool_call", "tool_result", "thought", "report", "finished"]
    assert seen[1]["tool"] == "get_pods" and seen[2]["chars"] > 0 and seen[4]["report"] == REPORT

    def broken(_e):
        raise RuntimeError("redis down")
    inv = investigate(MockClient(list(script)), FakeToolbox(), "gateway 5xx high", log=quiet, events=broken)
    assert inv.report == REPORT                                   # the live view failing never breaks a diagnosis
