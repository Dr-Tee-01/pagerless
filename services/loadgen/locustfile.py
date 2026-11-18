"""Fake shoppers for ShopVerse (step 1.6), run with Locust.

Each simulated user is one shopper with their own X-User-Id (so their own cart and their
own rate-limit bucket). Every 1-3 s they do ONE action, chosen with realistic weights:
looking (categories, search, product pages) is common; changing the cart is rarer.

How many shoppers are active follows a DAILY CURVE (quiet at night, peaks at lunch and
in the evening), fast-forwarded: one simulated day lasts DAY_SECONDS real seconds, and follows the
wall clock (simulated midnight at every multiple of DAY_SECONDS since the epoch: hh:00, hh:10 … UTC).

Settings (environment variables):
  LOAD_SHAPE   day (default) | constant
  DAY_SECONDS  length of one simulated day in real seconds (default 600 = 10 minutes)
  PEAK_USERS   shoppers at the busiest moment (default 40)
  NIGHT_USERS  shoppers at the quietest moment (default 4)
  USERS        shoppers in constant mode (default 20)
  SPAWN_RATE   max shoppers started/stopped per second (default 10)
  SUMMARY_EVERY  seconds between one-line summaries in the log (default 30)
  WAIT_MIN / WAIT_MAX  seconds of "think time" between a shopper's actions (default 1 / 3;
               0 / 0 = stress test)

Run:   uv run locust -H http://localhost:8007 --headless            (from services/loadgen)
       uv run locust -H http://localhost:8007                        (web UI on :8089)
"""

import logging
import os
import random
import time
import uuid

import gevent
from locust import HttpUser, LoadTestShape, between, events, task

log = logging.getLogger("loadgen")

CATEGORIES = ["books", "electronics", "kitchen", "sports", "toys", "beauty", "garden", "office"]
SEARCH_WORDS = ["kettle", "lamp", "yoga", "keyboard", "chair", "puzzle", "shampoo", "headphones",
                "notebook", "planter", "football", "robot", "blender", "atlas", "sunscreen"]


class Shopper(HttpUser):
    # "Think time" between actions, like a real person. WAIT_MIN=0 WAIT_MAX=0 = stress test (no pauses).
    wait_time = between(float(os.getenv("WAIT_MIN", "1")), float(os.getenv("WAIT_MAX", "3")))

    def on_start(self) -> None:
        self.user_id = f"shopper-{uuid.uuid4().hex[:10]}"
        self.client.headers["X-User-Id"] = self.user_id
        self.seen_products: list[str] = []
        self.in_cart: list[str] = []
        self.browse_category()  # land on the shop and see some products first

    # ── helpers ──────────────────────────────────────────────────────────────

    def _remember(self, response) -> None:
        try:
            items = response.json().get("items", [])
        except ValueError:
            return
        for p in items[:10]:
            if p["id"] not in self.seen_products:
                self.seen_products.append(p["id"])
        del self.seen_products[:-50]  # keep the last 50

    def _check(self, response, ok=(200,)) -> None:
        """Mark expected business answers as success, everything else as failure (with a reason)."""
        if response.status_code in ok:
            response.success()
        elif response.status_code == 429:
            response.failure("429 rate limited")
        else:
            response.failure(f"HTTP {response.status_code}")

    # ── what a shopper does (weights = how often) ────────────────────────────

    @task(4)
    def browse_category(self) -> None:
        category = random.choice(CATEGORIES)
        with self.client.get(f"/api/products?category={category}&limit=20",
                             name="/api/products?category=[c]", catch_response=True) as r:
            self._check(r)
            if r.status_code == 200:
                self._remember(r)

    @task(3)
    def search(self) -> None:
        with self.client.get(f"/api/products?q={random.choice(SEARCH_WORDS)}&limit=10",
                             name="/api/products?q=[word]", catch_response=True) as r:
            self._check(r)
            if r.status_code == 200:
                self._remember(r)

    @task(1)
    def categories(self) -> None:
        with self.client.get("/api/categories", catch_response=True) as r:
            self._check(r)

    @task(4)
    def view_product(self) -> None:
        if not self.seen_products:
            return self.browse_category()
        with self.client.get(f"/api/products/{random.choice(self.seen_products)}",
                             name="/api/products/[id]", catch_response=True) as r:
            self._check(r)

    @task(2)
    def add_to_cart(self) -> None:
        if not self.seen_products:
            return self.browse_category()
        product_id = random.choice(self.seen_products)
        with self.client.post("/api/cart/items", json={"product_id": product_id, "quantity": random.randint(1, 2)},
                              catch_response=True) as r:
            self._check(r, ok=(201, 409))  # 409 "only N in stock" is a normal shop answer, not an error
            if r.status_code == 201 and product_id not in self.in_cart:
                self.in_cart.append(product_id)

    @task(2)
    def view_cart(self) -> None:
        with self.client.get("/api/cart", catch_response=True) as r:
            self._check(r)

    @task(1)
    def change_quantity(self) -> None:
        if not self.in_cart:
            return self.view_cart()
        product_id = random.choice(self.in_cart)
        quantity = random.choice([0, 1, 2, 3])  # 0 = remove it
        with self.client.put(f"/api/cart/items/{product_id}", json={"quantity": quantity},
                             name="/api/cart/items/[id]", catch_response=True) as r:
            self._check(r, ok=(200, 404))  # 404 = it had already been removed
            if quantity == 0 and product_id in self.in_cart:
                self.in_cart.remove(product_id)

    @task(1)
    def checkout_or_give_up(self) -> None:
        """Step 5.2: some full carts get checked out (→ order → payment → notification events);
        a few shoppers give up and empty the cart instead."""
        if not self.in_cart or random.random() >= 0.3:
            return
        if random.random() < 0.2:                                   # gave up
            with self.client.delete("/api/cart", catch_response=True) as r:
                self._check(r, ok=(204,))
                if r.status_code == 204:
                    self.in_cart.clear()
            return
        key = uuid.uuid4().hex                                      # one key per checkout ATTEMPT
        with self.client.post("/api/checkout", headers={"Idempotency-Key": key}, catch_response=True) as r:
            self._check(r, ok=(201, 409))                           # 409: the cart expired meanwhile
            placed = r.status_code == 201
            if r.status_code in (201, 409):
                self.in_cart.clear()
        if placed and random.random() < 0.1:
            # The shopper's phone lost the answer and the app retries with the SAME key:
            # the shop must answer with the same order (200), not charge a second time.
            with self.client.post("/api/checkout", headers={"Idempotency-Key": key}, name="/api/checkout (retry)",
                                  catch_response=True) as r:
                self._check(r, ok=(200,))


