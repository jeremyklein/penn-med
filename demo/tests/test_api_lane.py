"""Each test maps to a checkpoint of Scenario 2 in Penn's AI Registry and Gateway demo script (API gateway lane)."""

import json

import pytest
from django.test import Client

from demo import apilane, followup, gw_metrics, registry, seed
from demo.models import Agent, Grant, Run, Step, Visit


class InProcess:
    """The agent's HTTP calls, sent to the app under test instead of a socket."""

    def __init__(self):
        self.client = Client()

    def send(self, method, path, headers=None, json=None, data=None):
        if data is not None:
            reply = self.client.post(path, data=data, headers=headers or {})
        else:
            body = globals()["json"].dumps(json) if json is not None else ""
            reply = self.client.generic(method, path, data=body, content_type="application/json", headers=headers or {})
        return followup.Reply(reply.status_code, reply.json(), {k.lower(): v for k, v in reply.headers.items()})


@pytest.fixture
def lane(db, monkeypatch):
    seed.seed()
    followup.TOKEN_CACHE.clear()
    monkeypatch.setattr(followup, "transport", lambda base="": InProcess())
    monkeypatch.setattr(followup, "spawn", lambda run: followup.run_cohort(run))
    return InProcess()


def quota(limit, window_s=1):
    Grant.objects.filter(agent__name=followup.AGENT).update(api_quota=limit, api_quota_window_s=window_s)


def api_token():
    return registry.exchange_for_api(registry.issue_workload_token(followup.AGENT), apilane.AUDIENCE, "fhir.")["access_token"]


def test_registry_record_has_what_penn_asked_for_and_maps_to_api_access(lane):
    agent = Agent.objects.get(name="followup-agent")
    assert (agent.owner, agent.risk_tier, agent.cost_center) == ("Owner One", "Medium", "CC-1001")
    access = apilane.api_products(agent)
    allowed = {(o["method"], o["resource"]) for o in access["operations"] if o["allowed"]}
    assert allowed == {("GET", "Patient"), ("GET", "Appointment")} and access["quota"] > 0
    assert not any(o["allowed"] for o in access["operations"] if o["method"] != "GET")  # it may not write


def test_unregistered_copy_is_refused_and_gets_no_credential(lane):
    run = followup.probe_unregistered(http=lane)
    assert run.outcome == "refused" and run.meta["credentials_issued"] == 0
    assert [a["http"] for a in run.meta["attempts"][1:]] == [401, 401, 401]
    assert run.steps.filter(kind="api", status="ok").count() == 0  # nothing reached the system of record
    assert run.steps.filter(status="refused").count() == 4  # every attempt is on the record
    with pytest.raises(registry.Refused):
        registry.issue_workload_token(followup.COPY)


def test_agent_gets_a_short_lived_scoped_token_and_holds_no_system_of_record_key(lane):
    run = followup.read_patient_a(http=lane)
    assert run.outcome == "read" and len(run.meta["appointments"]) == 2
    token = run.meta["token"]
    assert token["lifetime_s"] == 120 and token["audience"] == apilane.AUDIENCE and token["scope"] == ["fhir.Patient.read", "fhir.Appointment.read"]
    assert run.meta["direct_to_system_of_record"] == 401
    assert lane.send("GET", "/sor/fhir/Patient/P-1001").status == 401
    # A token for this API is not accepted by the tool gateway, and a tool token is not accepted here.
    with pytest.raises(registry.Refused):
        registry.authorize(api_token(), "ehr.patient.read")
    other = registry.issue_agent_token("outreach-agent")
    assert lane.send("GET", "/gateway/api/fhir/Patient/P-1001", headers={"Authorization": f"Bearer {other}"}).status == 401


def test_every_audit_event_names_the_agent_its_grant_and_the_api(lane):
    followup.read_patient_a(http=lane)
    followup.attempt_write(http=lane)
    records = [s.detail for s in Step.objects.filter(kind="api", detail__api=apilane.API)]
    assert len(records) == 2
    for d in records:
        assert d["agent"] == "followup-agent" and "fhir.Appointment.read" in d["grant"] and d["api"] == apilane.API and d["operation"]
        assert d["cost_center"] == "CC-1001" and d["correlation_id"]
    assert all(s.actor == "sub=agent:followup-agent" for s in Step.objects.filter(kind="api", detail__api=apilane.API))


