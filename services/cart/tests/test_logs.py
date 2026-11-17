import json
import logging

from app import logs


def test_log_line_is_one_json_object():
    record = logging.LogRecord("x", logging.ERROR, __file__, 1, "boom %s", ("now",), None)
    record.request_id = "rid-1"
    record.status = 503
    line = logs.JsonFormatter().format(record)
    entry = json.loads(line)  # must be valid JSON on ONE line
    assert "\n" not in line
    assert entry["level"] == "ERROR" and entry["msg"] == "boom now" and entry["service"] == "cart"
    assert entry["request_id"] == "rid-1" and entry["status"] == 503 and entry["ts"].endswith("Z")


def test_request_id_is_echoed_and_on_the_access_line(client, caplog):
    caplog.set_level(logging.INFO, logger="access")
    response = client.get("/carts/alice", headers={**{}, "X-Request-ID": "test-rid-42"})
    assert response.headers["X-Request-ID"] == "test-rid-42"
    lines = [r for r in caplog.records if r.name == "access" and r.request_id == "test-rid-42"]
    assert len(lines) == 1
    assert lines[0].status == response.status_code and lines[0].route == "/carts/{cart_id}"


def test_request_id_is_generated_when_missing(client):
    assert len(client.get("/carts/alice", headers={}).headers["X-Request-ID"]) == 16


def test_probes_are_not_logged(client, caplog):
    caplog.set_level(logging.INFO, logger="access")
    client.get("/health")
    assert not [r for r in caplog.records if r.name == "access" and getattr(r, "path", "") == "/health"]


def test_catalog_client_forwards_the_request_id():
    import asyncio

    import httpx2

    from app.catalog_client import Catalog

    seen = {}

    def handler(request):
        seen["request_id"] = request.headers.get("x-request-id")
        return httpx2.Response(404)

    async def call():
        catalog = Catalog(transport=httpx2.MockTransport(handler))
        token = logs.REQUEST_ID.set("rid-from-gateway")
        try:
            return await catalog.get_product("p1")
        finally:
            logs.REQUEST_ID.reset(token)
            await catalog.aclose()

    assert asyncio.run(call()) is None
    assert seen["request_id"] == "rid-from-gateway"
