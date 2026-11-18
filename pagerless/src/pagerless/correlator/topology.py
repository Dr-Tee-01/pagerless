"""ShopVerse's dependency graph (who calls / needs whom). Problems flow UP this graph: if Redis is down,
cart fails, so gateway fails. When a service AND something it depends on both look broken, the
dependency is the more likely cause and the service a victim."""

DEPENDS_ON: dict[str, list[str]] = {
    "gateway": ["catalog", "cart", "orders"],
    "cart": ["catalog", "redis"],
    "catalog": ["mongo"],
    "orders": ["cart", "mongo", "kafka"],
    "payment": ["kafka", "mongo"],
    "notifier": ["kafka", "mongo"],
}
COMPONENTS = {"redis", "mongo", "kafka"}                 # infrastructure, not our code
# The answer key names services (gateway/cart/catalog); a component's problem belongs to its main user.
OWNER = {"redis": "cart", "mongo": "catalog", "kafka": "orders"}


def dependencies(service: str) -> set[str]:
    """Everything `service` depends on, directly or not."""
    out, todo = set(), list(DEPENDS_ON.get(service, []))
    while todo:
        d = todo.pop()
        if d not in out:
            out.add(d)
            todo += DEPENDS_ON.get(d, [])
    return out


def depth(service: str) -> int:
    """0 = the front door (gateway); larger = further down the call chain."""
    callers = [s for s, deps in DEPENDS_ON.items() if service in deps]
    return 0 if not callers else 1 + min(depth(c) for c in callers)