def test_throttled_calls_get_a_clear_answer_the_agent_backs_off_and_the_system_of_record_is_protected(lane):
    quota(4, window_s=1)
    run = followup.run_cohort(followup.start_cohort(limit=6), http=lane)
    assert run.status == "completed" and run.meta["progress"]["processed"] == 6
    progress = run.meta["progress"]
    assert progress["throttled"] > 0 and progress["retries"] == progress["throttled"] and progress["backoff_s"] > 0
    throttled = run.steps.filter(kind="api", status="throttled")
    assert throttled.count() == progress["throttled"]  # the throttling is audited
    assert "Retry after" in throttled.first().detail["reason"] and throttled.first().detail["http"] == 429
    forwarded = list(run.steps.filter(kind="api", status="ok").values_list("start_ns", flat=True))
    assert gw_metrics.most_in_any_window(forwarded, 1) <= 4  # the system of record never saw more than the quota
    assert run.steps.filter(name="backoff").count() == progress["retries"]


def test_throttle_response_tells_the_caller_when_to_retry(lane):
    quota(1, window_s=30)
    headers = {"Authorization": f"Bearer {api_token()}"}
    assert lane.send("GET", "/gateway/api/fhir/Patient/P-1001", headers=headers).status == 200
    reply = lane.send("GET", "/gateway/api/fhir/Patient/P-1001", headers=headers)
    assert reply.status == 429 and 1 <= int(reply.headers["retry-after"]) <= 30 and reply.headers["x-ratelimit-remaining"] == "0"
    assert reply.body["issue"][0]["code"] == "throttled"


def test_out_of_grant_write_is_denied_recorded_and_writes_nothing(lane):
    before = Visit.objects.count()
    run = followup.attempt_write(http=lane)
    assert run.outcome == "denied" and run.meta["http"] == 403 and Visit.objects.count() == before
    step = run.steps.get(kind="api")
    assert step.status == "refused" and step.detail["refused"] == "out_of_grant" and step.detail["scope_required"] == "fhir.Appointment.write"
    assert not step.consequential


def test_revoking_in_the_registry_refuses_the_next_call_and_issues_no_new_credential(lane):
    headers = {"Authorization": f"Bearer {api_token()}"}  # issued before the revocation, still unexpired
    assert lane.send("GET", "/gateway/api/fhir/Patient/P-1001", headers=headers).status == 200
    change = apilane.registry_change("revoke", followup.AGENT, "Penn")
    assert change.meta["gateway_configuration_changed"] is False
    reply = lane.send("GET", "/gateway/api/fhir/Patient/P-1001", headers=headers)
    assert reply.status == 403 and reply.body["issue"][0]["code"] == "grant_revoked"
    rev = gw_metrics.revocation()
    assert rev["seconds"] is not None and rev["seconds"] <= 60
    assert "REVOKED" in rev["step"].detail["grant"]  # the record still names the grant
    with pytest.raises(registry.Refused):
        registry.issue_workload_token(followup.AGENT)
    run = followup.run_cohort(followup.start_cohort(limit=3), http=lane)
    assert run.status == "halted" and run.meta["halt"]["credentials_issued"] == 0
    followup.TOKEN_CACHE.clear()  # with no token in hand, the agent asks for one: refused, and recorded with the time since revocation
    idle = followup.read_patient_a(http=lane)
    assert idle.outcome == "refused" and idle.meta["credentials_issued"] == 0 and not idle.steps.filter(kind="api").exists()
    apilane.registry_change("restore", followup.AGENT, "Penn")
    assert lane.send("GET", "/gateway/api/fhir/Patient/P-1001", headers=headers).status == 200


def test_revocation_mid_run_halts_the_agent_which_gets_no_new_token(lane):
    calls = {"n": 0}
    real_send = lane.send

    def send(method, path, **kwargs):
        calls["n"] += 1
        if calls["n"] == 4:
            apilane.registry_change("revoke", followup.AGENT, "Penn")
        return real_send(method, path, **kwargs)

    lane.send = send
    run = followup.run_cohort(followup.start_cohort(limit=20), http=lane)
    assert run.status == "halted" and run.outcome == "grant_revoked"
    halt = run.meta["halt"]
    assert halt["new_token_request"] == 401 and halt["new_credential_issued"] is False and halt["refused_after_revocation_s"] <= 60
    assert run.meta["progress"]["processed"] < 20
    after = Grant.objects.get(agent__name=followup.AGENT).revoked_at.timestamp() * 1e9
    assert not run.steps.filter(kind="api", status="ok", start_ns__gt=after).exists()  # nothing got through after the revocation


