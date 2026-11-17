from prometheus_client import REGISTRY


def sample(name: str, labels: dict) -> float:
    return REGISTRY.get_sample_value(name, labels) or 0


def test_requests_are_counted_by_route_template(client):
    labels = {"method": "GET", "route": "/carts/{cart_id}", "status": "200"}
    before = sample("http_requests_total", labels)
    client.get("/carts/alice")
    client.get("/carts/bob")
    assert sample("http_requests_total", labels) == before + 2


def test_catalog_outage_counts_a_dependency_error(client, catalog):
    labels = {"dependency": "catalog", "kind": "fake catalog is down"}
    before = sample("dependency_errors_total", labels)
    catalog.down = True
    assert client.post("/carts/c1/items", json={"product_id": "p-mug"}).status_code == 503
    assert sample("dependency_errors_total", labels) == before + 1
