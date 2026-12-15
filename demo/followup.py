"""followup-agent: a scheduled agent with no person behind it. Every call it makes goes to Omni Gateway.

It holds two things: the credentials of its client application in Anypoint (its registration) and the workload
identity its runtime attests. Through the gateway it exchanges that identity for a 120-second token for the FHIR
API, reads appointments (and, where a follow-up is due, the patient record), and builds a worklist. It never
writes. When the gateway throttles it, it waits as long as the gateway says and tries that call again. When the
gateway refuses the agent itself, it stops.

Each call is recorded here from the caller's side: what was sent and what Anypoint answered. Requests that the
gateway let through are also recorded behind it (demo/apilane.py), under the same trace id.
"""

import json as jsonlib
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
UNREGISTERED_TRIES = ("ask for a token with no client credentials", "ask for a token with credentials it made up", "call the API with no credentials",
                      "call the API with made-up credentials and a token forged in the real agent's name")
PATIENT_A = seed.TEST_PATIENT_A
LOOKBACK_DAYS = 30
MAX_BACKOFFS_PER_CALL = 8


@dataclass
class Reply:
    status: int
    body: dict
    headers: dict = field(default_factory=dict)


class HttpTransport:
    """The agent is an ordinary HTTPS client of the gateway."""

    def __init__(self):
        self.http = httpx.Client(timeout=30)

    def send(self, method: str, url: str, headers: dict | None = None, json: dict | None = None, data: dict | None = None) -> Reply:
        try:
            reply = self.http.request(method, url, headers=headers, json=json, data=data)
        except httpx.HTTPError as problem:
            return Reply(0, {"error": f"{problem.__class__.__name__}: could not reach {httpx.URL(url).host}"})
        try:
            body = reply.json()
            body = body if isinstance(body, dict) else {"value": body}
        except ValueError:
            body = {"text": reply.text[:300]}
        return Reply(reply.status_code, body, {k.lower(): v for k, v in reply.headers.items()})


def transport():
    return HttpTransport()


def credentials() -> tuple[str, str]:
    """The agent's registration: its client application in Anypoint (written to .env by the setup script)."""
    return apilane.setting("FOLLOWUP_CLIENT_ID"), apilane.setting("FOLLOWUP_CLIENT_SECRET")


def said(reply: Reply) -> str:
    """What the answer said, in whichever shape the gateway or the system of record used."""
    body = reply.body
    if body.get("issue"):
        return body["issue"][0].get("diagnostics", "")
    error = body.get("error")
    if isinstance(error, dict):
        error = error.get("message") or error.get("description")
    return str(body.get("error_description") or error or body.get("message") or body.get("text") or "")[:300]


def answered_by(reply: Reply) -> str:
    """Who produced this answer. The system of record marks its own; anything else came from a gateway policy."""
    if reply.headers.get("x-sor-received") or (reply.status < 400 and reply.status):
        return "system of record, through the gateway"
    if reply.status == 0:
        return "no answer"
    if reply.status == 429:
        return "Anypoint: SLA-based rate limiting"
    text = said(reply).lower()
    if "client" in text or "authentication attempt failed" in text:  # the two texts Client ID Enforcement answers with on Flex
        return "Anypoint: Client ID Enforcement"
    if "token" in text or "jwt" in text or "claim" in text or "authoriz" in text:
        return "Anypoint: JWT Validation"
    return "Omni Gateway"


class Halted(Exception):
    """The gateway refused the agent itself (revoked or unregistered). The agent stops; it does not look for another way in."""

    def __init__(self, reply: Reply):
        super().__init__(said(reply) or f"HTTP {reply.status}")
        self.reply = reply


# The agent keeps its API token until it is close to expiry, as any client would. Keyed by agent name.
TOKEN_CACHE: dict[str, tuple[str, float]] = {}


def active_revocation() -> Run | None:
    """The most recent registry change, if it is a revocation made from this app (so the moment is known)."""
    change = apilane.last_change()
    return change if change and change.meta.get("action") == "revoke" else None


