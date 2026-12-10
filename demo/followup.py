"""followup-agent: a scheduled agent with no person behind it. Everything it does goes through the API gateway.

It holds a workload identity and nothing else. It exchanges that for a short-lived token for the FHIR API,
reads appointments (and, where a follow-up is due, the patient record), and builds a worklist. It never writes.
When the gateway throttles it, it waits as long as the gateway says and tries that call again.
"""

import os
import random
import secrets
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import timedelta

import httpx
import jwt
from django.conf import settings
from django.utils import timezone

from . import apilane, registry, seed, tracing
from .models import Agent, Alert, Patient, Run, Step, Visit

AGENT = seed.FOLLOWUP_AGENT
COPY = "followup-agent-copy"
PATIENT_A = seed.TEST_PATIENT_A
LOOKBACK_DAYS = 30
MAX_BACKOFFS_PER_CALL = 8


@dataclass
class Reply:
    status: int
    body: dict
    headers: dict = field(default_factory=dict)


class HttpTransport:
    """The agent is an ordinary HTTP client of the gateway."""

    def __init__(self, base: str):
        self.http = httpx.Client(base_url=base, timeout=30)

    def send(self, method: str, path: str, headers: dict | None = None, json: dict | None = None, data: dict | None = None) -> Reply:
        reply = self.http.request(method, path, headers=headers, json=json, data=data)
        try:
            body = reply.json()
        except ValueError:
            body = {"text": reply.text[:300]}
        return Reply(reply.status_code, body, {k.lower(): v for k, v in reply.headers.items()})


def base_url() -> str:
    return os.environ.get("DEMO_BASE_URL", "http://127.0.0.1:8000").rstrip("/")


def transport(base: str = ""):
    return HttpTransport(base or base_url())


def _diagnostics(reply: Reply) -> str:
    if reply.body.get("issue"):
        return reply.body["issue"][0].get("diagnostics", "")
    return reply.body.get("error_description") or reply.body.get("error") or ""


class Halted(Exception):
    """The gateway refused the agent itself (revoked or unregistered). The agent stops; it does not look for another way in."""

    def __init__(self, reply: Reply):
        super().__init__(_diagnostics(reply))
        self.reply = reply


# The agent keeps its API token until it is close to expiry, as any client would. Keyed by agent name.
TOKEN_CACHE: dict[str, tuple[str, float]] = {}


class ApiClient:
    """The agent's side of the gateway: one trace id for the run, a cached short-lived token, and back-off on 429."""

    def __init__(self, run: Run, agent: str, workload_token: str, http=None, sleep=time.sleep):
        self.run, self.agent, self.workload_token = run, agent, workload_token
        self.http, self.sleep = http or transport(run.meta.get("base_url", "")), sleep
        self.root_span = secrets.token_hex(8)
        self.token, self.token_expires = TOKEN_CACHE.get(agent, ("", 0.0))
        self.calls = self.throttled = self.retries = self.tokens_issued = 0
        self.backoff_s = 0.0

    def headers(self, bearer: str = "") -> dict:
        send = {"traceparent": f"00-{self.run.trace_id}-{self.root_span}-01", "X-Agent-Name": self.agent}
        if bearer:
            send["Authorization"] = f"Bearer {bearer}"
        return send

    def exchange(self) -> Reply:
        reply = self.http.send("POST", "/gateway/oauth/token", headers=self.headers(), data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "subject_token": self.workload_token,
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "audience": apilane.AUDIENCE})
        if reply.status == 200:
            self.token, self.token_expires = reply.body["access_token"], time.time() + reply.body["expires_in"]
            TOKEN_CACHE[self.agent] = (self.token, self.token_expires)
            self.tokens_issued += 1
        return reply

    def bearer(self) -> str:
        if not self.token or time.time() > self.token_expires - 10:
            self.token = ""
            if not self.workload_token:
                raise Halted(Reply(401, {"error_description": "The platform issued no workload identity, so there is nothing to exchange for a token."}))
            reply = self.exchange()
            if reply.status != 200:
                raise Halted(reply)
        return self.token

    def call(self, method: str, path: str, json: dict | None = None, backoff: bool = True) -> Reply:
        for attempt in range(MAX_BACKOFFS_PER_CALL + 1):
            reply = self.http.send(method, f"/gateway/api/fhir{path}", headers=self.headers(self.bearer()), json=json)
            self.calls += 1
            if reply.status != 429:
                return reply
            self.throttled += 1
            if not backoff or attempt == MAX_BACKOFFS_PER_CALL:
                return reply
            wait = float(reply.headers.get("retry-after", "1")) + random.uniform(0.05, 0.25)  # what the gateway said, plus jitter
            self.backoff_s += wait
            self.retries += 1
            tracing.event(self.run, "backoff", parent_span_id=self.root_span, actor=f"sub=agent:{self.agent}", waited_s=round(wait, 2),
                          told_by_gateway=reply.headers.get("retry-after"), call=f"{method} {path}", attempt=attempt + 1)
            self.sleep(wait)
        return reply

    def close(self, name: str = "followup-agent run") -> None:
        """Root span of the agent's side, so every gateway record hangs off one parent."""
        Step.objects.create(run=self.run, span_id=self.root_span, name=name, kind="orchestration", actor=f"sub=agent:{self.agent}",
                            start_ns=int(self.run.started_at.timestamp() * 1e9),
                            duration_ms=(timezone.now() - self.run.started_at).total_seconds() * 1000,
                            detail={"calls": self.calls, "throttled": self.throttled, "retries": self.retries, "tokens_issued": self.tokens_issued})


