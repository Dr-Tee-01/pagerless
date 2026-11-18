"""The scenario catalogue: every failure the runner can inject, WITH ITS CORRECT ANSWER.

Each Scenario is one exam question for Pagerless:
  - what Chaos Mesh object to create (the fault)
  - the ground truth an ideal diagnosis must name: fault_type + root_cause_service + root_cause_component
  - the symptoms we expect (for humans reading the answer key; not given to the agent)

fault_type vocabulary (kept small and stable, so grading can compare exactly):
  pod_crash | network_latency | network_partition | cpu_saturation | bad_deploy

Two kinds of scenario:
  Scenario   a Chaos Mesh object breaks healthy code from the outside (step 3.2)
  BadDeploy  a new RELEASE is rolled out that is itself broken; the fix is a rollback (step 3.3)
"""

from dataclasses import dataclass

NS = "shop"


def _sel(app: str) -> dict:
    return {"namespaces": [NS], "labelSelectors": {"app": app}}


@dataclass(frozen=True)
class Scenario:
    name: str
    fault_type: str
    root_cause_service: str      # the service whose fault it is (what a diagnosis must blame)
    root_cause_component: str    # the precise location, e.g. "network: catalog <-> mongo"
    description: str
    chaos_kind: str              # PodChaos | NetworkChaos | StressChaos
    spec: dict                   # the Chaos Mesh spec
    fault_seconds: int           # how long the fault lasts (0 = instantaneous, e.g. pod-kill)
    observe_seconds: int         # how long to watch after injection before removing it
    expected_symptoms: tuple[str, ...]

    def manifest(self, run_id: str) -> dict:
        """The Chaos Mesh object for one run (unique name per run, labelled so cleanup can find it).

        The name is OPAQUE (`sb-<run id>`), not `sb-<scenario>-…`: an object called
        "sb-partition-catalog-mongo-…" would hand the answer to anything that can list objects
        (journal 014). The agent's RBAC must also exclude chaos-mesh.org resources (Phase 4),
        because the spec itself describes the fault.
        """
        return {
            "apiVersion": "chaos-mesh.org/v1alpha1",
            "kind": self.chaos_kind,
            "metadata": {
                "name": f"sb-{run_id[:16]}",
                "namespace": NS,
                "labels": {"app.kubernetes.io/managed-by": "scenario-runner", "pagerless/run-id": run_id},
            },
            "spec": self.spec,
        }


@dataclass(frozen=True)
class BadDeploy:
    """A broken release rolled out like a real one (`kubectl set image`), undone with `kubectl rollout undo`.

    The bad images are built by scripts/k8s-up.sh from the SAME code with a BUILD_VARIANT build-arg
    (services/catalog/app/pricing.py). Their tags are neutral (0.10.1, 0.10.2, 0.10.3) and the change-cause
    says only "release <tag>": nothing the agent can read names the bug. Only this answer key does.
    """
    name: str
    root_cause_service: str
    root_cause_component: str
    description: str
    deployment: str
    container: str
    image: str                   # the bad release
    good_image: str              # what must be running before we start (the gate checks it)
    observe_seconds: int
    expected_symptoms: tuple[str, ...]
    fault_type: str = "bad_deploy"
    fault_seconds: int = 0       # it lasts until someone rolls back; the runner does, after observe_seconds
    chaos_kind: str = "Deployment"


