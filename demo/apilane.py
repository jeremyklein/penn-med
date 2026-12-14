"""API gateway lane: a scheduled agent reaching the system of record's REST/FHIR API through Anypoint.

The gateway is Anypoint Flex Gateway. Nothing in this module decides whether a call is allowed:

* Anypoint holds the registration: the agent's client application, its contract on the API instance, and the
  contract's SLA tier (the quota). `scripts/anypoint_api_gateway.py` creates them and applies the policies.
* Flex Gateway enforces it on every call: Client ID Enforcement (is there an approved contract), SLA-based rate
  limiting (the quota), JWT Validation (the short-lived token, its audience, and write access on write methods).
* What runs here is only what sits behind the gateway: the system of record's FHIR API and the token issuer.
  Both accept a request only when it carries the key that the gateway adds. The agent never holds that key.

So when Anypoint refuses a call, this code never sees it. `anypoint_snapshot()` is what the setup script last read
back from Anypoint, kept so pages can show the registration without signing in.
"""

import hmac
import json
import os
import pathlib
import random
import secrets
import time
from datetime import datetime

import jwt
from django.conf import settings
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from . import registry
from .models import Agent, Patient, Run, Step, Visit
from .tracing import new_trace_id

API = "sor-fhir-api"
API_TITLE = "System-of-record FHIR API (R4 subset)"
AUDIENCE = "urn:pennmed:sor-fhir-api"
ASSET_ID = "pennmed-sor-fhir-api"  # Exchange asset and API Manager instance
BASE_PATH = "/sor-fhir-api"  # where the instance listens on the Flex Gateway
GATEWAY = "Anypoint Flex Gateway"
KEY_HEADER = "x-sor-key"  # added by the gateway (Header Injection policy); never sent by an agent
TOKEN_TTL_SECONDS = 120
WRITE_CLAIM = "fhir_write"  # "true" only in a token minted for a grant that includes a write scope
SNAPSHOT_FILE = pathlib.Path(settings.BASE_DIR) / "exports" / "anypoint-api-gateway.json"
KEY_FILE = pathlib.Path(settings.BASE_DIR) / ".api_token_key.pem"

# (method, resource) -> scope. This table is the API's contract; a grant is a subset of its scopes.
OPERATIONS = [
    ("GET", "Patient", "fhir.Patient.read", "Read one patient record (minimum necessary)"),
    ("GET", "Appointment", "fhir.Appointment.read", "Search a patient's appointments"),
    ("POST", "Appointment", "fhir.Appointment.write", "Book an appointment"),
    ("PUT", "Appointment", "fhir.Appointment.write", "Change an appointment"),
    ("POST", "Communication", "fhir.Communication.write", "Write an outreach message"),
]
SCOPES = {(method, resource): scope for method, resource, scope, _ in OPERATIONS}


# --- configuration ------------------------------------------------------------------
def setting(key: str) -> str:
    """An environment value, or the one the setup script has since written to .env (so a running server picks it up)."""
    if os.environ.get(key) or settings.TESTING:
        return os.environ.get(key, "")
    try:
        for line in (pathlib.Path(settings.BASE_DIR) / ".env").read_text().splitlines():
            if line.startswith(f"{key}="):
                return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def gateway_url() -> str:
    """Public address of the API instance on the Flex Gateway, e.g. https://<gateway host>/sor-fhir-api."""
    return (setting("SOR_API_GATEWAY_URL") or anypoint_snapshot().get("gateway_url") or "").rstrip("/")


def upstream_url() -> str:
    """Where the gateway forwards to: this machine's tools server, through the tunnel. Used to show that going around the gateway fails."""
    return (setting("SOR_UPSTREAM_URL") or anypoint_snapshot().get("upstream_url") or "").rstrip("/")


def configured() -> bool:
    return bool(gateway_url() and setting("FOLLOWUP_CLIENT_ID"))


def application_name() -> str:
    return setting("FOLLOWUP_CLIENT_APP") or "pennmed-followup-agent"


def anypoint_snapshot() -> dict:
    """What the setup script last read back from Anypoint: instance, policies, tier, application, contract."""
    try:
        return json.loads(SNAPSHOT_FILE.read_text())
    except (OSError, ValueError):
        return {}


def gateway_key() -> str:
    """The system of record's credential. Anypoint holds it (Header Injection policy); agents do not."""
    return hmac.new(settings.SECRET_KEY.encode(), b"sor-gateway-key", "sha256").hexdigest()


def agent_for_client(client_id: str) -> str:
    """The agent a registered Anypoint client application belongs to."""
    known = {setting("FOLLOWUP_CLIENT_ID"): "followup-agent"}
    return known.get(client_id, "") if client_id else ""