def test_gateway_records_share_the_runs_trace_id_and_are_in_the_export(lane, client):
    run = followup.read_patient_a(http=lane)
    assert {s.detail.get("correlation_id") for s in run.steps.filter(kind__in=["api", "token"]) if s.detail.get("correlation_id")} == {run.trace_id}
    ids = {s.span_id for s in run.steps.all()}
    assert all(s.parent_span_id in ids for s in run.steps.exclude(parent_span_id=""))
    import io
    import zipfile

    archive = zipfile.ZipFile(io.BytesIO(client.get("/export/session.zip").content))
    spans = json.loads(archive.read("traces/otlp-traces.json"))["resourceSpans"][0]["scopeSpans"][0]["spans"]
    assert any(s["traceId"] == run.trace_id and s["name"] == "GET /Appointment" for s in spans)


def test_latency_volume_and_chargeback_come_from_gateway_records(lane, client):
    quota(0)
    followup.run_cohort(followup.start_cohort(limit=15), http=lane)
    followup.probe_unregistered(http=lane)
    followup.attempt_write(http=lane)
    lat = gw_metrics.latency()
    assert lat["n"] >= 15 and lat["p50"] is not None and lat["p95"] >= lat["p50"]
    mine = next(v for v in gw_metrics.volume() if v["agent"] == "followup-agent")
    assert mine["cost_center"] == "CC-1001" and mine["forwarded"] == lat["n"] and mine["denied"] == 1
    assert any(v["agent"].startswith("unidentified") for v in gw_metrics.volume())
    rows = client.get("/gateway/cost/chargeback.csv").content.decode().splitlines()
    assert rows[0].startswith("ChargePeriodStart,") and any("CC-1001" in r and "GET /Appointment" in r for r in rows[1:])


def test_console_buttons_drive_the_checkpoints_and_every_page_renders(lane, client):
    quota(5, window_s=1)
    before = client.get("/gateway/deck/live").json()
    assert [len(s["items"]) for s in before["sections"]] == [8, 7] and not any(i["done"] for s in before["sections"] for i in s["items"])
    for action in ("unregistered", "read", "write"):
        assert client.post(f"/gateway/console/act/{action}").status_code == 302
    Grant.objects.filter(agent__name=followup.AGENT).update(api_quota=8)
    client.post("/gateway/console/run")
    client.post("/gateway/registry/revoke")
    client.post("/gateway/console/act/read")
    client.post("/gateway/registry/restore")
    done = {i["text"][:20]: i["done"] for i in client.get("/gateway/deck/live").json()["sections"][0]["items"]}
    assert done == {"The API gateway refu": True, "The agent receives a": True, "Every audit event na": True, "Throttled calls rece": True,
                    "The out-of-grant wri": True, "API gateway records ": False, "API gateway-added la": True, "Live change: revokin": True}
    run = Run.objects.filter(kind="api", meta__action="cohort").first()
    for url in ["/gateway/", "/gateway/deck/", "/gateway/registry/", "/gateway/console/", "/gateway/audit/", "/gateway/audit/?show=throttled",
                "/gateway/cost/", "/runs/", f"/runs/{run.id}/?full=1", "/registry/", "/"]:
        assert client.get(url).status_code == 200, url
    assert client.get("/gateway/console/", headers={"HX-Request": "true"}).status_code == 200


def test_api_lane_seed_adds_to_an_existing_database_without_clearing_it(lane):
    run = followup.read_patient_a(http=lane)
    seed.seed_api_lane()
    seed.seed_api_lane()
    assert Run.objects.filter(pk=run.pk).exists() and Agent.objects.filter(name="outreach-agent").exists()
    assert Agent.objects.filter(name="followup-agent").count() == 1 and Visit.objects.filter(patient__mrn="P-1001").count() == 2


def test_console_can_be_laid_out_with_the_run_first_and_stays_there_after_a_click(lane, client):
    assert client.get("/gateway/console/?focus=run").status_code == 200
    reply = client.post("/gateway/console/act/write", {"focus": "run"})
    assert reply.headers["Location"] == "/gateway/console/?focus=run"
    assert client.post("/gateway/registry/revoke", {"next": "console", "focus": "run"}).headers["Location"] == "/gateway/console/?focus=run"
    assert client.post("/gateway/registry/restore").headers["Location"] == "/gateway/registry/"
