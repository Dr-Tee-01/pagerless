from prometheus_client import REGISTRY, generate_latest


def count(route: str, status: str, method: str = "GET") -> float:
    return REGISTRY.get_sample_value("http_requests_total", {"method": method, "route": route, "status": status}) or 0


def test_requests_are_counted_by_route_template(client):
    before = count("/products/{product_id}", "404")
    client.get("/products/not-an-id")
    client.get("/products/6afc06abe9b04523303905de")
    # two different ids, ONE time series (the template), so cardinality stays bounded
    assert count("/products/{product_id}", "404") == before + 2


def test_probes_are_not_counted(client):
    before = count("/health", "200")
    client.get("/health")
    client.get("/ready")
    assert count("/health", "200") == before == 0


def test_duration_histogram_is_exported(client):
    client.get("/categories")
    text = generate_latest().decode()
    assert "http_request_duration_seconds_bucket" in text
    assert 'route="/categories"' in text
