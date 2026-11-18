"""Correlator: grouping in Redis and suspect ranking. Needs local Redis (docker compose up -d redis), db 13."""

import pytest

from pagerless.correlator.alerts import Alert, mentioned
from pagerless.correlator.correlate import Correlator, rank
from pagerless.correlator.topology import dependencies, depth

URL = "redis://localhost:6379/13"


def a(t, service, what="x", source="logs", mentions=()):
    return Alert(t, source, service, what, list(mentions))


def test_topology():
    assert dependencies("gateway") >= {"cart", "redis", "catalog", "mongo"}
    assert depth("gateway") == 0 and depth("cart") == 1 and depth("redis") == 2


def test_redis_outage_ranks_redis_first_not_its_victims():
    alerts = [a(0, "gateway", "new: gateway · ERROR · GET /api/cart -> 503"),
              a(1, "gateway", "new: gateway · WARNING · rate limiter unavailable", mentions=["redis"]),
              a(2, "cart", "new: cart · ERROR · redis error | ConnectionError … redis", mentions=["redis"]),
              a(3, "cart", "new: cart · ERROR · GET /carts/{cart_id} -> 503"),
              a(4, "orders", "new: orders · WARNING · cart unavailable")]
    suspects = [s for s, _ in rank(alerts)]
    assert suspects[0] == "redis" and suspects.index("cart") < suspects.index("gateway")


def test_a_slow_catalog_outranks_the_gateway_it_slows_down():
    alerts = [a(0, "gateway", "gateway_p95 …", "baseline"), a(0, "catalog", "catalog_p95 …", "baseline"),
              a(0, "cart", "cart_p95 …", "baseline")]
    assert rank(alerts)[0][0] == "catalog"            # cart depends on catalog too: also a victim


def test_mentions_are_found_in_text():
    assert mentioned("Error 111 connecting to redis:6379") == ["redis"]


@pytest.fixture()
def corr():
    c = Correlator(URL, namespace="test")
    c.clear()
    yield c
    c.clear()


def test_alerts_close_in_time_make_one_incident_and_a_quiet_gap_starts_another(corr):
    for t in (0, 30, 60, 290, 500):                   # each within 5 min of the previous one
        corr.ingest(a(t, "cart"))
    corr.ingest(a(1200, "catalog"))                    # 700 s of quiet: a new incident
    incidents = corr.incidents()
    assert [len(i.alerts) for i in incidents] == [5, 1]
    assert (incidents[0].start, incidents[0].end) == (0, 500)
    assert [x.t for x in corr.recent(incidents[0].id, since=100)] == [290, 500]   # the sliding window
