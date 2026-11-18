"""Log-pattern detector (step 6.3): "a NEW kind of log line, or a known one SUDDENLY much more frequent".

Logs say things metrics can't ("Connection refused", "pricing rule not found"), but there are thousands
of lines a minute, each with different ids. So we group lines into PATTERNS and watch pattern counts.

  structured lines (our services, MongoDB): the pattern is  app · level · msg
      Our log messages are constant text with variables in fields (CLAUDE.md), so they already ARE
      templates: Loki counts them per minute server-side (cheap).
  the variable parts: WARNING/ERROR lines' `error` field, and unstructured lines (Redis)
      → Drain (drain3): a log parser that learns templates by replacing the tokens that vary with <*>
        ("Error 111 connecting to redis:6379." and "...redis:6380." → "...connecting to <*>").
        Numbers, hex ids and IPs are masked first.

Rules, per 1-minute window, against the training window (the hour before):
  NEW    a pattern never seen in training, at least NEW_MIN times in a minute
  SPIKE  a known pattern at least SPIKE_FACTOR × its training rate per minute, and at least SPIKE_MIN
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from drain3 import TemplateMiner
from drain3.masking import MaskingInstruction
from drain3.template_miner_config import TemplateMinerConfig

from pagerless.detectors.loki import count_series, lines

NEW_MIN = 3
SPIKE_FACTOR = 10.0
SPIKE_MIN = 10

# Ids inside messages are masked BEFORE grouping (Loki allows 500 series per query, journal 018): before the
# 2026-11-18 logging fix, access messages held real product / cart ids ("GET /products/6a1f… -> 200").
_MASK = ('label_format msg=`{{ regexReplaceAll "/carts/[^/ ]+" (regexReplaceAll "[0-9a-f]{24,32}" .msg "<id>") "/carts/<id>" }}`')
STRUCTURED = 'sum by (app, level, msg) (count_over_time({namespace="shop"} | json | __error__="" | msg != "" | ' + _MASK + ' [1m]))'
# `level` is a Loki LABEL (Alloy sets it): selecting on it uses the index instead of parsing every line.
# ...and Loki returns only msg + error per line (line_format; keep drops the extracted labels): full lines
# with tracebacks exceeded Loki's internal message size ("grpc: received message larger than max").
DETAILS = ('{namespace="shop", level=~"WARNING|ERROR"} | json msg, error | __error__="" | error != "" '
           '| line_format "{{.msg}}\\t{{.error}}" | keep app, level')
UNSTRUCTURED = '{namespace="shop", app="redis"}'


def miner() -> TemplateMiner:
    cfg = TemplateMinerConfig()
    cfg.profiling_enabled = False
    cfg.drain_sim_th = 0.5
    cfg.masking_instructions = [
        MaskingInstruction(r"\b[0-9a-f]{24,32}\b", "ID"),
        MaskingInstruction(r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b", "IP"),
        MaskingInstruction(r"\b\d+(\.\d+)?\b", "NUM"),
    ]
    return TemplateMiner(config=cfg)


@dataclass
class PatternCounts:
    """counts[pattern][minute] = lines; minutes are unix seconds at the start of each minute."""
    counts: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))

    def add(self, pattern: str, t: float, n: float = 1) -> None:
        self.counts[pattern][int(t // 60) * 60] += n


def collect(start: float, end: float, drain: TemplateMiner) -> PatternCounts:
    pc = PatternCounts()
    for labels, values in count_series(STRUCTURED, start, end):
        key = f"{labels.get('app', '?')} · {labels.get('level', '-')} · {labels.get('msg', '')}"
        for t, v in values:
            if v > 0:
                pc.add(key, t - 60, v)                    # count_over_time at t covers (t-60, t]
    for t, labels, line in lines(DETAILS, start, end):
        msg, _, error = line.partition("\t")
        if error:
            tpl = drain.add_log_message(error)["template_mined"]
            pc.add(f"{labels.get('app', '?')} · {labels.get('level', '-')} · {msg} | {tpl}", t)
    for t, labels, line in lines(UNSTRUCTURED, start, end):
        pc.add(f"{labels.get('app', '?')} · {drain.add_log_message(line.strip())['template_mined']}", t)
    return pc


@dataclass
class Finding:
    minute: float
    kind: str            # "new" | "spike"
    pattern: str
    count: float
    usual_per_min: float


def detect(train: PatternCounts, test: PatternCounts, train_minutes: float) -> list[Finding]:
    rate = {p: sum(c.values()) / train_minutes for p, c in train.counts.items()}
    out = []
    for p, per_min in test.counts.items():
        for m, n in sorted(per_min.items()):
            if p not in rate:
                if n >= NEW_MIN:
                    out.append(Finding(m, "new", p, n, 0.0))
            elif n >= max(SPIKE_MIN, SPIKE_FACTOR * rate[p]):
                out.append(Finding(m, "spike", p, n, rate[p]))
    return sorted(out, key=lambda f: (f.minute, -f.count))


def windows(findings: list[Finding], gap_s: float = 120.0) -> list[tuple[float, float]]:
    out: list[list[float]] = []
    for m in sorted({f.minute for f in findings}):
        if out and m - out[-1][1] <= gap_s:
            out[-1][1] = m + 60
        else:
            out.append([m, m + 60])
    return [tuple(w) for w in out]
