"""Step 10.3: the MCP server offers the agent's read-only tools, nothing that changes the cluster."""

import json

import anyio
import mcp

from pagerless.mcpserver import build


class FakeBox:
    def __init__(self):
        self.calls = []

    def run(self, call):
        self.calls.append((call.name, call.arguments))
        if call.name == "query_metrics" and "bad(" in call.arguments.get("promql", ""):
            return {"error": "bad PromQL"}
        return {"tool": call.name, "args": call.arguments}


def session(fn):
    box = FakeBox()
    server = build(box_factory=lambda: box)

    async def go():
        async with mcp.Client(server) as client:
            return await fn(client)
    return anyio.run(go), box


def test_offers_the_read_only_tools_and_nothing_that_writes():
    tools, _ = session(lambda c: c.list_tools())
    names = {t.name for t in tools.tools}
    assert names == {"cluster_overview", "get_pods", "get_deploy_history", "get_events", "query_metrics",
                     "search_logs", "get_traces", "get_service_graph"}
    assert not names & {"rollback", "restart", "scale", "drain", "request", "search_knowledge"}
    assert all(t.annotations.read_only_hint for t in tools.tools)


def test_calls_go_through_the_toolbox_and_errors_come_back_as_data():
    async def calls(c):
        ok = await c.call_tool("get_pods", {"service": "cart"})
        bad = await c.call_tool("query_metrics", {"promql": "bad("})
        unknown = await c.call_tool("rollback", {"service": "catalog"})
        return ok, bad, unknown
    (ok, bad, unknown), box = session(calls)
    assert json.loads(ok.content[0].text) == {"tool": "get_pods", "args": {"service": "cart"}} and not ok.is_error
    assert bad.is_error and "bad PromQL" in bad.content[0].text
    assert unknown.is_error and "unknown tool" in unknown.content[0].text
    assert ("rollback", {"service": "catalog"}) not in box.calls        # never reached the toolbox


def test_overview_looks_at_every_service():
    res, box = session(lambda c: c.call_tool("cluster_overview", {}))
    body = json.loads(res.content[0].text)
    assert {"gateway", "cart", "catalog"} <= set(body["pods"]) and "gateway_p95_seconds_5m" in body
    assert sum(name == "get_pods" for name, _ in box.calls) == len(body["pods"])