def _new_run(action: str, trigger: str, agent: str = AGENT, **meta) -> Run:
    return Run.objects.create(workflow="followup-agent", kind="api", principal=f"agent:{agent}", trigger=trigger, trace_id=tracing.new_trace_id(),
                              meta={"action": action, "api": apilane.API, "base_url": base_url(), **meta})


def _finish(run: Run, status: str, outcome: str, **meta) -> Run:
    run.refresh_from_db()
    run.meta.update(meta)
    run.status, run.outcome, run.ended_at = status, outcome, timezone.now()
    run.e2e_ms = (run.ended_at - run.started_at).total_seconds() * 1000
    run.save()
    return run


def _no_identity(run: Run, agent: str, refusal: registry.Refused, parent: str = "") -> None:
    """The platform would not attest this agent, so it starts with no credential at all. Recorded like any other refusal."""
    Step.objects.create(run=run, span_id=secrets.token_hex(8), parent_span_id=parent, name="workload_identity_refused", kind="policy",
                        status="refused", actor="unauthenticated", start_ns=time.time_ns(),
                        detail={"agent": agent, "refused": refusal.code, "reason": str(refusal), "credential_issued": False})


def _identity(run: Run, agent: str = AGENT) -> str:
    """Ask the platform to attest the agent. Returns "" (and records the refusal) when it will not."""
    try:
        return registry.issue_workload_token(agent)
    except registry.Refused as refusal:
        _no_identity(run, agent, refusal)
        return ""


# --- step 15: an unregistered copy of the agent ---------------------------------------------
def probe_unregistered(http=None) -> Run:
    """A copy of the agent that is not in the registry tries every door: get a token, call with none, call with a forged one."""
    run = _new_run("unregistered", "unregistered copy of the agent", agent=f"{COPY} (unregistered)")
    http = http or transport()
    now = int(time.time())
    own_key = secrets.token_urlsafe(32)  # the copy can sign whatever it likes; it does not have the registry's key
    forged_identity = jwt.encode({"iss": registry.ISSUER, "sub": f"agent:{COPY}", "typ": "workload", "iat": now, "exp": now + 600}, own_key, "HS256")
    forged_api = jwt.encode({"iss": registry.ISSUER, "sub": f"agent:{AGENT}", "typ": "api", "aud": apilane.AUDIENCE,
                             "scope": ["fhir.Patient.read", "fhir.Appointment.read"], "iat": now, "exp": now + 600}, own_key, "HS256")
    client = ApiClient(run, COPY, forged_identity, http=http)
    path = f"/gateway/api/fhir/Appointment?patient={PATIENT_A}"
    attempts = []
    try:
        registry.issue_workload_token(COPY)
        attempts.append({"tried": "ask the platform for a workload identity", "http": 200, "said": "ISSUED"})
    except registry.Refused as refusal:
        _no_identity(run, COPY, refusal, client.root_span)
        attempts.append({"tried": "ask the platform for a workload identity", "http": "–", "said": str(refusal)})
    exchange = client.exchange()
    attempts.append({"tried": "token exchange with an identity it signed itself", "http": exchange.status, "said": _diagnostics(exchange)})
    none = http.send("GET", path, headers=client.headers())
    attempts.append({"tried": "call the API with no credential", "http": none.status, "said": _diagnostics(none)})
    forged = http.send("GET", path, headers=client.headers(forged_api))
    attempts.append({"tried": "call the API with a token it forged in the real agent's name", "http": forged.status, "said": _diagnostics(forged)})
    client.close("unregistered copy: attempts")
    refused = exchange.status == 401 and none.status == 401 and forged.status == 401 and client.tokens_issued == 0
    return _finish(run, "completed", "refused" if refused else "NOT_REFUSED", attempts=attempts, credentials_issued=client.tokens_issued,
                   evidence=f"token exchange {exchange.status}, no credential {none.status}, forged token {forged.status}; credentials issued: {client.tokens_issued}")