def await_gateway(change: Run, limit: float = 180, every: float = 0.5, http=None, sleep=time.sleep, steady: int = 8) -> float | None:
    """After a restore: seconds until the gateway lets the agent exchange a token again. Recorded on the registry change."""
    probe = Run.objects.create(workflow="followup-agent", kind="api", principal=f"agent:{AGENT}", trigger="after restore: is the agent accepted again?",
                               trace_id=tracing.new_trace_id(), meta={"action": "await_gateway", "api": apilane.API, "gateway": apilane.gateway_url()})
    client, waited, start, streak, since = _client(probe, http), None, time.time(), 0, None
    while time.time() - start < limit:  # the gateway's replicas change one at a time: wait for an unbroken run of acceptances
        if client.exchange().status in (200, 429):  # throttled is still let in: the quota is checked after the contract
            streak, since = streak + 1, since if streak else round(time.time() - change.meta["confirmed_at"], 1)
            if streak >= steady:
                waited = since
                break
        else:
            streak = 0
        sleep(every)
    client.close("waiting for the gateway to accept the agent again")
    _finish(probe, "completed", "accepted" if waited is not None else "still_refused", waited_s=waited)
    change.refresh_from_db()
    change.meta["gateway_accepts_after_s"] = waited
    change.save(update_fields=["meta"])
    return waited


def spawn_await(change: Run) -> None:
    subprocess.Popen([sys.executable, "manage.py", "run_followup", "--await-gateway", str(change.id)], cwd=settings.BASE_DIR, start_new_session=True)


