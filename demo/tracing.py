"""Run history and tracing. Every step is stored once and is both the audit record and an OTel span."""

import contextvars
import secrets
import time
from contextlib import contextmanager

import httpx

from . import endpoints
from .models import Run, Step

_current = contextvars.ContextVar("current_span", default=None)


def new_trace_id() -> str:
    return secrets.token_hex(16)


class Span:
    def __init__(self, run, name, kind, parent_span_id, **fields):
        self.run = run
        self.span_id = secrets.token_hex(8)
        self.parent_span_id = parent_span_id
        self.name = name
        self.kind = kind
        self.status = "ok"
        self.actor = fields.pop("actor", "")
        self.consequential = fields.pop("consequential", False)
        self.work_item = fields.pop("work_item", None)
        self.worker = fields.pop("worker", "")
        self.third_party_ms = 0.0
        self.detail = dict(fields)
        self.step = None

    @property
    def traceparent(self) -> str:
        """W3C trace context to send to tools, agents and model gateways."""
        return f"00-{self.run.trace_id}-{self.span_id}-01"


@contextmanager
def span(run: Run, name: str, kind: str, **fields):
    parent = _current.get()
    parent_id = fields.pop("parent_span_id", None) or (parent.span_id if parent and parent.run.pk == run.pk else "")
    if parent is not None and parent.run.pk == run.pk:
        fields.setdefault("work_item", parent.work_item)
        fields.setdefault("worker", parent.worker)
    s = Span(run, name, kind, parent_id, **fields)
    token = _current.set(s)
    start_ns = time.time_ns()
    started = time.perf_counter()
    try:
        yield s
    except Exception as exc:
        if s.status == "ok":
            s.status = "refused" if exc.__class__.__name__ == "Refused" else "error"
        s.detail.setdefault("error", str(exc))
        raise
    finally:
        _current.reset(token)
        s.step = Step.objects.create(
            run=run,
            span_id=s.span_id,
            parent_span_id=s.parent_span_id,
            name=s.name,
            kind=s.kind,
            status=s.status,
            actor=s.actor,
            start_ns=start_ns,
            duration_ms=(time.perf_counter() - started) * 1000,
            third_party_ms=s.third_party_ms,
            consequential=s.consequential,
            work_item=s.work_item,
            worker=s.worker,
            detail=s.detail,
        )


def event(run: Run, name: str, kind: str = "orchestration", **fields) -> Step:
    """A zero-duration step (decision, alert, operator action)."""
    with span(run, name, kind, **fields) as s:
        pass
    return s.step


# --- OpenTelemetry export (OTLP/JSON) ---------------------------------------------
def _attr(key, value):
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    return {"key": key, "value": {"stringValue": value if isinstance(value, str) else str(value)}}


def otlp_payload(runs) -> dict:
    """OTLP/JSON ExportTraceServiceRequest for the given runs (what a collector's /v1/traces accepts)."""
    spans = []
    for run in runs:
        for step in run.steps.all():
            attrs = [
                _attr("pennmed.run.id", str(run.id)),
                _attr("pennmed.workflow", run.workflow),
                _attr("pennmed.principal", run.principal),
                _attr("pennmed.step.kind", step.kind),
                _attr("pennmed.step.status", step.status),
                _attr("pennmed.actor", step.actor),
                _attr("pennmed.third_party_ms", step.third_party_ms),
                _attr("pennmed.consequential", step.consequential),
            ]
            if step.worker:
                attrs.append(_attr("pennmed.worker", step.worker))
            for key, value in step.detail.items():
                if isinstance(value, str | int | float | bool):
                    attrs.append(_attr(f"pennmed.{key}", value))
            end_ns = step.start_ns + int(step.duration_ms * 1_000_000)
            spans.append(
                {
                    "traceId": run.trace_id,
                    "spanId": step.span_id,
                    "parentSpanId": step.parent_span_id,
                    "name": step.name,
                    "kind": 3 if step.kind in ("model", "tool", "agent") else 1,  # CLIENT / INTERNAL
                    "startTimeUnixNano": str(step.start_ns),
                    "endTimeUnixNano": str(end_ns),
                    "attributes": attrs,
                    "status": {"code": 1 if step.status in ("ok", "held") else 2, "message": step.status},
                }
            )
    return {
        "resourceSpans": [
            {
                "resource": {"attributes": [_attr("service.name", "pennmed-orchestration-demo")]},
                "scopeSpans": [{"scope": {"name": "demo.tracing", "version": "1"}, "spans": spans}],
            }
        ]
    }


def ship(run: Run) -> str:
    """Send a finished run's spans to the configured collector. Returns a status string, never raises."""
    telemetry = endpoints.load().get("telemetry", {})
    url = (telemetry.get("otlp_endpoint") or "").rstrip("/")
    if not url:
        return "not-configured"
    headers = {"Content-Type": "application/json"}
    for pair in (telemetry.get("otlp_headers") or "").split(","):
        if "=" in pair:
            key, value = pair.split("=", 1)
            headers[key.strip()] = value.strip()
    try:
        response = httpx.post(f"{url}/v1/traces", json=otlp_payload([run]), headers=headers, timeout=5)
        status = f"http-{response.status_code}"
    except httpx.HTTPError as exc:
        status = f"failed: {exc.__class__.__name__}"
    Run.objects.filter(pk=run.pk).update(meta={**Run.objects.get(pk=run.pk).meta, "otlp_export": status})
    return status
