"""API gateway lane: a scheduled agent reaching the system of record's REST/FHIR API.

Three parts, kept apart on purpose:

* the token endpoint, where the agent swaps its workload identity for a short-lived token for this one API;
* the API gateway, which decides every call against the registry as it is now (registered, grant live, scope,
  quota), records it, and only then forwards it with the system of record's key;
* the system of record's FHIR API, which accepts nothing without that key. The agent never holds it.

The gateway here is a stand-in that runs in this app. It keeps no agent list of its own: every decision reads
the same registry record the AI gateway lane uses, so a change in the registry needs no change here.
"""

import hashlib
import hmac
import json
import math
import time
from datetime import datetime

from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import registry, tools
from .models import Agent, Grant, Patient, Run, Step, Visit
from .tracing import new_trace_id

API = "sor-fhir-api"
API_TITLE = "System-of-record FHIR API (R4 subset)"
AUDIENCE = "urn:pennmed:sor-fhir-api"
GATEWAY = "pennmed-api-gateway (stand-in)"
SCOPE_PREFIX = "fhir."

# (method, resource) -> scope. This table is the API's contract; a grant is a subset of its scopes.
OPERATIONS = [
    ("GET", "Patient", "fhir.Patient.read", "Read one patient record (minimum necessary)"),
    ("GET", "Appointment", "fhir.Appointment.read", "Search a patient's appointments"),
    ("POST", "Appointment", "fhir.Appointment.write", "Book an appointment"),
    ("PUT", "Appointment", "fhir.Appointment.write", "Change an appointment"),
    ("POST", "Communication", "fhir.Communication.write", "Write an outreach message"),
]
SCOPES = {(method, resource): scope for method, resource, scope, _ in OPERATIONS}


def sor_key() -> str:
    """The system of record's own credential. Only the gateway process reads it."""
    return hashlib.sha256(f"sor-key:{settings.SECRET_KEY}".encode()).hexdigest()


def outcome(code: str, text: str) -> dict:
    return {"resourceType": "OperationOutcome", "issue": [{"severity": "error", "code": code, "diagnostics": text}]}


# --- the system of record ----------------------------------------------------------
def _appointment_json(v: Visit) -> dict:
    return {"resourceType": "Appointment", "id": str(v.id), "status": "fulfilled" if v.start < timezone.now() else "booked",
            "start": v.start.isoformat(), "description": v.reason, "serviceType": v.visit_type,
            "participant": [{"actor": {"reference": f"Patient/{v.patient.mrn}"}}, {"actor": {"display": v.provider}}],
            "location": v.location}


def sor_handle(method: str, resource: str, rid: str, params: dict, body: dict, key: str, written_as: str = "") -> tuple[int, dict]:
    """The system of record. It knows nothing about agents: it trusts its key and nothing else."""
    if not key or not hmac.compare_digest(key, sor_key()):
        return 401, outcome("login", "The system of record accepts calls only from the API gateway.")
    tools._simulated_latency()
    try:
        if (method, resource) == ("GET", "Patient"):
            p = Patient.objects.get(mrn=rid)
            return 200, {"resourceType": "Patient", "id": p.mrn, "name": [{"given": [p.given], "family": p.family}],
                         "birthDate": str(p.birth_date), "telecom": [{"system": "phone", "value": p.phone}],
                         "generalPractitioner": [{"display": p.pcp}]}
        if (method, resource) == ("GET", "Appointment"):
            patient = Patient.objects.get(mrn=params.get("patient", ""))
            found = Visit.objects.filter(patient=patient).select_related("patient")
            if params.get("date", "").startswith("ge"):
                found = found.filter(start__date__gte=params["date"][2:])
            return 200, {"resourceType": "Bundle", "type": "searchset", "total": found.count(),
                         "entry": [{"resource": _appointment_json(v)} for v in found]}
        if (method, resource) == ("POST", "Appointment"):
            patient = Patient.objects.get(mrn=body.get("patient", ""))
            start = datetime.fromisoformat(body["start"])
            v = Visit.objects.create(patient=patient, start=start if start.tzinfo else timezone.make_aware(start), provider=patient.pcp,
                                     location="Penn Primary Care", visit_type="primary-care", reason=str(body.get("reason", ""))[:300],
                                     written_as=written_as)
            return 201, _appointment_json(v)
    except Patient.DoesNotExist:
        return 404, outcome("not-found", "No such patient.")
    except (KeyError, ValueError) as problem:
        return 400, outcome("invalid", f"{problem.__class__.__name__}: {problem}")
    return 405, outcome("not-supported", f"{method} {resource} is not offered by this stand-in.")


