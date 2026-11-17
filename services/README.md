# services/ — ShopVerse, the app we break

The e-commerce microservices that Pagerless watches and repairs. One folder per service, each with its own code, Dockerfile and tests.

| Service | Phase | Uses |
|---|---|---|
| `hello` | 0.2 | Nothing: the learning service for Docker and Kubernetes basics |
| `gateway` ✅ | 1.3 | The only public entry point: routes to catalog/cart, own-cart-only, Redis token-bucket rate limiting (db 1) |
| `catalog` ✅ | 1.1 | MongoDB: products CRUD, search, categories. Needs `docker compose up -d mongo` |
| `cart` ✅ | 1.2 | Redis (carts, sliding TTL) + calls catalog. Needs `docker compose up -d redis` |
| `payment`, `orders`, `notifier` | 5.2 | Kafka |
| `loadgen` ✅ | 1.6 | Locust fake shoppers: weighted journeys + fast-forwarded daily curve; runs in namespace `loadgen` |
