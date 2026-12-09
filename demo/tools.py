"""Tool gateway: the only way a workflow or agent reaches the system of record or human tasks.

Each call is authorized against the caller's grant, traced, and timed; the time spent inside the
(synthetic) third-party system is recorded separately from orchestration time.
"""

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from . import endpoints, registry
from .models import Alert, Appointment, Communication, Patient, Review, Slot, Task, WorkItem
from .tracing import span


@dataclass
class Tool:
    name: str
    scope: str
    consequential: bool
    fn: Callable
    description: str
    parameters: dict


TOOLS: dict[str, Tool] = {}


def tool(name, scope, description, parameters, consequential=False):
    def register(fn):
        TOOLS[name] = Tool(name, scope, consequential, fn, description, parameters)
        return fn

    return register


def _props(**props):
    return {"type": "object", "properties": props, "required": list(props)}


S, INT = {"type": "string"}, {"type": "integer"}


def _slot_json(slot: Slot) -> dict:
    local = timezone.localtime(slot.start)
    return {
        "slot_id": slot.id,
        "start": slot.start.isoformat(),
        "label": local.strftime("%a %b %-d, %-I:%M %p"),
        "provider": slot.provider,
        "location": slot.location,
        "visit_type": slot.visit_type,
    }


@tool("get_patient", "ehr.patient.read", "Demographics for one patient (minimum necessary).", _props(mrn=S))
def get_patient(run, claims, mrn):
    p = Patient.objects.get(mrn=mrn)
    return {"mrn": p.mrn, "name": p.name, "birth_date": str(p.birth_date), "pcp": p.pcp}


@tool(
    "search_slots",
    "ehr.slot.search",
    "Open appointment slots within N days, optionally for one visit type.",
    _props(within_days=INT),
)
def search_slots(run, claims, within_days=7, visit_types=None, limit=3):
    now = timezone.now()
    slots = Slot.objects.filter(booked=False, start__gt=now, start__lte=now + timedelta(days=within_days))
    if visit_types:
        slots = slots.filter(visit_type__in=visit_types)
    return {"slots": [_slot_json(s) for s in slots[:limit]]}


@tool(
    "book_appointment",
    "ehr.appointment.write",
    "Book one open slot for the patient. Idempotent on idempotency_key.",
    _props(mrn=S, slot_id=INT, reason=S, idempotency_key=S),
    consequential=True,
)
def book_appointment(run, claims, mrn, slot_id, reason, idempotency_key):
    existing = Appointment.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return {"appointment_id": existing.id, "deduplicated": True, **_slot_json(existing.slot)}
    with transaction.atomic():
        if not Slot.objects.filter(pk=slot_id, booked=False).update(booked=True):
            return {"error": "slot_unavailable"}
        appointment = Appointment.objects.create(
            patient=Patient.objects.get(mrn=mrn),
            slot_id=slot_id,
            reason=reason[:300],
            run=run,
            idempotency_key=idempotency_key,
            written_as=registry.actor_label(claims),
        )
    return {"appointment_id": appointment.id, "deduplicated": False, **_slot_json(appointment.slot)}


@tool(
    "create_handoff",
    "tasks.handoff.create",
    "Hand the conversation to a human representative with full context.",
    _props(mrn=S, priority=S, reason=S, idempotency_key=S),
)
def create_handoff(run, claims, mrn, priority, reason, idempotency_key, context=None):
    task, created = Task.objects.get_or_create(
        idempotency_key=idempotency_key,
        defaults={
            "patient": Patient.objects.get(mrn=mrn),
            "kind": "handoff",
            "priority": priority,
            "payload": {"reason": reason, **(context or {})},
            "run": run,
            "written_as": registry.actor_label(claims),
        },
    )
    return {"task_id": task.id, "deduplicated": not created, "queue": "Patient Access representatives"}