@csrf_exempt
def sor_view(request, resource: str, rid: str = ""):
    """Direct door to the system of record, for showing that an agent cannot use it."""
    status, body = sor_handle(request.method, resource, rid, request.GET.dict(), {}, request.headers.get("X-SoR-Key", ""))
    return JsonResponse(body, status=status)


# --- audit records -------------------------------------------------------------------
def run_for(request, principal: str) -> tuple[Run, str]:
    """The run this call belongs to, found by its W3C trace id. A call that arrives with none gets its own record."""
    parts = request.headers.get("traceparent", "").split("-")
    trace_id, parent = (parts[1], parts[2]) if len(parts) == 4 else (new_trace_id(), "")
    run = Run.objects.filter(trace_id=trace_id).first()
    if run is None:
        run = Run.objects.create(workflow="api-gateway-call", kind="api", principal=principal, trigger="direct call",
                                 trace_id=trace_id, status="completed", ended_at=timezone.now(), meta={"via": GATEWAY})
    return run, parent


def grant_label(agent: Agent, grant: Grant) -> str:
    plan = f"; plan {grant.api_plan} {grant.api_quota}/{grant.api_quota_window_s}s" if grant.api_quota else ""
    return f"grant #{grant.pk}: {' '.join(grant.scopes) or 'no scopes'}{plan}"


def window_usage(actor: str, window_s: int, now_ns: int) -> tuple[int, int]:
    """Calls the gateway forwarded for this agent inside the current window, and when the oldest was made."""
    starts = list(Step.objects.filter(kind="api", actor=actor, status="ok", start_ns__gt=now_ns - window_s * 1_000_000_000)
                  .order_by("start_ns").values_list("start_ns", flat=True))
    return len(starts), (starts[0] if starts else now_ns)


# --- the gateway ---------------------------------------------------------------------
def _bearer(request) -> str:
    value = request.headers.get("Authorization", "")
    return value[7:].strip() if value.lower().startswith("bearer ") else ""