# --- the token issuer's signing key ------------------------------------------------------
def _private_key() -> bytes:
    """RSA key for API tokens. Only the public half is given to Anypoint, so the gateway can verify but not mint."""
    if not KEY_FILE.exists():
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        KEY_FILE.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        KEY_FILE.chmod(0o600)
    return KEY_FILE.read_bytes()


def public_key_pem() -> str:
    from cryptography.hazmat.primitives import serialization

    key = serialization.load_pem_private_key(_private_key(), password=None)
    return key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()


def public_key_text() -> str:
    """The public key as the JWT Validation policy wants it: base64 body, no header or footer lines."""
    return "".join(line for line in public_key_pem().splitlines() if not line.startswith("-----"))


def outcome(code: str, text: str) -> dict:
    return {"resourceType": "OperationOutcome", "issue": [{"severity": "error", "code": code, "diagnostics": text}]}


# --- records written behind the gateway ---------------------------------------------------
def _trace(headers: dict) -> tuple[str, str]:
    parts = (headers.get("traceparent") or "").split("-")
    if len(parts) != 4:  # in case a gateway rewrites traceparent, the caller sends the same ids in a plain header too
        parts = ["00", *(headers.get("x-correlation-id") or "").split(":"), "01"]
    return (parts[1], parts[2]) if len(parts) == 4 else ("", "")


def receipt(headers: dict, name: str, kind: str, status: str, start_ns: int, duration_ms: float, **detail) -> None:
    """One record of a request that reached this side of the gateway, filed under the caller's W3C trace id."""
    trace_id, parent = _trace(headers)
    client_id = _client_id(headers)
    agent = agent_for_client(client_id)
    run = Run.objects.filter(trace_id=trace_id).first() if trace_id else None
    if run is None:
        run = Run.objects.create(workflow="api-gateway-call", kind="api", principal=f"agent:{agent}" if agent else "unidentified",
                                 trigger="arrived with no known trace id", trace_id=trace_id or new_trace_id(), status="completed",
                                 ended_at=timezone.now(), meta={"via": GATEWAY})
    Step.objects.create(run=run, span_id=secrets.token_hex(8), parent_span_id=parent, name=name, kind=kind, status=status,
                        actor=f"client:{client_id[:8]}… ({agent})" if agent else "unidentified", start_ns=start_ns, duration_ms=duration_ms,
                        third_party_ms=duration_ms if kind == "sor" else 0, consequential=kind == "sor" and status == "ok" and not name.startswith("GET"),
                        detail={"api": API, "agent": agent, "client_id": client_id, "through_gateway": True, **detail})


def _client_id(headers: dict) -> str:
    return headers.get("client_id") or headers.get("client-id") or ""  # Django's test client turns the underscore into a dash


def _through_gateway(headers: dict) -> bool:
    key = headers.get(KEY_HEADER, "")
    return bool(key) and hmac.compare_digest(key, gateway_key())


# --- the token issuer (stands in for Penn Medicine's identity provider) -------------------------------
def idp_exchange(headers: dict, form: dict) -> tuple[int, dict]:
    """RFC 8693 token exchange: the agent's workload identity for a short-lived token for this one API.

    Reached only through the gateway, which has already checked that the caller's client application has an
    approved contract. A revoked or unregistered caller never gets this far, so no token is issued to it.
    """
    start_ns, started = time.time_ns(), time.perf_counter()
    if not _through_gateway(headers):
        return 401, {"error": "invalid_client", "error_description": "The token endpoint accepts requests only through the API gateway."}
    agent = agent_for_client(_client_id(headers))

    def refuse(http: int, code: str, text: str):
        receipt(headers, "POST /oauth/token", "token", "refused", start_ns, (time.perf_counter() - started) * 1000,
                operation="POST /oauth/token", decision="deny", refused=code, reason=text, credential_issued=False)
        return http, {"error": code, "error_description": text}

    if form.get("grant_type") != "urn:ietf:params:oauth:grant-type:token-exchange":
        return refuse(400, "unsupported_grant_type", "Only token exchange is offered")
    if form.get("audience") != AUDIENCE:
        return refuse(400, "invalid_target", "Unknown audience")
    try:
        subject = registry.decode(form.get("subject_token", ""))
    except registry.Refused as refusal:
        return refuse(400, "invalid_grant", str(refusal))
    if not agent or subject.get("typ") != "workload" or subject.get("sub") != f"agent:{agent}":
        return refuse(400, "invalid_grant", "The workload identity does not belong to the registered client that presented it.")
    scopes = list(Agent.objects.get(name=agent).grant.scopes)
    now = int(time.time())
    claims = {"iss": registry.ISSUER, "sub": f"agent:{agent}", "client_id": _client_id(headers), "aud": AUDIENCE, "typ": "api",
              "scope": " ".join(scopes), WRITE_CLAIM: "true" if any(s.endswith(".write") for s in scopes) else "false",
              "jti": secrets.token_hex(8), "iat": now, "exp": now + TOKEN_TTL_SECONDS}
    token = jwt.encode(claims, _private_key(), algorithm="RS256", headers={"kid": "pennmed-api-1"})
    receipt(headers, "POST /oauth/token", "token", "ok", start_ns, (time.perf_counter() - started) * 1000, operation="POST /oauth/token",
            decision="issue", scope=claims["scope"], expires_in_s=TOKEN_TTL_SECONDS, token={"jti": claims["jti"]}, credential_issued=True)
    return 200, {"access_token": token, "issued_token_type": "urn:ietf:params:oauth:token-type:access_token", "token_type": "Bearer",
                 "expires_in": TOKEN_TTL_SECONDS, "scope": claims["scope"]}


