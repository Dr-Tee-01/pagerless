"""logs.py (identical in every service): crashes keep their request context; messages use route templates.

Journal 015/018: unhandled exceptions used to be logged by uvicorn with no request_id/trace_id, and
access-log messages contained concrete ids (one Loki series per product).
"""

import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import logs


class Collect(logging.Handler):
    """logs.setup() replaces the root handlers (so pytest's caplog sees nothing): collect after setup."""

    def __init__(self):
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


def make_app() -> tuple[TestClient, Collect]:
    logs.setup("test")
    sink = Collect()
    logging.getLogger().addHandler(sink)
    app = FastAPI()
    logs.install(app)

    @app.get("/items/{item_id}")
    async def item(item_id: str):
        if item_id == "boom":
            raise RuntimeError("pricing rule not found")
        return {"id": item_id}

    return TestClient(app, raise_server_exceptions=False), sink


def test_unhandled_exception_is_logged_with_its_request_id():
    client, sink = make_app()
    r = client.get("/items/boom", headers={"X-Request-ID": "req-123"})
    assert r.status_code == 500 and r.json() == {"detail": "internal server error"}
    assert r.headers["X-Request-ID"] == "req-123"
    crash = [rec for rec in sink.records if rec.name == "unhandled"]
    assert len(crash) == 1
    rec = crash[0]
    assert rec.request_id == "req-123" and rec.exc_info is not None
    assert rec.route == "/items/{item_id}" and rec.error == "RuntimeError: pricing rule not found"
    assert "pricing rule not found" in logs.JsonFormatter().format(rec)          # traceback in the JSON line
    assert not any("Exception in ASGI application" in rec.getMessage() for rec in sink.records)


def test_access_messages_use_the_route_template_not_the_id():
    client, sink = make_app()
    client.get("/items/6afc488cadb62c4a2b54417d")
    client.get("/items/boom")
    client.get("/nope")
    msgs = [rec.getMessage() for rec in sink.records if rec.name == "access"]
    assert msgs == ["GET /items/{item_id} -> 200", "GET /items/{item_id} -> 500", "GET <unmatched> -> 404"]
    first = next(rec for rec in sink.records if rec.name == "access")
    assert first.path == "/items/6afc488cadb62c4a2b54417d"                      # the concrete path is still a field