@csrf_exempt
def gateway_view(request, resource: str, rid: str = ""):
    """One call through the API gateway: identify, check the registry, check scope, check quota, forward, record."""
    started, start_ns = time.perf_counter(), time.time_ns()
    method, params = request.method, request.GET.dict()
    operation = f"{method} /{resource}" + ("/{id}" if rid else "")
    detail = {"api": API, "operation": operation, "path": request.get_full_path(), "gateway": GATEWAY,
              "claimed_agent": request.headers.get("X-Agent-Name", "")}
    actor, status, upstream_ms, headers = "unauthenticated", "refused", 0.0, {}
    token = _bearer(request)

    def refuse(http: int, code: str, text: str):
        detail.update(decision="deny", refused=code, reason=text)
        return http, outcome(code, text)

    try:
        claims = registry.decode(token, audience=AUDIENCE)
        actor = registry.actor_label(claims)
        name = registry.acting_agent(claims)
        if claims.get("typ") != "api" or not name:
            raise registry.Refused("invalid_token", "Not a token for this API")
        detail["agent"] = name
        detail["token"] = {"jti": claims.get("jti"), "expires_in_s": claims["exp"] - int(time.time())}
        grant = registry._registered_agent(name)  # the registry as it is now, not as it was when the token was issued
        agent = grant.agent
        detail.update(grant=grant_label(agent, grant), grant_id=grant.pk, cost_center=agent.cost_center, owner=agent.owner)
        scope = SCOPES.get((method, resource))
        detail["scope_required"] = scope or ""
        if scope is None:
            http, body = refuse(404, "not-found", f"{API} has no operation {operation}")
        elif scope not in grant.scopes or scope not in claims.get("scope", []):
            http, body = refuse(403, "out_of_grant", f"'{scope}' is outside the grant of '{name}'. {operation} was not sent to the system of record.")
        else:
            used, oldest_ns = window_usage(actor, grant.api_quota_window_s, start_ns) if grant.api_quota else (0, start_ns)
            if grant.api_quota:
                headers = {"X-RateLimit-Limit": str(grant.api_quota), "X-RateLimit-Window": f"{grant.api_quota_window_s}s",
                           "X-RateLimit-Remaining": str(max(grant.api_quota - used - 1, 0))}
                detail["quota"] = {"limit": grant.api_quota, "window_s": grant.api_quota_window_s, "used": used}
            if grant.api_quota and used >= grant.api_quota:
                wait = max(grant.api_quota_window_s - (start_ns - oldest_ns) / 1e9, 0.05)
                headers.update({"Retry-After": str(math.ceil(wait)), "X-RateLimit-Remaining": "0", "X-RateLimit-Reset-Ms": str(round(wait * 1000))})
                status = "throttled"
                detail.update(decision="throttle", refused="throttled", retry_after_s=round(wait, 2))
                text = (f"Quota for {name} on {API} reached: {grant.api_quota} calls per {grant.api_quota_window_s} s "
                        f"(plan {grant.api_plan}). Retry after {math.ceil(wait)} s. The call was not sent to the system of record.")
                detail["reason"] = text
                http, body = 429, outcome("throttled", text)
            else:
                payload = json.loads(request.body or b"{}") if method in ("POST", "PUT") else {}
                upstream = time.perf_counter()
                http, body = sor_handle(method, resource, rid, params, payload, sor_key(), written_as=actor)
                upstream_ms = (time.perf_counter() - upstream) * 1000
                status = "ok" if http < 400 else "error"
                detail.update(decision="allow", patient=rid if resource == "Patient" else params.get("patient", ""))
    except registry.Refused as refusal:
        http = 403 if refusal.code == "grant_revoked" else 401
        http, body = refuse(http, refusal.code, str(refusal))
        known = Grant.objects.filter(agent__name=detail.get("agent", "")).select_related("agent").first()
        if known:  # the caller was identified, so the record still names its grant, even a revoked one
            detail.update(grant=grant_label(known.agent, known) + ("" if known.active else "; REVOKED"), grant_id=known.pk,
                          cost_center=known.agent.cost_center, owner=known.agent.owner)
        if refusal.code == "grant_revoked":
            revoked_at = known.revoked_at
            detail["since_revocation_s"] = round((timezone.now() - revoked_at).total_seconds(), 2)
            detail["token_still_valid"] = True  # the token had not expired; the registry check refused it anyway
    except ValueError:
        http, body = refuse(400, "invalid", "Request body is not JSON")

    run, parent = run_for(request, detail.get("agent") and f"agent:{detail['agent']}" or "unauthenticated")
    total_ms = (time.perf_counter() - started) * 1000
    detail.update(http=http, correlation_id=run.trace_id, gateway_ms=round(total_ms - upstream_ms, 2), upstream_ms=round(upstream_ms, 2))
    Step.objects.create(run=run, span_id=new_trace_id()[:16], parent_span_id=parent, name=f"{method} /{resource}", kind="api",
                        status=status, actor=actor, start_ns=start_ns, duration_ms=total_ms, third_party_ms=upstream_ms,
                        consequential=status == "ok" and method != "GET", detail=detail)
    response = JsonResponse(body, status=http)
    for key, value in {**headers, "X-Correlation-Id": run.trace_id, "X-Gateway": GATEWAY}.items():
        response[key] = value
    return response


