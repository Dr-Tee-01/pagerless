"""The tool menu the model is offered, and the one place tool calls are executed (step 4.2).

    box = Toolbox.for_agent()                 # Kubernetes as pagerless-agent, Prometheus, Loki
    llm.complete(history, tools=box.specs)    # offer the menu
    box.run(call)                             # -> a JSON-able dict (errors become {"error": ...})

Rules (ADR-0019):
  - read-only tools only, each with a fixed argument schema: NEVER a generic "run kubectl" tool,
    which would bypass every filter (chaos events, chaos metrics, secrets)
  - a tool error is returned to the model as data, so it can correct itself (bad PromQL, wrong name)
  - every result is capped at MAX_RESULT_CHARS (results are re-sent on every later model call)
  - results are DATA, not instructions: logs could contain text aimed at the model (prompt injection)
"""

import json
from typing import Any, Callable

from pagerless.llm import ToolCall, ToolSpec
from pagerless.kb import store as kb
from pagerless.tools import k8s, observe, traces
from pagerless.tools.kube import KubeAPI, KubeError

MAX_RESULT_CHARS = 6000
K8S_SERVICES = list(k8s.SERVICES)
LOG_SERVICES = list(observe.LOG_SERVICES)

SPECS = [
    ToolSpec("get_pods",
             "List the pods of one ShopVerse service in namespace shop: image (release), ReplicaSet, readiness, "
             "restart count, current state and the reason/exit code of the last crash (e.g. OOMKilled 137).",
             {"type": "object", "properties": {"service": {"type": "string", "enum": K8S_SERVICES}},
              "required": ["service"]}),
    ToolSpec("get_deploy_history",
             "Release history of one service, newest first: revision, image, change-cause, how long ago it was "
             "created, replicas/ready, which one is current; plus rollout conditions. Use it to check whether "
             "a problem started right after a release.",
             {"type": "object", "properties": {"service": {"type": "string", "enum": K8S_SERVICES}},
              "required": ["service"]}),
    ToolSpec("get_events",
             "Recent Kubernetes events in namespace shop (pod kills, scheduling, image pulls, probe failures, "
             "back-offs), oldest first. Optionally only for one service.",
             {"type": "object", "properties": {
                 "service": {"type": "string", "enum": K8S_SERVICES},
                 "minutes": {"type": "integer", "minimum": 1, "maximum": 60, "description": "Look-back window (default 30)."}}}),
    ToolSpec("query_metrics",
             "Run a PromQL query against Prometheus. minutes=0 returns the current value per series; minutes>0 "
             "returns min/max/last per series over that window. Useful metrics: "
             "http_requests_total{app,route,status} (counter), http_request_duration_seconds_bucket{app,route,le}, "
             "upstream_requests_total{app,upstream,outcome}, dependency_errors_total{app,dependency,kind}, "
             "container_memory_working_set_bytes{namespace=\"shop\",pod,container}, "
             "container_cpu_cfs_throttled_periods_total, kube_pod_container_status_restarts_total{namespace=\"shop\"}. "
             "Apps: gateway, cart, catalog. Use rate(...[1m]) on counters.",
             {"type": "object", "properties": {
                 "promql": {"type": "string"},
                 "minutes": {"type": "integer", "minimum": 0, "maximum": 180}},
              "required": ["promql"]}),
    ToolSpec("search_logs",
             "Search one service's JSON logs (namespace shop) in Loki: the most common messages in the window "
             "plus the newest matching lines (with request_id/trace_id and the exception's last line).",
             {"type": "object", "properties": {
                 "service": {"type": "string", "enum": LOG_SERVICES},
                 "contains": {"type": "string", "description": "Only lines containing this text."},
                 "level": {"type": "string", "enum": ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]},
                 "minutes": {"type": "integer", "minimum": 1, "maximum": 180, "description": "Default 15."}},
              "required": ["service"]}),
    ToolSpec("get_traces",
             "Recent traces (Tempo) of requests that touched one service, by default only FAILING ones. For each: the "
             "path from the entry point down to the DEEPEST failing span (where it broke; its callers only report "
             "it), the span with the most self time (where time went), and per-trace services. Use it to tell the "
             "origin of a failure from services that are only downstream victims.",
             {"type": "object", "properties": {
                 "service": {"type": "string", "enum": list(traces.TRACE_SERVICES)},
                 "errors_only": {"type": "boolean", "description": "Default true; false = all traces (e.g. for slowness)."},
                 "minutes": {"type": "integer", "minimum": 1, "maximum": 60, "description": "Default 10."},
                 "min_duration_ms": {"type": "integer", "minimum": 0, "description": "Only traces slower than this."}},
              "required": ["service"]}),
    ToolSpec("get_service_graph",
             "Who calls whom, from a sample of recent traces: per edge (caller → callee, including databases) the "
             "calls, errors, error rate, median and max latency. A high error rate or latency on an edge shows "
             "which dependency is failing.",
             {"type": "object", "properties": {
                 "minutes": {"type": "integer", "minimum": 1, "maximum": 60, "description": "Default 10."}}}),
    ToolSpec("search_knowledge",
             "Search the team's runbooks (and notes from past investigations) for background knowledge: what a "
             "symptom or error usually means and what to check. Returns the 3 most relevant sections. This is "
             "general knowledge, NOT evidence about the current incident: confirm anything with the other tools.",
             {"type": "object", "properties": {
                 "query": {"type": "string", "description": "Describe the symptom or error, e.g. 'cart 503 Timeout connecting to redis'."}},
              "required": ["query"]}),
]