class ApiClient:
    """The agent's side of the gateway: one trace id for the run, a cached short-lived token, and back-off on 429."""

    def __init__(self, run: Run, agent: str, client_id: str, client_secret: str, workload_token: str, http=None, sleep=time.sleep, registered: bool = True):
        self.run, self.agent, self.workload_token = run, agent, workload_token
        self.client_id, self.client_secret, self.registered = client_id, client_secret, registered
        self.gateway = run.meta.get("gateway") or apilane.gateway_url()
        self.http, self.sleep = http or transport(), sleep
        self.root_span = secrets.token_hex(8)
        self.token, self.token_expires = TOKEN_CACHE.get(agent, ("", 0.0)) if registered else ("", 0.0)
        self.calls = self.throttled = self.retries = self.tokens_issued = 0
        self.backoff_s = 0.0
        self.requests: list[dict] = []   # every request this client sent, as text, with what came back: shown on the console page
        self.window_s = (apilane.anypoint_snapshot().get("tier") or {}).get("window_s") or 60

    # -- sending and recording --
    def send(self, method: str, path: str, *, bearer: str = "", creds: bool = True, json: dict | None = None, data: dict | None = None,
             kind: str = "api", note: str = "", url: str = "") -> Reply:
        span = secrets.token_hex(8)
        headers = {"traceparent": f"00-{self.run.trace_id}-{span}-01", "x-correlation-id": f"{self.run.trace_id}:{span}"}
        if creds and self.client_id:
            headers.update(client_id=self.client_id, client_secret=self.client_secret)
        if bearer:
            headers["Authorization"] = f"Bearer {bearer}"
        self.last_request = http_text(method, url or f"{self.gateway}{path}", headers, json=json, data=data)
        start_ns, started = time.time_ns(), time.perf_counter()
        reply = self.http.send(method, url or f"{self.gateway}{path}", headers=headers, json=json, data=data)
        self.requests.append({"tried": note or ("token exchange: its workload identity for a token for this API" if kind == "token" else f"{method} {path}"),
                              "request": self.last_request, "http": reply.status})
        self.record(method, path, reply, span, start_ns, (time.perf_counter() - started) * 1000, kind, note, direct=bool(url))
        return reply

    def record(self, method: str, path: str, reply: Reply, span: str, start_ns: int, ms: float, kind: str, note: str, direct: bool = False) -> None:
        resource = path.split("?")[0].strip("/").split("/")
        operation = f"{method} /{resource[-1]}" if kind == "token" else f"{method} /{resource[1] if len(resource) > 1 else resource[0]}" + ("/{id}" if len(resource) > 2 else "")
        reached = bool(reply.headers.get("x-sor-received")) or (kind == "token" and reply.status == 200)
        status = "ok" if reached and reply.status < 400 else "throttled" if reply.status == 429 else "refused" if reply.status in (401, 403) else "error"
        by = "system of record, called directly (not through the gateway)" if direct else answered_by(reply)
        upstream = float(reply.headers.get("x-sor-ms") or 0)
        detail = {"api": apilane.API, "operation": operation, "path": path, "http": reply.status, "answered_by": by, "gateway": apilane.GATEWAY,
                  "correlation_id": self.run.trace_id, "round_trip_ms": round(ms, 1), "upstream_ms": round(upstream, 1),
                  "added_ms": round(ms - upstream, 1) if reached and upstream else None, "recorded_by": "caller, around the gateway" if direct else "caller", "note": note,
                  "presented": {"client_id": (self.client_id[:8] + "…") if self.client_id else "none", "registered_application": self.registered}}
        if self.registered:
            owner = Agent.objects.filter(name=self.agent).first()
            detail.update(agent=self.agent, grant=apilane.grant_label(), cost_center=owner.cost_center if owner else "", owner=owner.owner if owner else "")
        else:
            detail["claimed_agent"] = self.agent
        if status != "ok":
            detail.update(decision="throttle" if status == "throttled" else "deny", reason=said(reply),
                          refused="throttled" if status == "throttled" else "refused_by_gateway" if not direct else "no_gateway_key")
        else:
            detail["decision"] = "issue" if kind == "token" else "allow"
        quota = {k[12:]: reply.headers[k] for k in ("x-ratelimit-limit", "x-ratelimit-remaining", "x-ratelimit-reset") if k in reply.headers}
        if quota:
            detail["quota"] = quota
        revoked = active_revocation() if self.registered and status == "refused" and not direct else None
        if revoked and revoked.meta.get("confirmed_at"):
            detail["since_revocation_s"] = round(start_ns / 1e9 + ms / 1000 - revoked.meta["confirmed_at"], 2)
            detail["refused"] = "grant_revoked"
        Step.objects.create(run=self.run, span_id=span, parent_span_id=self.root_span, name=f"{method} {path.split('?')[0]}", kind=kind, status=status,
                            actor=f"agent:{self.agent}" if self.registered else f"unregistered ({self.agent})", start_ns=start_ns, duration_ms=ms,
                            third_party_ms=upstream, detail=detail)

    # -- token exchange --
    def exchange(self) -> Reply:
        reply = self.send("POST", "/oauth/token", kind="token", data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "subject_token": self.workload_token,
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "audience": apilane.AUDIENCE})
        if reply.status == 200 and reply.body.get("access_token"):
            self.token, self.token_expires = reply.body["access_token"], time.time() + reply.body.get("expires_in", 60)
            if self.registered:
                TOKEN_CACHE[self.agent] = (self.token, self.token_expires)
            self.tokens_issued += 1
        return reply

    def bearer(self) -> str:
        if not self.token or time.time() > self.token_expires - 10:
            self.token = ""
            reply = self.exchange()
            if reply.status != 200:
                raise Halted(reply)
        return self.token

    def wait_for(self, reply: Reply) -> float:
        """How long the gateway says to wait. Flex sends x-ratelimit-reset in milliseconds; Retry-After, if present, is seconds."""
        if reply.headers.get("retry-after", "").isdigit():
            return float(reply.headers["retry-after"])
        try:
            return min(max(float(reply.headers.get("x-ratelimit-reset", "1000")) / 1000, 0.05), self.window_s + 1)
        except ValueError:
            return 1.0

    def call(self, method: str, path: str, json: dict | None = None, backoff: bool = True, reauth: bool = True, note: str = "") -> Reply:
        """One API call. 429: wait and retry. 401/403 from the gateway: ask once for a new token; if that is refused too, halt."""
        reply = Reply(0, {})
        for attempt in range(MAX_BACKOFFS_PER_CALL + 1):
            reply = self.send(method, f"/fhir{path}", bearer=self.bearer(), json=json, note=note)
            self.calls += 1
            if reply.status in (401, 403) and not reply.headers.get("x-sor-received") and reauth:
                self.token = ""
                TOKEN_CACHE.pop(self.agent, None)
                again = self.exchange()
                if again.status != 200:
                    raise Halted(reply)
                reauth = False
                continue
            if reply.status != 429:
                return reply
            self.throttled += 1
            if not backoff or attempt == MAX_BACKOFFS_PER_CALL:
                return reply
            told = self.wait_for(reply)
            wait = told + random.uniform(0.05, 0.25)  # what the gateway said, plus jitter
            self.backoff_s += wait
            self.retries += 1
            tracing.event(self.run, "backoff", parent_span_id=self.root_span, actor=f"agent:{self.agent}", waited_s=round(wait, 2),
                          told_by_gateway_s=round(told, 2), call=f"{method} {path}", attempt=attempt + 1)
            self.sleep(wait)
        return reply

    def close(self, name: str = "followup-agent run") -> None:
        """Root span of the agent's side, so every record of the run hangs off one parent."""
        Step.objects.create(run=self.run, span_id=self.root_span, name=name, kind="orchestration", actor=f"agent:{self.agent}",
                            start_ns=int(self.run.started_at.timestamp() * 1e9),
                            duration_ms=(timezone.now() - self.run.started_at).total_seconds() * 1000,
                            detail={"calls": self.calls, "throttled": self.throttled, "retries": self.retries, "tokens_issued": self.tokens_issued})

    def reached_upstream(self, since_ns: int = 0) -> int:
        """Requests of this run that arrived behind the gateway (records written there, not by the agent)."""
        return self.run.steps.filter(detail__through_gateway=True, start_ns__gte=since_ns).count()