@csrf_exempt
def token_view(request):
    """Token exchange (RFC 8693): the agent's workload identity for a short-lived token for one API."""
    start_ns, started = time.time_ns(), time.perf_counter()
    form = request.POST
    detail = {"api": API, "operation": "POST /oauth/token", "grant_type": form.get("grant_type", ""), "audience": form.get("audience", ""),
              "claimed_agent": request.headers.get("X-Agent-Name", "")}
    actor, status = "unauthenticated", "refused"
    try:
        if form.get("grant_type") != "urn:ietf:params:oauth:grant-type:token-exchange":
            raise registry.Refused("unsupported_grant_type", "Only token exchange is offered")
        if form.get("audience") != AUDIENCE:
            raise registry.Refused("invalid_target", "Unknown audience")
        issued = registry.exchange_for_api(form.get("subject_token", ""), AUDIENCE, SCOPE_PREFIX)
        claims = registry.decode(issued["access_token"], audience=AUDIENCE)
        actor, status, http, body = registry.actor_label(claims), "ok", 200, issued
        detail.update(agent=registry.acting_agent(claims), decision="issue", scope=issued["scope"], expires_in_s=issued["expires_in"],
                      token={"jti": claims["jti"]}, credential_issued=True)
    except registry.Refused as refusal:
        http = 400 if refusal.code in ("unsupported_grant_type", "invalid_target") else 401
        body = {"error": "invalid_grant" if http == 401 else refusal.code, "error_description": str(refusal)}
        detail.update(decision="deny", refused=refusal.code, reason=str(refusal), credential_issued=False)
        try:  # name the agent on the refusal when its identity checks out, e.g. a revoked agent asking for a new token
            name = registry.acting_agent(registry.decode(form.get("subject_token", "")))
            known = Grant.objects.filter(agent__name=name).select_related("agent").first()
            if known:
                actor = f"sub=agent:{name}"
                detail.update(agent=name, grant=grant_label(known.agent, known) + ("" if known.active else "; REVOKED"), grant_id=known.pk,
                              cost_center=known.agent.cost_center, owner=known.agent.owner)
                if refusal.code == "grant_revoked":
                    detail["since_revocation_s"] = round((timezone.now() - known.revoked_at).total_seconds(), 2)
        except registry.Refused:
            pass
    run, parent = run_for(request, detail.get("agent") and f"agent:{detail['agent']}" or "unauthenticated")
    detail.update(http=http, correlation_id=run.trace_id)
    Step.objects.create(run=run, span_id=new_trace_id()[:16], parent_span_id=parent, name="POST /oauth/token", kind="token", status=status,
                        actor=actor, start_ns=start_ns, duration_ms=(time.perf_counter() - started) * 1000, detail=detail)
    return JsonResponse(body, status=http)


# --- the registry change Penn makes live ---------------------------------------------------
def registry_change(action: str, agent_name: str, by: str) -> Run:
    """Revoke or restore an agent's grant in the registry, and record who did it. Nothing is changed on the gateway."""
    grant = Grant.objects.get(agent__name=agent_name)
    now = timezone.now()
    if action == "revoke":
        Grant.objects.filter(pk=grant.pk, revoked_at__isnull=True).update(revoked_at=now, revoked_by=by)
    else:
        Grant.objects.filter(pk=grant.pk).update(revoked_at=None, revoked_by="")
    run = Run.objects.create(workflow="registry-change", kind="registry", principal=f"operator:{by}", trigger=f"{action} {agent_name}",
                             trace_id=new_trace_id(), status="completed", outcome=f"grant_{action}d", ended_at=now,
                             meta={"agent": agent_name, "action": action, "gateway_configuration_changed": False})
    Step.objects.create(run=run, span_id=new_trace_id()[:16], name=f"grant_{action}d", kind="policy", actor=f"operator:{by}",
                        start_ns=time.time_ns(), detail={"agent": agent_name, "grant_id": grant.pk, "at": now.isoformat()})
    return run


def api_products(agent: Agent) -> dict:
    """How one registry record maps to API access: the subscription, its plan, and each operation it does or does not reach."""
    grant = agent.grant
    return {"api": API, "title": API_TITLE, "audience": AUDIENCE, "plan": grant.api_plan, "quota": grant.api_quota,
            "window_s": grant.api_quota_window_s, "token_ttl_s": registry.API_TOKEN_TTL_SECONDS,
            "subscription": "revoked" if not grant.active else "approved",
            "operations": [{"method": m, "resource": r, "scope": s, "what": what, "allowed": s in grant.scopes} for m, r, s, what in OPERATIONS]}