# --- the system of record -----------------------------------------------------------------
def _latency() -> None:
    if settings.DEMO_NO_SIM_LATENCY:
        return
    low, high = (int(v) for v in os.environ.get("SOR_API_LATENCY_MS", "15,45").split(","))
    time.sleep(random.uniform(low, high) / 1000)  # stands in for the system of record's own response time


def _appointment_json(v: Visit) -> dict:
    return {"resourceType": "Appointment", "id": str(v.id), "status": "fulfilled" if v.start < timezone.now() else "booked",
            "start": v.start.isoformat(), "description": v.reason, "serviceType": v.visit_type,
            "participant": [{"actor": {"reference": f"Patient/{v.patient.mrn}"}}, {"actor": {"display": v.provider}}],
            "location": v.location}


def _serve(method: str, resource: str, rid: str, params: dict, body: dict, written_as: str) -> tuple[int, dict]:
    try:
        if (method, resource) == ("GET", "metadata"):
            return 200, {"resourceType": "CapabilityStatement", "status": "active", "fhirVersion": "4.0.1", "title": API_TITLE}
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
                                     location="Penn Medicine Primary Care", visit_type="primary-care", reason=str(body.get("reason", ""))[:300],
                                     written_as=written_as)
            return 201, _appointment_json(v)
    except Patient.DoesNotExist:
        return 404, outcome("not-found", "No such patient.")
    except (KeyError, ValueError) as problem:
        return 400, outcome("invalid", f"{problem.__class__.__name__}: {problem}")
    return 405, outcome("not-supported", f"{method} {resource} is not offered by this stand-in.")


def sor_handle(method: str, resource: str, rid: str, params: dict, body: dict, headers: dict) -> tuple[int, dict, dict]:
    """The system of record. It knows nothing about agents or grants: it serves what arrives with the gateway's key."""
    if not _through_gateway(headers):
        return 401, outcome("login", "The system of record accepts calls only from the API gateway."), {}
    start_ns, started = time.time_ns(), time.perf_counter()
    _latency()
    agent = agent_for_client(_client_id(headers))
    status, payload = _serve(method, resource, rid, params, body, f"agent:{agent}" if agent else "unidentified")
    ms = (time.perf_counter() - started) * 1000
    operation = f"{method} /{resource}" + ("/{id}" if rid else "")
    receipt(headers, f"{method} /{resource}", "sor", "ok" if status < 400 else "error", start_ns, ms, operation=operation, http=status, decision="served",
            patient=rid if resource == "Patient" else params.get("patient", "") or body.get("patient", ""))
    return status, payload, {"x-sor-ms": f"{ms:.1f}", "x-sor-received": "1"}


# --- the same two doors, served by Django (tests, and a tunnel pointed at this app) -----------
def _headers(request) -> dict:
    return {k.lower(): v for k, v in request.headers.items()}


@csrf_exempt
def sor_view(request, resource: str, rid: str = ""):
    try:
        body = json.loads(request.body or b"{}") if request.method in ("POST", "PUT") else {}
    except ValueError:
        return JsonResponse(outcome("invalid", "Request body is not JSON"), status=400)
    status, payload, extra = sor_handle(request.method, resource, rid, request.GET.dict(), body, _headers(request))
    response = JsonResponse(payload, status=status)
    for key, value in extra.items():
        response[key] = value
    return response


@csrf_exempt
def idp_view(request):
    status, payload = idp_exchange(_headers(request), request.POST.dict())
    return JsonResponse(payload, status=status)