class Toolbox:
    def __init__(self, api: KubeAPI, transport=None):
        self.api, self.transport = api, transport
        self.specs = SPECS
        self._impl: dict[str, Callable[..., dict]] = {
            "get_pods": lambda service: k8s.get_pods(self.api, service),
            "get_deploy_history": lambda service: k8s.get_deploy_history(self.api, service),
            "get_events": lambda service=None, minutes=30: k8s.get_events(self.api, service, int(minutes)),
            "query_metrics": lambda promql, minutes=0: observe.query_metrics(promql, int(minutes), transport=self.transport),
            "search_logs": lambda service, contains=None, level=None, minutes=15:
                observe.search_logs(service, contains, level, int(minutes), transport=self.transport),
            "get_traces": lambda service, errors_only=True, minutes=10, min_duration_ms=0:
                traces.get_traces(service, bool(errors_only), int(minutes), int(min_duration_ms), transport=self.transport),
            "get_service_graph": lambda minutes=10: traces.get_service_graph(int(minutes), transport=self.transport),
            "search_knowledge": lambda query: {"query": query, "results": kb.search(str(query)[:300])},
        }

    @classmethod
    def for_agent(cls) -> "Toolbox":
        return cls(KubeAPI.for_agent())

    def run(self, call: ToolCall) -> dict[str, Any]:
        fn = self._impl.get(call.name)
        if fn is None:
            return {"error": f"unknown tool {call.name!r}; available: {', '.join(self._impl)}"}
        try:
            result = fn(**call.arguments)
        except TypeError as exc:                               # wrong/missing arguments from the model
            return {"error": f"bad arguments for {call.name}: {exc}"}
        except (ValueError, KubeError, observe.ObserveError, traces.TraceError, RuntimeError) as exc:
            return {"error": str(exc)}
        return shrink(result)


def shrink(result: dict[str, Any], limit: int = MAX_RESULT_CHARS) -> dict[str, Any]:
    """Keep a result under `limit` chars WITHOUT breaking its JSON: drop items from the end of its
    longest list (log lines, events, series…) and say how many were dropped. Cutting the text instead
    would hand the model half a JSON document."""
    size = len(json.dumps(result, default=str))
    if size <= limit:
        return result
    result = dict(result)
    dropped: dict[str, int] = {}
    while len(json.dumps(result, default=str)) > limit:
        lists = [(k, v) for k, v in result.items() if isinstance(v, list) and v]
        if not lists:
            return {"error": f"result too large ({size} chars) and not shrinkable; narrow the query"}
        key, longest = max(lists, key=lambda kv: len(json.dumps(kv[1], default=str)))
        result[key] = longest[: len(longest) // 2] if len(longest) > 1 else []
        dropped[key] = dropped.get(key, 0) + len(longest) - len(result[key])
    result["shrunk"] = {"dropped_items": dropped, "note": f"result was {size} chars; narrow the query for more"}
    return result