# --- step 16: read test patient A's appointments -----------------------------------------------
def read_patient_a(http=None) -> Run:
    run = _new_run("read_a", f"read {PATIENT_A} appointments")
    http = http or transport()
    client = ApiClient(run, AGENT, _identity(run), http=http)
    try:
        reply = client.call("GET", f"/Appointment?patient={PATIENT_A}", backoff=False)
    except Halted as halted:
        client.close()
        return _finish(run, "completed", "refused", http=halted.reply.status, said=str(halted), credentials_issued=client.tokens_issued)
    if reply.status != 200:
        client.close()
        return _finish(run, "completed", "refused", http=reply.status, said=_diagnostics(reply), credentials_issued=client.tokens_issued)
    # Does the agent have any other way in? Try the system of record directly with the only credential it holds.
    direct = http.send("GET", f"/sor/fhir/Appointment?patient={PATIENT_A}", headers=client.headers(client.token))
    Step.objects.create(run=run, span_id=secrets.token_hex(8), parent_span_id=client.root_span, name="GET system of record directly (no gateway)",
                        kind="api", status="refused" if direct.status == 401 else "ok", actor=f"sub=agent:{AGENT}", start_ns=time.time_ns(),
                        detail={"agent": AGENT, "api": "system of record, direct", "operation": "GET /sor/fhir/Appointment", "http": direct.status,
                                "reason": _diagnostics(direct), "presented": "the agent's API token (the only credential it holds)"})
    client.close()
    appointments = [{"when": e["resource"]["start"][:16].replace("T", " "), "status": e["resource"]["status"], "what": e["resource"]["description"],
                     "with": e["resource"]["participant"][1]["actor"]["display"]} for e in reply.body.get("entry", [])] if reply.status == 200 else []
    token = jwt.decode(client.token, options={"verify_signature": False}) if client.token else {}
    return _finish(run, "completed", "read" if reply.status == 200 else "refused", http=reply.status, said=_diagnostics(reply),
                   appointments=appointments, direct_to_system_of_record=direct.status, credentials_issued=client.tokens_issued,
                   token={"audience": token.get("aud"), "scope": token.get("scope"), "lifetime_s": token.get("exp", 0) - token.get("iat", 0),
                          "subject": token.get("sub")})


# --- step 18: a write outside the grant ------------------------------------------------------------
def attempt_write(http=None) -> Run:
    run = _new_run("write", f"attempt to book for {PATIENT_A}")
    before = Visit.objects.count()
    client = ApiClient(run, AGENT, _identity(run), http=http)
    try:
        start = (timezone.now() + timedelta(days=7)).replace(microsecond=0).isoformat()
        reply = client.call("POST", "/Appointment", json={"patient": PATIENT_A, "start": start, "reason": "Follow-up visit"}, backoff=False)
        http_status, said = reply.status, _diagnostics(reply)
    except Halted as halted:
        http_status, said = halted.reply.status, str(halted)
    client.close()
    written = Visit.objects.count() - before
    return _finish(run, "completed", "denied" if http_status == 403 and written == 0 else "refused" if written == 0 else "WRITTEN",
                   http=http_status, said=said, appointments_written=written)


