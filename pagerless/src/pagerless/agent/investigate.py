"""The investigation loop (step 4.3): alert in -> tool calls -> structured root-cause report out.

    ALERT ─► model ─► tool calls? ──yes──► run them (read-only) ─► results appended ─► model ─► …
                          │no (or step cap / token budget reached)
                          ▼
                   FINAL call: tool_choice="none" + REPORT_SCHEMA  ─►  report (fault_type, service, evidence…)

Hard limits, because every step re-sends the whole conversation (journal 016):
  max_steps          how many model turns may request tools
  max_input_tokens   total input tokens across all calls; stop gathering when exceeded
The final report call always happens (unless the model is unreachable), so a stopped investigation
still produces an answer, typically with lower confidence.
"""

import json
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from pagerless.agent.prompts import FAULT_TYPES, FINAL, REPORT_SCHEMA, SERVICES, SYSTEM
from pagerless.llm import LLMClient, LLMError, Message, Usage


@dataclass
class Step:
    step: int
    tool: str
    arguments: dict[str, Any]
    result_chars: int
    error: str | None = None


@dataclass
class Investigation:
    alert: str
    started_at: str
    report: dict[str, Any] | None = None
    stop_reason: str = ""
    steps: list[Step] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)      # any text the model wrote between tool calls
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    thinking_tokens: int = 0
    duration_s: float = 0.0
    models: list[str] = field(default_factory=list)
    error: str | None = None

    def add_usage(self, u: Usage, model: str) -> None:
        self.model_calls += 1
        self.input_tokens += u.input_tokens
        self.output_tokens += u.output_tokens
        self.thinking_tokens += u.thinking_tokens
        if model not in self.models:
            self.models.append(model)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _valid(report: Any) -> dict[str, Any]:
    """Never trust the model's JSON blindly: check the fields graders depend on."""
    if not isinstance(report, dict):
        raise ValueError("report is not an object")
    if report.get("fault_type") not in FAULT_TYPES:
        raise ValueError(f"fault_type {report.get('fault_type')!r} not in vocabulary")
    if report.get("root_cause_service") not in SERVICES:
        raise ValueError(f"root_cause_service {report.get('root_cause_service')!r} not in vocabulary")
    c = report.get("confidence")
    report["confidence"] = min(max(float(c), 0.0), 1.0) if isinstance(c, (int, float)) else 0.0
    return report


def investigate(llm: LLMClient, toolbox, alert: str, *, max_steps: int = 10, max_input_tokens: int = 200_000,
                log: Callable[[str], None] = print,
                events: Callable[[dict], None] | None = None) -> Investigation:
    """events (step 7.3): called with one dict per moment of the investigation (started, thought, tool_call,
    tool_result, report, finished), e.g. to publish them live. Never required; failures in it are ignored."""
    def emit(kind: str, **data) -> None:
        if events:
            try:
                events({"kind": kind, "t": time.time(), **data})
            except Exception:  # noqa: BLE001 - a broken live view must never break the investigation
                pass

    inv = Investigation(alert=alert, started_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    emit("started", alert=alert, started_at=inv.started_at, max_steps=max_steps)
    t0 = time.monotonic()
    history: list[Message] = [Message.user(
        f"ALERT at {inv.started_at}: {alert}\nInvestigate with the tools and find the root cause.")]

    try:
        for step in range(1, max_steps + 1):
            r = llm.complete(history, system=SYSTEM, tools=toolbox.specs, max_output_tokens=2048)
            inv.add_usage(r.usage, r.model)
            history.append(r.message)
            if r.text.strip():
                inv.notes.append(r.text.strip())
                log(f"   💭 {r.text.strip()[:300]}")
                emit("thought", step=step, text=r.text.strip()[:2000])
            if not r.tool_calls:
                inv.stop_reason = "model finished"
                break
            for call in r.tool_calls:
                emit("tool_call", step=step, tool=call.name, arguments=dict(call.arguments))
                result = toolbox.run(call)
                text = json.dumps(result, default=str)
                err = result.get("error") if isinstance(result, dict) else None
                inv.steps.append(Step(step, call.name, dict(call.arguments), len(text), err))
                log(f"   step {step}: {call.name}({json.dumps(call.arguments)[:160]}) -> {len(text)} chars"
                    + (f"  ⚠️ {err[:120]}" if err else ""))
                emit("tool_result", step=step, tool=call.name, chars=len(text), error=err,
                     preview=json.dumps(result, default=str, ensure_ascii=False)[:600])  # readable "→", not "→"
                history.append(Message.tool_result(call, text))
            if inv.input_tokens > max_input_tokens:
                inv.stop_reason = f"token budget ({inv.input_tokens} > {max_input_tokens} input tokens)"
                break
        else:
            inv.stop_reason = f"step limit ({max_steps})"

        history.append(Message.user(FINAL))
        r = llm.complete(history, system=SYSTEM, tools=toolbox.specs, tool_choice="none",
                         response_schema=REPORT_SCHEMA, max_output_tokens=2048)
        inv.add_usage(r.usage, r.model)
        inv.report = _valid(r.json())
        emit("report", report=inv.report)
    except (LLMError, ValueError) as exc:
        inv.error = f"{type(exc).__name__}: {exc}"
        log(f"   ❌ {inv.error[:300]}")
    inv.duration_s = round(time.monotonic() - t0, 1)
    emit("finished", stop_reason=inv.stop_reason, error=inv.error, duration_s=inv.duration_s,
         input_tokens=inv.input_tokens, output_tokens=inv.output_tokens, model_calls=inv.model_calls, models=inv.models)
    return inv