# Hourly traffic level (0..1) for a typical online shop: night trough, lunch bump, evening peak.
DAY_CURVE = [0.08, 0.05, 0.04, 0.04, 0.05, 0.08, 0.15, 0.30, 0.45, 0.55, 0.60, 0.70,
             0.85, 0.80, 0.65, 0.60, 0.65, 0.75, 0.90, 1.00, 0.95, 0.75, 0.45, 0.20]


def simulated_hour(now: float, day_seconds: float) -> float:
    """The simulated hour follows the WALL CLOCK (step 6.1), like a real shop's day: simulated midnight is
    every multiple of DAY_SECONDS since the epoch (with 600 s: hh:00, hh:10, hh:20 ... UTC), whenever
    Locust started. A restart no longer shifts the day, so a detector's baseline stays aligned."""
    return (now % day_seconds) / day_seconds * 24


def level_at(hour: float) -> float:
    """Smoothly interpolate DAY_CURVE between whole hours."""
    h = int(hour) % 24
    frac = hour - int(hour)
    return DAY_CURVE[h] + (DAY_CURVE[(h + 1) % 24] - DAY_CURVE[h]) * frac


class TrafficShape(LoadTestShape):
    """Decides how many shoppers should be active right now (Locust calls tick() every second)."""

    mode = os.getenv("LOAD_SHAPE", "day")
    day_seconds = float(os.getenv("DAY_SECONDS", "600"))
    peak = int(os.getenv("PEAK_USERS", "40"))
    night = int(os.getenv("NIGHT_USERS", "4"))
    constant = int(os.getenv("USERS", "20"))
    spawn_rate = float(os.getenv("SPAWN_RATE", "10"))

    def tick(self):
        # Locust ignores --run-time when a shape class is in charge ("--run-time ... have no impact on
        # LoadShapes unless the shape class explicitly reads them"), so read it ourselves. None = stop.
        run_time = getattr(self.runner.environment.parsed_options, "run_time", None) if self.runner else None
        if run_time and self.get_run_time() > run_time:
            return None
        if self.mode == "constant":
            return self.constant, self.spawn_rate
        hour = simulated_hour(time.time(), self.day_seconds)
        users = round(self.night + (self.peak - self.night) * level_at(hour))
        return users, self.spawn_rate


@events.test_start.add_listener
def start_summary_logger(environment, **_kwargs) -> None:
    """One readable line every SUMMARY_EVERY seconds, so `kubectl logs` shows the traffic."""
    every = float(os.getenv("SUMMARY_EVERY", "30"))
    shape = environment.shape_class

    def loop() -> None:
        while True:
            gevent.sleep(every)
            runner, total = environment.runner, environment.runner.stats.total
            hour = simulated_hour(time.time(), TrafficShape.day_seconds) if shape else 0
            log.info(
                "summary sim_hour=%05.2f users=%d rps=%.1f fail_pct=%.2f p50_ms=%s p95_ms=%s total_requests=%d total_failures=%d",
                hour, runner.user_count, total.current_rps, total.fail_ratio * 100,
                total.get_current_response_time_percentile(0.50) or 0,
                total.get_current_response_time_percentile(0.95) or 0,
                total.num_requests, total.num_failures,
            )

    gevent.spawn(loop)
