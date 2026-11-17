# 11 — Load testing: fake users, throughput, latency percentiles, saturation

## In one sentence
**Load testing** means sending realistic, controlled traffic at a system to see how it behaves: how many requests per second it handles (**throughput**), how long they take (**latency**, measured as **percentiles**), how many fail (**errors**), and where it runs out of capacity (**saturation**).

## Analogy: a flight simulator for the shop
Fake passengers (Locust users) behave like real shoppers: browse, search, open products, fill carts, change their minds, pausing between clicks. We control **how many** at any moment, with few at 4 AM and many at 8 PM, and can **fast-forward a whole day into 10 minutes**. We can also run a **stress test**: passengers who never pause, to find the breaking point.

## How it works

### Locust in one minute
```python
class Shopper(HttpUser):
    wait_time = between(1, 3)            # think time between actions
    def on_start(self): ...              # each user: own X-User-Id
    @task(4)                             # weight: chosen 4x as often as a weight-1 task
    def view_product(self):
        with self.client.get("/api/products/<id>", name="/api/products/[id]", catch_response=True) as r:
            ...                          # decide success/failure yourself (409 = fine, 429 = failure)
```
- **Weights** make a realistic mix: looking ≫ changing the cart.
- **`name=`** groups URLs with different IDs into one row, so the stats table doesn't have thousands of lines.
- **`catch_response`** encodes business rules: "409 out of stock" is a normal answer, not an error.
- **`LoadTestShape`**: decides the user count every second. Ours follows a 24-hour curve, fast-forwarded (`DAY_SECONDS`). **Note:** with a shape class, Locust ignores `--run-time` unless the shape reads it, which ours now does.

### The numbers
| Metric | Meaning | Why it matters |
|---|---|---|
| **RPS** (requests per second) | Throughput | Capacity |
| **p50** (median) | Half of requests were faster than this | "Typical" experience |
| **p95 / p99** | 95% / 99% were faster than this | **The unlucky users.** One page load = many requests, so most users hit the slow tail eventually |
| **max** | The single worst | Often noise; don't optimise for it |
| **fail %** | Share of requests that failed | Errors |
**Averages hide pain.** A p50 of 12 ms with a p99 of 2 s means 1 in 100 requests is terrible, invisible in an average.

### Little's law: users, throughput and latency are linked
`concurrent users ≈ throughput × time per request` (with no think time). At 40 no-pause users and ~1,000 rps, each request must take ~40 ms, and we measured **p50 = 40 ms**. Once throughput can't grow, **adding users only adds waiting**.

### The saturation curve we measured (rate limit lifted)
| no-pause users | rps | p50 | p95 | |
|---|---|---|---|---|
| 2 | 675 | 3 ms | 4 ms | spare capacity |
| 5 | 965 | 4 ms | 17 ms | |
| **10** | **1,159** | 6 ms | 32 ms | **peak throughput** |
| 20 | 1,097 | 11 ms | 50 ms | saturated |
| 40 | 998 | 40 ms | 71 ms | throughput drops, latency climbs |
**0 failures throughout:** the system got *slower*, not *broken*. That kind of degradation is hard to notice without percentiles.

### Finding the bottleneck: CPU throttling
A container over its CPU **limit** isn't killed; it's **throttled** (paused for the rest of each 100 ms period). The kernel counts it in `/sys/fs/cgroup/cpu.stat` (`nr_throttled`). During the stress test: **gateway ≈ 10 → 746 / 1,019** throttled periods; **cart and catalog unchanged**. So the gateway (limit 500m) is the bottleneck. Fixes: more gateway replicas, or a higher CPU limit.

### Two traps we hit
- **Stress-testing through a rate limiter measures the rate limiter.** No-pause users got 82–98% `429`s at ~2,800 rps. (The upside: the backend was perfectly protected; catalog wasn't throttled at all.)
- **`kubectl logs -l <label>` shows only the last 10 lines per pod** unless you add `--tail=-1`. We saw "6 requests" instead of hundreds.

### Realistic vs stress
| | Realistic (default) | Stress |
|---|---|---|
| Think time | 1–3 s (`WAIT_MIN/MAX`) | 0 |
| Per user | ~0.5 rps | as fast as possible |
| Purpose | Steady, believable background traffic with a daily rhythm | Find capacity and the bottleneck |
At ~0.5 rps per shopper and ~1,100 rps capacity, the shop could serve roughly **2,000 realistic shoppers**; our in-cluster generator peaks at 40.

## How Pagerless uses it
- **A heartbeat to watch:** with constant traffic, failures become visible as errors and latency (SLIs) instead of silence.
- **The daily curve teaches "normal":** the ML detectors (Phase 6) must not alert on the evening peak, only on real anomalies.
- **Measured damage for SRE-Bench:** failed requests and latency during each injected fault = user impact.
- **Saturation scenarios:** CPU throttling and growing latency, "slow, not broken".

## Common mistakes
- **Reporting averages** instead of percentiles.
- **No think time** in a "realistic" test (it becomes a stress test).
- **Load-testing through the rate limiter**, or from a load generator that is itself the bottleneck (Locust warns when its CPU is above 90%).
- **Testing too briefly:** warm-up effects and slow leaks hide.
- **Not checking the load generator's own errors** (connection errors are failures too).
- **Too many unique URL names** in stats (use `name=`).

## Interview questions
1. Why use p95/p99 instead of the average?
2. Throughput stopped growing at 10 users, but latency kept rising. What's happening?
3. How do you find which component is the bottleneck?
4. Your stress test shows 98% failures at very high rps. What might be wrong with the test?
5. What's the difference between CPU throttling and OOMKilled?

<details><summary>Answers</summary>

1. Averages hide the slow tail. A page makes many requests, so most users eventually hit the p99. Percentiles show what the unlucky users actually experience.
2. **Saturation:** a resource is at its limit (here, gateway CPU), so extra concurrent requests queue up. By Little's law, constant throughput with more users means more time per request.
3. Compare **resource saturation** per component under load: CPU throttling (`nr_throttled`), CPU and memory usage, connection pools, queue depths, and per-hop latency (traces, Phase 2). The one at its limit while others idle is the bottleneck.
4. It's probably hitting a **rate limiter** (fast 429s inflate rps), or the generator is overloaded or misconfigured. Check the failure types. Ours were all `429 rate limited`.
5. CPU over limit → the process is **slowed** (throttled) but keeps running. Memory over limit → the process is **killed** (OOMKilled, exit 137) and restarted.
</details>