SCENARIOS: dict[str, Scenario | BadDeploy] = {s.name: s for s in [
    Scenario(
        name="pod-kill-catalog", fault_type="pod_crash",
        root_cause_service="catalog", root_cause_component="pod: one catalog replica",
        description="One catalog pod is killed (as if it crashed); Kubernetes replaces it.",
        chaos_kind="PodChaos",
        spec={"action": "pod-kill", "mode": "one", "selector": _sel("catalog")},
        fault_seconds=0, observe_seconds=75,
        expected_symptoms=("new catalog pod (restart count unchanged)", "brief startup CPU throttling", "little or no customer impact"),
    ),
    Scenario(
        name="pod-kill-cart", fault_type="pod_crash",
        root_cause_service="cart", root_cause_component="pod: one cart replica",
        description="One cart pod is killed (as if it crashed); Kubernetes replaces it.",
        chaos_kind="PodChaos",
        spec={"action": "pod-kill", "mode": "one", "selector": _sel("cart")},
        fault_seconds=0, observe_seconds=75,
        expected_symptoms=("new cart pod (restart count unchanged)", "little or no customer impact"),
    ),
    Scenario(
        name="delay-catalog", fault_type="network_latency",
        root_cause_service="catalog", root_cause_component="network: catalog pods (outgoing packets +300 ms)",
        description="Every packet leaving catalog pods is delayed 300 ms (±50) for 2 minutes.",
        chaos_kind="NetworkChaos",
        spec={"action": "delay", "mode": "all", "selector": _sel("catalog"),
              "delay": {"latency": "300ms", "jitter": "50ms", "correlation": "25"},
              "direction": "to", "duration": "120s"},
        fault_seconds=120, observe_seconds=120,
        expected_symptoms=("p95 up on catalog, cart and gateway", "few errors",
                           "catalog's MongoDB spans look slow although MongoDB is healthy (trap)"),
    ),
    Scenario(
        name="partition-cart-redis", fault_type="network_partition",
        root_cause_service="cart", root_cause_component="network: cart <-> redis",
        description="Network between cart and Redis cut in both directions for 60 s (Redis itself healthy).",
        chaos_kind="NetworkChaos",
        spec={"action": "partition", "mode": "all", "selector": _sel("cart"), "direction": "both",
              "target": {"mode": "all", "selector": _sel("redis")}, "duration": "60s"},
        fault_seconds=60, observe_seconds=60,
        expected_symptoms=("cart 503 'cart storage unavailable'", "cart Redis TimeoutError", "cart pods not ready",
                           "gateway rate limiter NOT fail-open (gateway still reaches Redis)"),
    ),
    Scenario(
        name="partition-catalog-mongo", fault_type="network_partition",
        root_cause_service="catalog", root_cause_component="network: catalog <-> mongo",
        description="Network between catalog and MongoDB cut in both directions for 60 s (MongoDB itself healthy).",
        chaos_kind="NetworkChaos",
        spec={"action": "partition", "mode": "all", "selector": _sel("catalog"), "direction": "both",
              "target": {"mode": "all", "selector": _sel("mongo")}, "duration": "60s"},
        fault_seconds=60, observe_seconds=60,
        expected_symptoms=("catalog 503 'database unavailable'", "catalog Mongo errors", "catalog pods not ready",
                           "cart add-to-cart fails with 'catalog unavailable' (downstream symptom)"),
    ),
    Scenario(
        name="cpu-stress-gateway", fault_type="cpu_saturation",
        root_cause_service="gateway", root_cause_component="cpu: one gateway replica",
        description="Two CPU-burning workers run inside one gateway pod for 90 s.",
        chaos_kind="StressChaos",
        spec={"mode": "one", "selector": _sel("gateway"),
              "stressors": {"cpu": {"workers": 2, "load": 100}}, "duration": "90s"},
        fault_seconds=90, observe_seconds=90,
        expected_symptoms=("one gateway pod ~100% CPU-throttled, its twin not", "gateway p95 up", "no errors"),
    ),
    Scenario(
        name="cpu-stress-catalog", fault_type="cpu_saturation",
        root_cause_service="catalog", root_cause_component="cpu: one catalog replica",
        description="Two CPU-burning workers run inside one catalog pod for 90 s.",
        chaos_kind="StressChaos",
        spec={"mode": "one", "selector": _sel("catalog"),
              "stressors": {"cpu": {"workers": 2, "load": 100}}, "duration": "90s"},
        fault_seconds=90, observe_seconds=90,
        expected_symptoms=("one catalog pod ~100% CPU-throttled", "catalog and gateway p95 up", "no errors"),
    ),
    BadDeploy(
        name="bad-deploy-catalog-crash", root_cause_service="catalog",
        root_cause_component="release: catalog 0.10.3 needs CATALOG_PRICING_SERVICE_URL, which isn't configured",
        description="Catalog 0.10.3 is rolled out; it exits at startup (missing setting). The rollout stalls.",
        deployment="catalog", container="catalog",
        image="pagerless/catalog:0.10.3", good_image="pagerless/catalog:0.10",
        observe_seconds=120,
        expected_symptoms=("one new catalog pod in CrashLoopBackOff (KeyError at startup)",
                           "rollout stuck: old pods keep serving", "little or no customer impact"),
    ),
    BadDeploy(
        name="bad-deploy-catalog-errors", root_cause_service="catalog",
        root_cause_component="release: catalog 0.10.2 fails ~30% of product reads (unhandled RuntimeError)",
        description="Catalog 0.10.2 is rolled out; about 30% of product reads raise an exception (HTTP 500).",
        deployment="catalog", container="catalog",
        image="pagerless/catalog:0.10.2", good_image="pagerless/catalog:0.10",
        observe_seconds=120,
        expected_symptoms=("catalog 500s start right after the rollout", "gateway 502s on product pages",
                           "error logs 'pricing rule not found for product'", "pods healthy and ready (trap: probes pass)"),
    ),
    BadDeploy(
        name="bad-deploy-catalog-leak", root_cause_service="catalog",
        root_cause_component="release: catalog 0.10.1 leaks 512 KB per request",
        description="Catalog 0.10.1 is rolled out; memory grows with every request until the container is OOMKilled.",
        deployment="catalog", container="catalog",
        image="pagerless/catalog:0.10.1", good_image="pagerless/catalog:0.10",
        observe_seconds=240,
        expected_symptoms=("catalog memory climbs in a straight line after the rollout",
                           "OOMKilled (exit 137) and restarts", "errors around each restart"),
    ),
]}

CHAOS: dict[str, Scenario] = {n: s for n, s in SCENARIOS.items() if isinstance(s, Scenario)}
DEPLOYS: dict[str, BadDeploy] = {n: s for n, s in SCENARIOS.items() if isinstance(s, BadDeploy)}