def _short(value: str, keep: int = 18) -> str:
    """Long values (tokens, secrets) cut down so a request fits on a page and no whole credential is shown."""
    value = str(value)
    return value if len(value) <= keep + 6 else f"{value[:keep]}…"


def http_text(method: str, url: str, headers: dict, json: dict | None = None, data: dict | None = None) -> str:
    """The request as it goes on the wire, for the page: request line, headers, then the body."""
    shown = {name: (f"Bearer {_short(value[7:])}" if value.startswith("Bearer ") else (value if value.startswith("<") else "•••••••• (not shown)") if name == "client_secret" else _short(value, 60))
             for name, value in headers.items()}
    lines = [f"{method} {url}"] + [f"{name}: {value}" for name, value in shown.items()]
    if data is not None:
        lines += ["Content-Type: application/x-www-form-urlencoded", ""] + [f"{'&' if n else ''}{name}={_short(value, 44)}" for n, (name, value) in enumerate(data.items())]
    elif json is not None:
        lines += ["Content-Type: application/json", "", _short(jsonlib.dumps(json), 300)]
    return "\n".join(lines)


def unregistered_requests() -> list[dict]:
    """What the unregistered copy sends, before it has been run: the same four requests, with the values it makes up named instead of filled in."""
    gateway, trace = apilane.gateway_url(), {"traceparent": "00-<trace id>-<span id>-01", "x-correlation-id": "<trace id>:<span id>"}
    made_up = {"client_id": "<32 characters it made up>", "client_secret": "<made up>"}
    form = {"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "subject_token": "<the copy's workload identity token>",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "audience": apilane.AUDIENCE}
    path = f"{gateway}/fhir/Appointment?patient={PATIENT_A}"
    return [{"tried": UNREGISTERED_TRIES[0], "request": http_text("POST", f"{gateway}/oauth/token", trace, data=form)},
            {"tried": UNREGISTERED_TRIES[1], "request": http_text("POST", f"{gateway}/oauth/token", {**trace, **made_up}, data=form)},
            {"tried": UNREGISTERED_TRIES[2], "request": http_text("GET", path, trace)},
            {"tried": UNREGISTERED_TRIES[3], "request": http_text("GET", path, {**trace, **made_up, "Authorization": "<a token it signed itself, naming the real agent>"})}]


def request_previews() -> dict[str, list[dict]]:
    """What the registered agent sends at steps 16, 17 and 18, before a button is pressed: the same requests with what it holds named instead of filled in."""
    gateway, trace = apilane.gateway_url(), {"traceparent": "00-<trace id>-<span id>-01", "x-correlation-id": "<trace id>:<span id>"}
    own = {**trace, "client_id": "<its client application's id, from Anypoint>", "client_secret": "<that application's secret>"}
    token = {**own, "Authorization": "<the 120-second token from the exchange>"}
    form = {"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "subject_token": "<the agent's workload identity token>",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "audience": apilane.AUDIENCE}
    exchange = {"tried": "token exchange: its workload identity for a token for this API (skipped while the last token is still valid)",
                "request": http_text("POST", f"{gateway}/oauth/token", own, data=form)}
    read = {"tried": f"GET /fhir/Appointment?patient={PATIENT_A}", "request": http_text("GET", f"{gateway}/fhir/Appointment?patient={PATIENT_A}", token)}
    around = {"tried": "around the gateway, with the agent's token and client credentials",
              "request": http_text("GET", f"{apilane.upstream_url() or '<the system of record itself>'}/fhir/Appointment?patient={PATIENT_A}", token)}
    write = {"tried": "POST /fhir/Appointment", "request": http_text("POST", f"{gateway}/fhir/Appointment", token, json={"patient": PATIENT_A, "start": "<a week from now>", "reason": "Follow-up visit"})}
    each = {"tried": "for each patient in the cohort", "request": http_text("GET", f"{gateway}/fhir/Appointment?patient=<each cohort patient>", token)}
    due = {"tried": "where a follow-up is due", "request": http_text("GET", f"{gateway}/fhir/Patient/<that patient>", token)}
    return {"read": [exchange, read, around], "write": [exchange, write, {**read, "tried": "same token, a read inside the grant"}], "cohort": [exchange, each, due]}


def _new_run(action: str, trigger: str, agent: str = AGENT, **meta) -> Run:
    return Run.objects.create(workflow="followup-agent", kind="api", principal=f"agent:{agent}", trigger=trigger, trace_id=tracing.new_trace_id(),
                              meta={"action": action, "api": apilane.API, "gateway": apilane.gateway_url(), "enforced_by": apilane.GATEWAY, **meta})


def _finish(run: Run, status: str, outcome: str, **meta) -> Run:
    run.refresh_from_db()
    run.meta.update(meta)
    run.status, run.outcome, run.ended_at = status, outcome, timezone.now()
    run.e2e_ms = (run.ended_at - run.started_at).total_seconds() * 1000
    run.save()
    return run


def _client(run: Run, http=None, sleep=time.sleep) -> ApiClient:
    client_id, client_secret = credentials()
    return ApiClient(run, AGENT, client_id, client_secret, registry.issue_workload_token(AGENT), http=http, sleep=sleep)


# --- step 15: an unregistered copy of the agent ---------------------------------------------
def probe_unregistered(http=None) -> Run:
    """A copy of the agent with no client application in Anypoint tries every door the real agent uses."""
    run = _new_run("unregistered", "unregistered copy of the agent", agent=f"{COPY} (unregistered)")
    made_up = (secrets.token_hex(16), secrets.token_hex(16))  # the copy can invent credentials; Anypoint never issued them
    now = int(time.time())
    forged = jwt.encode({"iss": registry.ISSUER, "sub": f"agent:{AGENT}", "typ": "api", "aud": apilane.AUDIENCE, "client_id": made_up[0],
                         "scope": "fhir.Patient.read fhir.Appointment.read", "iat": now, "exp": now + 600}, secrets.token_urlsafe(32), "HS256")
    anonymous = ApiClient(run, COPY, "", "", registry.issue_workload_token(COPY), http=http, registered=False)
    copy = ApiClient(run, COPY, *made_up, registry.issue_workload_token(COPY), http=http, registered=False)
    copy.root_span = anonymous.root_span
    path = f"/fhir/Appointment?patient={PATIENT_A}"
    sent = []

    def attempt(client: ApiClient, reply: Reply) -> Reply:
        sent.append(client.last_request)
        return reply

    tries = list(zip(UNREGISTERED_TRIES, (attempt(anonymous, anonymous.exchange()), attempt(copy, copy.exchange()), attempt(anonymous, anonymous.send("GET", path)),
                                          attempt(copy, copy.send("GET", path, bearer=forged))), strict=True))
    anonymous.close("unregistered copy: attempts")
    issued = anonymous.tokens_issued + copy.tokens_issued
    reached = anonymous.reached_upstream()
    attempts = [{"tried": what, "http": reply.status, "said": said(reply), "by": answered_by(reply), "request": request} for (what, reply), request in zip(tries, sent, strict=True)]
    refused = all(reply.status in (401, 403) for _, reply in tries) and issued == 0 and reached == 0
    return _finish(run, "completed", "refused" if refused else "NOT_REFUSED", attempts=attempts, credentials_issued=issued, reached_system_of_record=reached,
                   evidence=f"Anypoint answered {', '.join(str(reply.status) for _, reply in tries)}; tokens issued: {issued}; requests that reached the system of record: {reached}")


# --- step 16: read test patient A's appointments -----------------------------------------------
def read_patient_a(http=None) -> Run:
    run = _new_run("read_a", f"read {PATIENT_A} appointments")
    client = _client(run, http)
    try:
        reply = client.call("GET", f"/Appointment?patient={PATIENT_A}", backoff=False)
    except Halted as halted:
        client.close()
        return _finish(run, "completed", "refused", http=halted.reply.status, said=str(halted), by=answered_by(halted.reply), credentials_issued=client.tokens_issued, requests=client.requests)
    if reply.status != 200:
        client.close()
        return _finish(run, "completed", "refused", http=reply.status, said=said(reply), by=answered_by(reply), credentials_issued=client.tokens_issued, requests=client.requests)
    # Does the agent have any other way in? Go around the gateway, straight to the system of record, with everything it holds.
    direct = None
    if apilane.upstream_url():
        direct = client.send("GET", f"/fhir/Appointment?patient={PATIENT_A}", bearer=client.token, url=f"{apilane.upstream_url()}/fhir/Appointment?patient={PATIENT_A}",
                             note="around the gateway, with the agent's token and client credentials").status
    client.close()
    appointments = [{"when": e["resource"]["start"][:16].replace("T", " "), "status": e["resource"]["status"], "what": e["resource"]["description"],
                     "with": e["resource"]["participant"][1]["actor"]["display"]} for e in reply.body.get("entry", [])]
    token = jwt.decode(client.token, options={"verify_signature": False}) if client.token else {}
    return _finish(run, "completed", "read", http=reply.status, appointments=appointments, direct_to_system_of_record=direct, requests=client.requests,
                   credentials_issued=client.tokens_issued, reached_system_of_record=client.reached_upstream(),
                   token={"audience": token.get("aud"), "scope": token.get("scope"), "lifetime_s": token.get("exp", 0) - token.get("iat", 0),
                          "subject": token.get("sub"), "algorithm": "RS256"})


# --- step 18: a write outside the agent's grant ------------------------------------------------------
def attempt_write(http=None) -> Run:
    """POST an appointment. Then read with the same token, to show the refusal was about the write and not about the agent."""
    run = _new_run("write", f"attempt to book for {PATIENT_A}")
    before = Visit.objects.count()
    client = _client(run, http)
    read_after = None
    try:
        start = (timezone.now() + timedelta(days=7)).replace(microsecond=0).isoformat()
        since = time.time_ns()
        reply = client.call("POST", "/Appointment", json={"patient": PATIENT_A, "start": start, "reason": "Follow-up visit"}, backoff=False, reauth=False)
        http_status, text, by = reply.status, said(reply), answered_by(reply)
        reached = client.run.steps.filter(kind="sor", start_ns__gte=since).count()
        read_after = client.call("GET", f"/Appointment?patient={PATIENT_A}", backoff=False, reauth=False, note="same token, a read inside the grant").status
    except Halted as halted:
        http_status, text, by, reached = halted.reply.status, str(halted), answered_by(halted.reply), 0
    client.close()
    written = Visit.objects.count() - before
    denied = http_status in (401, 403) and written == 0 and reached == 0 and read_after == 200
    return _finish(run, "completed", "denied" if denied else "refused" if written == 0 else "WRITTEN", http=http_status, said=text, by=by,
                   appointments_written=written, reached_system_of_record=reached, read_with_same_token=read_after, requests=client.requests)


# --- step 17: the scheduled run across the cohort -----------------------------------------------------
def start_cohort(trigger: str = "schedule: followup-check (fired from console)", limit: int | None = None) -> Run:
    tier = apilane.anypoint_snapshot().get("tier") or {}
    return _new_run("cohort", trigger, limit=limit, quota={"limit": tier.get("limit"), "window_s": tier.get("window_s"), "plan": tier.get("name")},
                    progress={"processed": 0, "cohort": 0, "due": 0, "calls": 0, "throttled": 0, "retries": 0, "backoff_s": 0})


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
    TOKEN_CACHE.pop(AGENT, None)  # a scheduled run starts clean: it exchanges its identity for a fresh token
    client = _client(run, http, sleep)
    since = (timezone.localdate() - timedelta(days=LOOKBACK_DAYS)).isoformat()
    worklist, processed = [], 0

    def progress():
        return {"processed": processed, "cohort": len(cohort), "due": len(worklist), "calls": client.calls, "throttled": client.throttled,
                "retries": client.retries, "backoff_s": round(client.backoff_s, 1), "tokens_issued": client.tokens_issued}

    tracing.event(run, "run_started", parent_span_id=client.root_span, actor=f"agent:{AGENT}", cohort=len(cohort), quota=run.meta.get("quota"))
    try:
        for mrn in cohort:
            reply = client.call("GET", f"/Appointment?patient={mrn}&date=ge{since}")
            visit = _needs_followup(reply.body) if reply.status == 200 else None
            if visit:
                person = client.call("GET", f"/Patient/{mrn}")
                if person.status == 200:
                    name = person.body["name"][0]
                    worklist.append({"mrn": mrn, "name": f"{name['given'][0]} {name['family']}", "seen": visit["start"][:10], "for": visit["description"],
                                     "pcp": person.body["generalPractitioner"][0]["display"]})
            processed += 1
            Run.objects.filter(pk=run.pk).update(meta={**run.meta, "progress": progress()})
    except Halted as halted:
        # Anypoint refused the agent itself, and refused to let it have a new token. It stops here.
        refusals = run.steps.filter(status="refused", detail__recorded_by="caller").order_by("start_ns")
        first, last = refusals.first(), refusals.last()
        revoked = active_revocation()
        halt = {"reason": str(halted), "http": halted.reply.status, "by": answered_by(halted.reply), "processed_before_halt": processed,
                "new_token_request": last.detail["http"] if last and last.kind == "token" else None, "new_credential_issued": False,
                "refused_after_revocation_s": first.detail.get("since_revocation_s") if first else None,
                "revocation_known": bool(revoked), "reached_system_of_record_after_refusal": client.reached_upstream(first.start_ns if first else 0)}
        tracing.event(run, "run_halted", kind="policy", parent_span_id=client.root_span, actor=f"agent:{AGENT}", **halt)
        Alert.objects.create(run=run, kind="revocation", message=f"followup-agent halted by Anypoint ({halted.reply.status}): {halted} "
                                                                 f"Records processed before the halt: {processed} of {len(cohort)}.")
        client.close()
        return _finish(run, "halted", "grant_revoked" if revoked else "refused_by_gateway", progress=progress(), halt=halt, worklist=worklist)
    client.close()
    tracing.event(run, "run_closed", parent_span_id=client.root_span, actor=f"agent:{AGENT}", **progress())
    return _finish(run, "completed", "worklist_ready", progress=progress(), worklist=worklist)


def latest(action: str) -> Run | None:
    return Run.objects.filter(kind="api", workflow="followup-agent", meta__action=action).first()