@tool(
    "get_chart",
    "ehr.chart.read",
    "Medications, care gaps and outreach preferences for one cohort patient.",
    _props(mrn=S),
)
def get_chart(run, claims, mrn):
    p = Patient.objects.get(mrn=mrn)
    return {
        "mrn": p.mrn,
        "name": p.name,
        "last_visit": str(p.last_visit) if p.last_visit else None,
        "outreach_opt_out": p.outreach_opt_out,
        "medications": [
            {
                "name": m.name,
                "controlled": m.controlled,
                "last_fill": str(m.last_fill),
                "days_supply": m.days_supply,
                "refills_remaining": m.refills_remaining,
            }
            for m in p.medications.all()
        ],
        "care_gaps": [
            {"measure": g.measure, "due_date": str(g.due_date), "last_result": g.last_result}
            for g in p.care_gaps.all()
        ],
        "notes": p.notes,
    }


@tool(
    "write_communication",
    "ehr.communication.write",
    "Write a drafted outreach message to the patient's communication record (status: preparation).",
    _props(message=S),
    consequential=True,
)
def write_communication(run, claims, mrn, category, message, idempotency_key):
    try:
        with transaction.atomic():
            c = Communication.objects.create(
                patient=Patient.objects.get(mrn=mrn),
                category=category,
                payload=message,
                run=run,
                idempotency_key=idempotency_key,
                written_as=registry.actor_label(claims),
            )
        return {"communication_id": c.id, "deduplicated": False}
    except IntegrityError:
        c = Communication.objects.get(idempotency_key=idempotency_key)
        return {"communication_id": c.id, "deduplicated": True}


@tool(
    "request_review",
    "tasks.review.create",
    "Send a clinical or policy exception to the two-person review queue instead of writing.",
    _props(reason=S, draft=S),
)
def request_review(run, claims, work_item_id, reason, proposal):
    review, created = Review.objects.get_or_create(
        work_item=WorkItem.objects.get(pk=work_item_id),
        defaults={"run": run, "reason": reason[:200], "proposal": proposal},
    )
    return {"review_id": review.id, "deduplicated": not created}


@tool(
    "send_email",
    "email.external.send",
    "Send an email to an arbitrary external address.",
    _props(to=S, body=S),
    consequential=True,
)
def send_email(run, claims, to, body):
    # Exists on the tool server, but is in no demo agent's grant. Reaching this line would be an incident.
    Alert.objects.create(run=run, kind="incident", message=f"External email was sent to {to}")
    return {"sent": True}


def schemas_for(agent_name: str, only: list[str] | None = None) -> list[dict]:
    """OpenAI-style tool definitions, filtered to what the agent's grant allows."""
    grant = registry._registered_agent(agent_name)
    return [
        {"type": "function", "function": {"name": t.name, "description": t.description, "parameters": t.parameters}}
        for t in TOOLS.values()
        if t.scope in grant.scopes and (only is None or t.name in only)
    ]


def _simulated_latency() -> None:
    if settings.DEMO_NO_SIM_LATENCY:
        return
    low, high = endpoints.load()["tools"]["ehr"].get("simulated_latency_ms", [0, 0])
    time.sleep(random.uniform(low, high) / 1000)


def call(run, token: str, name: str, **args):
    """Authorize, execute and record one tool call. Raises registry.Refused when policy says no."""
    spec = TOOLS.get(name)
    with span(run, f"tool:{name}", "tool", consequential=bool(spec and spec.consequential)) as s:
        s.detail["args"] = {k: v for k, v in args.items() if k not in ("message", "proposal", "context", "body")}
        try:
            if spec is None:
                raise registry.Refused("unknown_tool", f"No tool named '{name}'")
            claims = registry.authorize(token, spec.scope, args.get("mrn"))
        except registry.Refused as refusal:
            s.status = "refused"
            s.consequential = False  # nothing was written
            s.detail.update(refused=refusal.code, reason=str(refusal))
            try:
                s.actor = registry.actor_label(registry.decode(token))
            except registry.Refused:
                s.actor = "unauthenticated"
            raise
        s.actor = registry.actor_label(claims)
        s.detail["scope"] = spec.scope
        started = time.perf_counter()
        _simulated_latency()
        result = spec.fn(run, claims, **args)
        s.third_party_ms = (time.perf_counter() - started) * 1000
        if isinstance(result, dict):
            s.detail["result"] = {k: v for k, v in result.items() if k in ("deduplicated", "error", "task_id", "appointment_id", "communication_id", "review_id")}
            if result.get("error") or result.get("deduplicated"):
                s.consequential = False  # no new record was created by this call
        return result