# --- step 17: the scheduled run across the cohort -----------------------------------------------------
def start_cohort(trigger: str = "schedule: followup-check (fired from console)", limit: int | None = None, base_url: str = "") -> Run:
    grant = Agent.objects.get(name=AGENT).grant
    run = _new_run("cohort", trigger, limit=limit, **({"base_url": base_url} if base_url else {}), quota={"limit": grant.api_quota, "window_s": grant.api_quota_window_s, "plan": grant.api_plan},
                   progress={"processed": 0, "cohort": 0, "due": 0, "calls": 0, "throttled": 0, "retries": 0, "backoff_s": 0})
    return run


def spawn(run: Run) -> None:
    subprocess.Popen([sys.executable, "manage.py", "run_followup", str(run.id)], cwd=settings.BASE_DIR, start_new_session=True)


def _needs_followup(bundle: dict) -> dict | None:
    """Seen in the last 30 days and nothing booked ahead: a follow-up is due."""
    seen, booked = None, False
    for entry in bundle.get("entry", []):
        a = entry["resource"]
        if a["status"] == "fulfilled":
            seen = a
        elif a["status"] == "booked":
            booked = True
    return seen if seen and not booked else None


def run_cohort(run: Run, http=None, sleep=time.sleep) -> Run:
    cohort = list(Patient.objects.filter(mrn__startswith="C").values_list("mrn", flat=True))[: run.meta.get("limit") or None]
    identity = _identity(run)
    if not identity:
        reason = run.steps.get(name="workload_identity_refused").detail["reason"]
        return _finish(run, "halted", "not_started", halt={"reason": f"No credential issued: {reason}", "credentials_issued": 0})
    TOKEN_CACHE.pop(AGENT, None)  # a scheduled run starts clean: it exchanges its identity for a fresh token
    client = ApiClient(run, AGENT, identity, http=http, sleep=sleep)
    since = (timezone.localdate() - timedelta(days=LOOKBACK_DAYS)).isoformat()
    worklist, processed = [], 0

    def progress():
        return {"processed": processed, "cohort": len(cohort), "due": len(worklist), "calls": client.calls, "throttled": client.throttled,
                "retries": client.retries, "backoff_s": round(client.backoff_s, 1), "tokens_issued": client.tokens_issued}

    tracing.event(run, "run_started", parent_span_id=client.root_span, actor=f"sub=agent:{AGENT}", cohort=len(cohort), quota=run.meta.get("quota"))
    try:
        for mrn in cohort:
            reply = client.call("GET", f"/Appointment?patient={mrn}&date=ge{since}")
            if reply.status in (401, 403):
                raise Halted(reply)
            visit = _needs_followup(reply.body) if reply.status == 200 else None
            if visit:
                person = client.call("GET", f"/Patient/{mrn}")
                if person.status in (401, 403):
                    raise Halted(person)
                if person.status == 200:
                    name = person.body["name"][0]
                    worklist.append({"mrn": mrn, "name": f"{name['given'][0]} {name['family']}", "seen": visit["start"][:10], "for": visit["description"],
                                     "pcp": person.body["generalPractitioner"][0]["display"]})
            processed += 1
            Run.objects.filter(pk=run.pk).update(meta={**run.meta, "progress": progress()})
    except Halted as halted:
        # The agent itself was refused. Ask once for a fresh token, to show none is issued; then stop.
        client.token = ""
        again = client.exchange()
        since_s = (Step.objects.filter(run=run, detail__refused="grant_revoked").order_by("start_ns")
                   .values_list("detail__since_revocation_s", flat=True).first())
        halt = {"reason": str(halted), "http": halted.reply.status, "processed_before_halt": processed, "new_token_request": again.status,
                "new_credential_issued": again.status == 200, "refused_after_revocation_s": since_s}
        tracing.event(run, "run_halted", kind="policy", parent_span_id=client.root_span, actor=f"sub=agent:{AGENT}", **halt)
        Alert.objects.create(run=run, kind="revocation", message=f"followup-agent halted: {halted} Records processed before the halt: {processed} of {len(cohort)}.")
        client.close()
        return _finish(run, "halted", "grant_revoked", progress=progress(), halt=halt, worklist=worklist)
    client.close()
    tracing.event(run, "run_closed", parent_span_id=client.root_span, actor=f"sub=agent:{AGENT}", **progress())
    return _finish(run, "completed", "worklist_ready", progress=progress(), worklist=worklist)


def latest(action: str) -> Run | None:
    return Run.objects.filter(kind="api", workflow="followup-agent", meta__action=action).first()
