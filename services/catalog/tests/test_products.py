def make(client, **overrides) -> dict:
    """Create a product through the API and return it."""
    body = {"name": "Test Kettle", "category": "kitchen", "price_cents": 99900, "stock": 5} | overrides
    response = client.post("/products", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_health_and_ready(client):
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").json() == {"status": "ready", "database": "ok"}


def test_create_then_get(client):
    created = make(client, tags=["steel"])
    assert created["id"]
    fetched = client.get(f"/products/{created['id']}").json()
    assert fetched == created


def test_unknown_or_malformed_id_is_404(client):
    assert client.get("/products/6afc06abe9b04523303905de").status_code == 404  # valid format, no such product
    assert client.get("/products/not-an-id").status_code == 404                  # not even a valid ObjectId


def test_validation_rejects_bad_input(client):
    assert client.post("/products", json={"name": "x", "category": "y", "price_cents": -1}).status_code == 422
    assert client.post("/products", json={"category": "y", "price_cents": 100}).status_code == 422  # no name


def test_update_changes_only_sent_fields(client):
    product = make(client)
    updated = client.patch(f"/products/{product['id']}", json={"stock": 42}).json()
    assert updated["stock"] == 42
    assert updated["name"] == product["name"]  # untouched


def test_delete(client):
    product = make(client)
    assert client.delete(f"/products/{product['id']}").status_code == 204
    assert client.get(f"/products/{product['id']}").status_code == 404
    assert client.delete(f"/products/{product['id']}").status_code == 404  # already gone


def test_filter_by_category_sorted_by_price(client):
    make(client, name="Expensive Pan", price_cents=300000)
    make(client, name="Cheap Pan", price_cents=10000)
    make(client, name="Football", category="sports", price_cents=5000)
    body = client.get("/products", params={"category": "kitchen"}).json()
    assert [p["name"] for p in body["items"]] == ["Cheap Pan", "Expensive Pan"]
    assert body["total"] == 2


def test_price_range(client):
    for price in (1000, 5000, 9000):
        make(client, price_cents=price)
    body = client.get("/products", params={"min_price": 2000, "max_price": 9000}).json()
    assert [p["price_cents"] for p in body["items"]] == [5000, 9000]


def test_text_search_ranks_name_matches_first(client):
    make(client, name="Blue Kettle", description="boils water")
    make(client, name="Teapot", description="pairs well with a kettle")
    make(client, name="Football", category="sports", description="round")
    names = [p["name"] for p in client.get("/products", params={"q": "kettle"}).json()["items"]]
    assert names == ["Blue Kettle", "Teapot"]  # name match weighs 3x a description match


def test_pagination(client):
    for i in range(5):
        make(client, name=f"Item {i}", price_cents=100 * (i + 1))
    page = client.get("/products", params={"limit": 2, "skip": 2}).json()
    assert [p["price_cents"] for p in page["items"]] == [300, 400]
    assert page["total"] == 5 and page["count"] == 2


def test_categories_aggregation(client):
    make(client, category="books", price_cents=1000)
    make(client, category="books", price_cents=3000)
    make(client, category="toys", price_cents=500)
    assert client.get("/categories").json() == [
        {"category": "books", "products": 2, "avg_price_cents": 2000},
        {"category": "toys", "products": 1, "avg_price_cents": 500},
    ]
