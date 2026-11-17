# 07 — Redis: in-memory data, TTLs, atomic operations, persistence

## In one sentence
**Redis** is an in-memory data store: blazing fast because everything lives in RAM, with built-in data structures (strings, hashes, lists, sets, sorted sets), automatic expiry (**TTL**), and single-threaded command execution that makes each command **atomic**.

## Analogy: a whiteboard next to the till
| Redis | Whiteboard |
|---|---|
| Key (`cart:tirth:qty`) | A labelled box drawn on the board |
| Value / data structure | What's written in the box: a number, a list, a small table (hash) |
| **TTL** | "Wipe this box in 24 h", written next to it; it wipes itself |
| **Atomic command** (`HINCRBY`) | One person writes at a time; two people can't scribble over each other mid-number |
| **Lua script** | A short checklist one person completes start to finish before anyone else may touch the board |
| **Persistence (AOF)** | Someone photographs every change, so a wiped board can be redrawn |
| **maxmemory + eviction** | The board is full, so rub out the boxes nobody's looked at for longest |

## How it works

### Data structures (what we used)
| Type | Example | Use |
|---|---|---|
| String | `SET greeting hello EX 30` / `GET greeting` | Simple values, cache entries |
| Counter | `INCR visits` | Atomic counting (rate limits in step 1.3) |
| **Hash** | `HSET cart:tirth:qty <product> 2` / `HGETALL` | A small field → value table under one key: **one cart** |
| (Later) Sorted set | `ZADD` / `ZRANGE` | Leaderboards, time windows (Phase 6 correlator) |
| (Later) Pub/Sub | `PUBLISH` / `SUBSCRIBE` | Live updates (Phase 7 dashboard) |

**Key naming:** `object:id:field` (`cart:tirth:qty`). Colons are only a convention, but they make keys easy to scan: `--scan --pattern 'cart:*'`.

### TTL (time to live)
- `EXPIRE key 86400` → the key deletes itself after a day. `TTL key` → seconds left (`-1` = no TTL, `-2` = doesn't exist).
- **Sliding expiry:** reset the TTL on every write, so active carts live on and abandoned ones vanish. We saw this: with a 6 s TTL, the cart survived at t=8 s (last change at t=4 s) and was gone by t=11 s.
- When a hash loses its last field, Redis deletes the key automatically.

### Atomicity, and the race we found
Redis runs commands **one at a time**, so each single command is atomic: `HINCRBY` never loses an increment (50 simultaneous adds → exactly 50).

But **a sequence of commands from your app is NOT atomic**:
```
request A: read qty = 4 ── check 4+1 ≤ 5 ✓ ─────────────── HINCRBY → 5
request B:        read qty = 4 ── check 4+1 ≤ 5 ✓ ──────────────── HINCRBY → 6 ❌ (stock is 5)
```
This is a **check-then-act race**. We reproduced it: 20 simultaneous adds with stock 5 → **6** in the cart.

Ways to make several steps atomic:
| Tool | How | Our use |
|---|---|---|
| **Pipeline, transaction=True** (MULTI/EXEC) | Queue commands; Redis runs them back to back with nothing in between | Updating both hashes + TTLs together. Can't *decide* based on a value read mid-transaction |
| **WATCH + MULTI** | Optimistic: abort and retry if the key changed | Alternative fix (more round trips) |
| **Lua script** (`EVAL`) | Redis runs the whole script atomically; it can read, decide and write | ✅ `ADD_IF_IN_STOCK`: check + increment in one step → always exactly 5 |
| Pipeline, transaction=False | Just batches commands into one network round trip (no atomicity) | Reading a cart (`HGETALL` ×2 + `TTL`) |

### Persistence
| Mode | What it does | We saw |
|---|---|---|
| **None** (`--save "" --appendonly no`) | Pure memory: restart = empty | Value gone after restart |
| RDB snapshots (`save …`) | Periodic full snapshot to `dump.rdb` | Can lose changes since the last snapshot |
| **AOF** (`--appendonly yes`) | Appends every write to a log; replays it on startup | Cart survived restart; log: `DB loaded from append only file: 0.002 seconds`; files in `/data/appendonlydir` |

Persistence needs a **volume** (`shop-redis-data:/data`), the same lesson as MongoDB.

### Memory limit and eviction
`--maxmemory 64mb --maxmemory-policy volatile-lru`: when full, evict the **least recently used keys that have a TTL**. Other policies: `noeviction` (reject writes, the default), `allkeys-lru` (any key: pure cache), `volatile-ttl` (soonest to expire first).

### Connection pools, and surviving a restart
Clients keep a **pool** of open connections for speed. Restarting Redis kills them; the client only notices when it next uses one. We saw **one 503 after every Redis restart** (`Connection closed by server`). Fix: client-side **retry with exponential backoff** on `ConnectionError`/`TimeoutError`, plus `health_check_interval`. Result: 3 restarts, 0 errors; a real outage still fails fast (503 in 0.7 s).

## How Pagerless uses it
- **ShopVerse:** carts (this step), rate limiting in the gateway (step 1.3).
- **Pagerless itself:** alert dedup keys with TTL (`SET NX EX`), incident state, distributed **locks** so two agents don't fix the same thing (Phase 8), sliding windows for the correlator (sorted sets, Phase 6), live dashboard updates (pub/sub, Phase 7).
- **Failure scenarios** the agent must recognise: Redis down (503 "cart storage unavailable"), **Redis out of memory** (Phase 3 scenario 6), stale connections after a restart (the bug we just fixed).

## Common mistakes
- **Treating Redis as a database without persistence.** Restart = data loss.
- **Read-modify-write in the app.** Race conditions under load. Use atomic commands, Lua or WATCH.
- **No TTLs on temporary data.** Memory fills up forever.
- **No `maxmemory`.** Redis grows until the container or host kills it.
- **`KEYS *` in production.** It blocks Redis while scanning everything. Use `SCAN` (`redis-cli --scan`).
- **No retries / no timeouts.** Requests either hang or fail after every restart.

## Interview questions
1. Why is Redis fast, and what's the trade-off?
2. Is a single Redis command atomic? Is a sequence of commands?
3. You check stock, then increment a cart. What can go wrong under load, and how do you fix it in Redis?
4. RDB vs AOF?
5. What happens when Redis hits `maxmemory`?
6. Why did our cart fail once after every Redis restart, and how did we fix it?

<details><summary>Answers</summary>

1. Data lives in RAM, and commands run on a single thread with no locking overhead. Trade-off: memory is limited and expensive, and data is lost on restart unless persistence is enabled.
2. Each command is atomic (single-threaded execution). A **sequence** isn't, because other clients' commands can run in between. Use MULTI/EXEC, WATCH, or Lua for multi-step atomicity.
3. A **check-then-act race**: two requests read the same quantity and both pass the check. Fix: do the check and the increment atomically inside Redis with a **Lua script** (or WATCH/MULTI with retry).
4. **RDB** = periodic point-in-time snapshots: compact and fast to load, but loses changes since the last snapshot. **AOF** = logs every write: more durable (fsync every second by default) but bigger files. Redis can combine them (an RDB base + AOF increments, as in our `appendonlydir`).
5. It applies the **eviction policy**: `noeviction` rejects writes with an OOM error; `*-lru`/`*-lfu`/`volatile-ttl` evict keys to make room.
6. The client's pooled connections were killed by the restart, and the next request used a dead one (`Connection closed by server`). Fix: retry with exponential backoff on connection errors, plus health checks on idle connections.
</details>