# --- the registry change Penn Medicine makes live: done in Anypoint, recorded here ---------------------------
def registry_change(action: str, by: str) -> Run:
    """Revoke or restore the agent's contract in Anypoint API Manager. Nothing is changed in this app or on the gateway's policies.

    Signs in to Anypoint (demo/apimanager.py). Raises apimanager.Failed if Anypoint did not accept the change.
    """
    from . import apimanager

    change = apimanager.set_agent_contract(action, broker=ASSET_ID, app_name=application_name())
    now = timezone.now()
    run = Run.objects.create(workflow="registry-change", kind="registry", principal=f"operator:{by}", trigger=f"{action} followup-agent",
                             trace_id=new_trace_id(), status="completed", outcome=f"contract_{action}d", ended_at=now,
                             meta={"agent": "followup-agent", "action": action, "where": "Anypoint API Manager", "application": change["application"],
                                   "api_instance": change["api_instance"], "contract": change["contract"], "how": change["how"],
                                   "confirmed_at": change["confirmed_at"], "gateway_policy_changes": 0})
    Step.objects.create(run=run, span_id=secrets.token_hex(8), name=f"contract_{action}d", kind="policy", actor=f"operator:{by}", start_ns=time.time_ns(),
                        detail={"agent": "followup-agent", "application": change["application"], "contract": change["contract"],
                                "api_instance": change["api_instance"], "at": now.isoformat(), "where": "Anypoint API Manager"})
    return run


def last_change() -> Run | None:
    return Run.objects.filter(kind="registry", meta__agent="followup-agent").first()


# --- how the registration maps to API access (step 14) -----------------------------------------
def grant_label() -> str:
    """The agent's grant as Anypoint holds it: the contract and its tier."""
    snap = anypoint_snapshot()
    contract, tier = snap.get("contract") or {}, snap.get("tier") or {}
    if not contract:
        return "contract in API Manager (not read back yet)"
    quota = f"; tier {tier.get('name')} {tier.get('limit')}/{tier.get('window_s')}s" if tier else ""
    return f"contract #{contract.get('id')} on {ASSET_ID}{quota}"


def api_access(agent: Agent) -> dict:
    snap = anypoint_snapshot()
    scopes = list(agent.grant.scopes)
    return {"api": API, "title": API_TITLE, "audience": AUDIENCE, "token_ttl_s": TOKEN_TTL_SECONDS, "snapshot": snap,
            "gateway_url": gateway_url(), "configured": configured(), "tier": snap.get("tier") or {}, "contract": snap.get("contract") or {},
            "application": snap.get("application") or {}, "instance": snap.get("instance") or {}, "policies": snap.get("policies") or [],
            "operations": [{"method": m, "resource": r, "scope": s, "what": what, "allowed": s in scopes} for m, r, s, what in OPERATIONS]}


# --- the gateway's own audit lines (Message Logging policy) ------------------------------------------------------
# Two lines per request, written by the gateway: one as the request arrives, one as the response leaves. The response
# line takes the agent from the token the gateway validated, so nothing in it is a tag added by a developer. Request
# attributes are not available when the response line is written, which is why there are two.
AUDIT_LABEL, AUDIT_CATEGORY = "pennmed-audit-log", "pennmed.audit"
AUDIT_REQUEST = ("#['pennmed-audit request client_id=' ++ (attributes.headers['client_id'] default 'none') ++ ' ' ++ attributes.method ++ ' ' ++ "
                 "attributes.requestPath ++ ' traceparent=' ++ (attributes.headers['traceparent'] default 'none')]")
AUDIT_API_RESPONSE = ("#['pennmed-audit response status=' ++ (attributes.statusCode default 0) ++ ' agent=' ++ (authentication.properties.claims.sub default 'none') ++ "
                      "' application=' ++ (authentication.clientName default 'none') ++ ' client_id=' ++ (authentication.clientId default 'none') ++ "
                      "' traceparent=' ++ (attributes.headers['traceparent'] default 'none')]")
AUDIT_MODEL_RESPONSE = ("#['pennmed-audit response status=' ++ (attributes.statusCode default 0) ++ ' agent=' ++ (authentication.properties.claims.sub default 'none') ++ "
                        "' cost_center=' ++ (authentication.properties.claims.cost_center default 'none') ++ ' provider=' ++ (attributes.headers['x-llm-proxy-llm-provider'] default 'none') ++ "
                        "' model=' ++ (attributes.headers['x-llm-proxy-llm-model'] default 'none') ++ ' wallet=' ++ (attributes.headers['x-model-wallet-selected'] default 'none') ++ "
                        "' correlation=' ++ (attributes.headers['x-correlation-id'] default 'none')]")


def audit_log_config(response: str) -> dict:
    def item(name: str, message: str, first: bool) -> dict:
        return {"itemName": name, "itemData": {"message": message, "conditional": "#[true]", "category": AUDIT_CATEGORY, "level": "INFO", "firstSection": first, "secondSection": not first}}

    return {"loggingConfiguration": [item("request", AUDIT_REQUEST, True), item("response", response, False)]}
