# services/ — ShopVerse, the app we break

The e-commerce microservices that Pagerless watches and repairs. One folder per service, each with its own code, Dockerfile and tests.

| Service | Phase | Uses |
|---|---|---|
| `hello` | 0.2 | Nothing: the learning service for Docker and Kubernetes basics |
| `gateway` ✅ | 1.3 | The only public entry point: routes to catalog/cart/orders (checkout, 5.2), own-cart/own-orders-only, Redis token-bucket rate limiting (db 1) |
| `catalog` ✅ | 1.1 | MongoDB: products CRUD, search, categories. Needs `docker compose up -d mongo` |
| `cart` ✅ | 1.2 | Redis (carts, sliding TTL) + calls catalog. Needs `docker compose up -d redis` |
| `orders` ✅ | 5.2 | Checkout: MongoDB db `orders` (Idempotency-Key unique, outbox flag) + calls cart; publishes `order.placed`, reads `payments`. Tests need `docker compose up -d mongo kafka` |
| `payment` ✅ | 5.2 | MOCK payments: reads `orders`, one charge per order (MongoDB db `payment`), publishes `payments` |
| `notifier` ✅ | 5.2 | Reads `payments`, one notification per event (MongoDB db `notifier`) |
| `loadgen` ✅ | 1.6 | Locust fake shoppers: weighted journeys + fast-forwarded daily curve; runs in namespace `loadgen` |
