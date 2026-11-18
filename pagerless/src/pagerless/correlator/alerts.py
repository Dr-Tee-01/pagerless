"""One alert shape for every detector, and the converters (step 6.4).

  Alert(t, source, service, what, mentions)
    source    baseline | iforest | logs
    service   where it was seen (gateway, cart, catalog, orders, payment, notifier, redis, mongo, kafka)
    what      a short, human description (signal name, top features, or the log pattern)
    mentions  components named in the evidence ("…connecting to redis…" → {"redis"})
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from pagerless.correlator.topology import COMPONENTS, DEPENDS_ON

SERVICES = set(DEPENDS_ON) | COMPONENTS


@dataclass
class Alert:
    t: float
    source: str
    service: str
    what: str
    mentions: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def mentioned(text: str) -> list[str]:
    low = text.lower()
    return sorted(c for c in COMPONENTS if c in low)


def service_of(name: str) -> str | None:
    """"catalog_p95" → catalog; "gateway_5xx_ratio" → gateway; "upstream_failures" → gateway (it counts them)."""
    head = name.split("_")[0]
    if head in SERVICES:
        return head
    return "gateway" if name.startswith("upstream") else None


def from_baseline(signal: str, scores) -> list[Alert]:
    svc = service_of(signal)
    return [Alert(s.t, "baseline", svc, f"{signal} {s.value:.3g} (normal {s.centre:.3g}, z {s.z:.0f})")
            for s in scores if s.alert and svc]


def from_iforest(times, flags, rows, det, names) -> list[Alert]:
    out = []
    for t, f, x in zip(times, flags, rows):
        if not f:
            continue
        top = det.explain(x, names, top=2)
        svc = next((service_of(n) for n, _ in top if service_of(n)), "gateway")
        out.append(Alert(float(t), "iforest", svc, "unusual: " + ", ".join(f"{n} {z:+.0f}" for n, z in top)))
    return out


def from_logs(findings) -> list[Alert]:
    out = []
    for f in findings:
        app = f.pattern.split(" · ")[0]
        out.append(Alert(f.minute + 30, "logs", app if app in SERVICES else "gateway",
                         f"{f.kind} ×{f.count:.0f}: {f.pattern[:140]}", mentioned(f.pattern)))
    return out
