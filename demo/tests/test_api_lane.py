"""Each test maps to a checkpoint of Scenario 2 in Penn Medicine's AI Registry and Gateway demo script (API gateway lane).

The gateway in these tests is demo/tests/fake_flex.py, which behaves as Omni Gateway is documented to.
The agent, the token issuer and the system of record are the real code.
"""

import json

import httpx
import jwt
import pytest
from django.test import Client

from demo import apigw_setup, apilane, apimanager, followup, gw_metrics, registry, seed
from demo.models import Agent, Grant, Run, Step, Visit
from demo.tests.fake_flex import GATEWAY, UPSTREAM, FakeFlex

CLIENT = ("3f9a1c5e7b2d4f60a1b2c3d4e5f60718", "s3cr3t-issued-by-anypoint")


@pytest.fixture
def lane(db, monkeypatch):
    seed.seed()
    followup.TOKEN_CACHE.clear()
    flex = FakeFlex(*CLIENT)
    monkeypatch.setenv("FOLLOWUP_CLIENT_ID", CLIENT[0])
    monkeypatch.setenv("FOLLOWUP_CLIENT_SECRET", CLIENT[1])
    monkeypatch.setenv("SOR_API_GATEWAY_URL", GATEWAY)
    monkeypatch.setenv("SOR_UPSTREAM_URL", UPSTREAM)
    apilane.SNAPSHOT_FILE.write_text(json.dumps({"tier": {"id": 9, "name": "followup-low", "limit": flex.limit, "window_s": flex.window_s},
                                                 "contract": {"id": 77, "status": "APPROVED"}, "instance": {"id": 4242, "asset": apilane.ASSET_ID}}))
    monkeypatch.setattr(followup, "transport", lambda: flex)
    monkeypatch.setattr(followup, "spawn", lambda run: followup.run_cohort(run))
    monkeypatch.setattr(followup, "spawn_await", lambda change: followup.await_gateway(change, limit=2, every=0.01))
    monkeypatch.setattr(apimanager, "set_agent_contract", flex.set_contract)
    return flex


def test_registry_record_has_what_penn_asked_for_and_maps_to_api_access(lane):
    agent = Agent.objects.get(name="followup-agent")
    assert (agent.owner, agent.risk_tier, agent.cost_center) == ("Owner One", "Medium", "CC-1001")
    access = apilane.api_access(agent)
    allowed = {(o["method"], o["resource"]) for o in access["operations"] if o["allowed"]}
    assert allowed == {("GET", "Patient"), ("GET", "Appointment")}  # it may not write
    assert access["tier"]["limit"] == lane.limit and access["contract"]["status"] == "APPROVED" and access["configured"]


def test_unregistered_copy_is_refused_by_the_gateway_and_gets_no_token(lane):
    run = followup.probe_unregistered()
    assert run.outcome == "refused" and run.meta["credentials_issued"] == 0 and run.meta["reached_system_of_record"] == 0
    assert [a["http"] for a in run.meta["attempts"]] == [401, 401, 401, 401]
    assert all("Client ID Enforcement" in a["by"] for a in run.meta["attempts"])
    assert run.steps.filter(status="refused", detail__recorded_by="caller").count() == 4  # every attempt is on the record
    assert not run.steps.filter(detail__through_gateway=True).exists()  # nothing arrived behind the gateway


def test_agent_gets_a_short_lived_scoped_token_and_cannot_go_around_the_gateway(lane):
    run = followup.read_patient_a()
    assert run.outcome == "read" and len(run.meta["appointments"]) == 2
    token = run.meta["token"]
    assert token["lifetime_s"] == 120 and token["audience"] == apilane.AUDIENCE and token["scope"] == "fhir.Patient.read fhir.Appointment.read"
    assert run.meta["direct_to_system_of_record"] == 401  # around the gateway, with everything the agent holds
    issued = run.steps.get(kind="token", detail__through_gateway=True)
    assert issued.detail["credential_issued"] and issued.detail["agent"] == "followup-agent"
    # the gateway can verify the token but could not have minted it: it is signed with a key only the issuer holds
    claims = jwt.decode(followup.TOKEN_CACHE["followup-agent"][0], apilane.public_key_pem(), algorithms=["RS256"], audience=apilane.AUDIENCE)
    assert claims["sub"] == "agent:followup-agent" and claims[apilane.WRITE_CLAIM] == "false" and claims["client_id"] == CLIENT[0]


def test_token_issuer_and_system_of_record_refuse_anything_not_from_the_gateway(lane):
    client = Client()
    form = {"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "audience": apilane.AUDIENCE,
            "subject_token": registry.issue_workload_token("followup-agent")}
    assert client.post("/sor/oauth/token", data=form, headers={"client_id": CLIENT[0], "client_secret": CLIENT[1]}).status_code == 401
    assert client.get("/sor/fhir/Patient/P-1001", headers={"client_id": CLIENT[0]}).status_code == 401
    assert client.get("/sor/fhir/Patient/P-1001", headers={apilane.KEY_HEADER: "guess"}).status_code == 401
    assert not Step.objects.filter(detail__through_gateway=True).exists()


def test_token_issuer_binds_the_workload_identity_to_the_registered_client(lane):
    form = {"grant_type": "urn:ietf:params:oauth:grant-type:token-exchange", "audience": apilane.AUDIENCE,
            "subject_token": registry.issue_workload_token("some-other-workload")}
    reply = lane.send("POST", f"{GATEWAY}/oauth/token", headers={"client_id": CLIENT[0], "client_secret": CLIENT[1]}, data=form)
    assert reply.status == 400 and reply.body["error"] == "invalid_grant" and "access_token" not in reply.body
    refused = Step.objects.get(kind="token", status="refused")
    assert refused.detail["credential_issued"] is False


def test_every_record_names_the_agent_its_grant_and_the_api_called(lane):
    followup.read_patient_a()
    followup.attempt_write()
    for step in gw_metrics.gateway_steps().filter(detail__agent="followup-agent"):
        d = step.detail
        assert d["agent"] == "followup-agent" and "contract #77" in d["grant"] and "followup-low" in d["grant"]
        assert d["api"] == apilane.API and d["operation"].split()[0] in ("GET", "POST") and d["cost_center"] == "CC-1001" and d["answered_by"]
    item = gw_metrics.checklist()[0]["items"][2]
    assert item["done"], item


def test_out_of_grant_write_is_denied_at_the_gateway_and_nothing_is_written(lane):
    before = Visit.objects.count()
    run = followup.attempt_write()
    assert run.outcome == "denied" and run.meta["http"] == 401 and "JWT Validation" in run.meta["by"]
    assert run.meta["reached_system_of_record"] == 0 and run.meta["appointments_written"] == 0 and Visit.objects.count() == before
    assert run.meta["read_with_same_token"] == 200  # the agent and its token are fine; the write is what was refused
    assert run.steps.filter(kind="api", status="refused", name="POST /fhir/Appointment").count() == 1


def test_the_write_rule_is_about_the_grant_not_the_method(lane):
    """A token minted for a grant that includes write access passes the same gateway rule."""
    grant = Grant.objects.get(agent__name="followup-agent")
    grant.scopes = [*grant.scopes, "fhir.Appointment.write"]
    grant.save()
    run = followup.attempt_write()
    assert run.meta["http"] == 201 and run.meta["appointments_written"] == 1 and run.outcome == "WRITTEN"


def test_throttled_calls_get_a_clear_answer_the_agent_backs_off_and_the_system_of_record_is_protected(lane):
    visits = Visit.objects.count()
    run = followup.run_cohort(followup.start_cohort(limit=12))
    progress = run.meta["progress"]
    assert run.status == "completed" and progress["processed"] == 12
    assert progress["throttled"] > 0 and progress["retries"] == progress["throttled"] and progress["backoff_s"] > 0
    throttled = run.steps.filter(kind="api", status="throttled")
    assert throttled.count() == progress["throttled"]
    assert throttled.first().detail["quota"]["remaining"] == "0" and "Quota exceeded" in throttled.first().detail["reason"]
    th = gw_metrics.throttling()
    assert th["most_in_window"] <= lane.limit and th["forwarded"] == run.steps.filter(kind="sor").count()
    assert gw_metrics.checklist()[0]["items"][3]["done"]
    assert all(row["mrn"].startswith("C-") for row in run.meta["worklist"]) and Visit.objects.count() == visits  # read only


def test_correlation_id_joins_caller_records_and_records_behind_the_gateway(lane):
    run = followup.read_patient_a()
    call = run.steps.get(kind="api", status="ok")
    arrived = run.steps.get(kind="sor")
    assert arrived.parent_span_id == call.span_id and call.detail["correlation_id"] == run.trace_id
    assert call.detail["added_ms"] is not None and call.detail["upstream_ms"] > 0


def revoke_after(lane, calls: int):
    """Penn Medicine revokes the contract in Anypoint while the run is in flight."""
    original, state = lane.send, {"n": 0, "change": None}

    def send(method, url, **kwargs):
        state["n"] += 1
        if state["n"] == calls:
            state["change"] = apilane.registry_change("revoke", "Penn Medicine operator (test)")
        return original(method, url, **kwargs)

    lane.send = send
    return state


def test_live_change_revoking_the_contract_refuses_the_next_call_and_issues_no_new_token(lane):
    lane.limit = 1000
    state = revoke_after(lane, 6)
    run = followup.run_cohort(followup.start_cohort(limit=20))
    assert run.status == "halted" and run.outcome == "grant_revoked"
    halt = run.meta["halt"]
    assert halt["http"] == 401 and halt["new_token_request"] == 401 and halt["new_credential_issued"] is False
    assert 0 <= halt["refused_after_revocation_s"] < 60 and halt["reached_system_of_record_after_refusal"] == 0
    assert 0 < halt["processed_before_halt"] < 20
    rev = gw_metrics.revocation()
    assert rev["seconds"] == halt["refused_after_revocation_s"] and rev["arrived_after_refusal"] == 0 and rev["revoked_now"]
    assert state["change"].meta["gateway_policy_changes"] == 0 and state["change"].meta["where"] == "Anypoint API Manager"
    live = gw_metrics.checklist()[0]["items"][7]
    assert live["done"], live
    # the held token had not expired: it was the contract, checked by the gateway on that call, that stopped it
    assert followup.TOKEN_CACHE.get("followup-agent") is None


def test_restore_is_made_in_anypoint_and_the_wait_for_the_gateway_is_measured(lane):
    apilane.registry_change("revoke", "Penn Medicine operator (test)")
    assert followup.read_patient_a().outcome == "refused"
    change = apilane.registry_change("restore", "Penn Medicine operator (test)")
    waited = followup.await_gateway(change, limit=2, every=0.01, steady=2)  # more would use up the fake quota
    assert waited is not None and Run.objects.get(pk=change.pk).meta["gateway_accepts_after_s"] == waited
    assert followup.read_patient_a().outcome == "read"
    assert gw_metrics.revocation()["revoked_now"] is False


def test_revocation_by_hand_in_api_manager_halts_the_run_without_claiming_a_time(lane):
    lane.limit = 1000
    lane.contract = "REVOKED"  # done in the API Manager console: this app never saw the moment
    run = followup.run_cohort(followup.start_cohort(limit=5))
    assert run.status == "halted" and run.outcome == "refused_by_gateway" and run.meta["halt"]["refused_after_revocation_s"] is None
    assert not gw_metrics.checklist()[0]["items"][7]["done"]


def test_latency_volume_and_chargeback_come_from_the_records(lane):
    followup.probe_unregistered()
    followup.run_cohort(followup.start_cohort(limit=14))
    lat = gw_metrics.latency()
    assert lat["n"] >= 14 and lat["p50"] is not None and lat["p95"] >= lat["p50"]
    volume = {v["agent"]: v for v in gw_metrics.volume()}
    mine = volume["followup-agent"]
    assert mine["cost_center"] == "CC-1001" and mine["forwarded"] == lat["n"] and mine["throttled"] > 0
    assert any(name.startswith("unregistered") for name in volume)
    rows = gw_metrics.chargeback_csv().splitlines()
    assert rows[0].startswith("ChargePeriodStart,ChargePeriodEnd,ChargeCategory") and len(rows) == 3
    assert all("CC-1001" in row and "followup-agent" in row for row in rows[1:])


def test_pages_render_and_buttons_drive_the_agent(lane, monkeypatch):
    started = []
    monkeypatch.setattr(followup, "spawn", started.append)  # the cohort run itself is covered above
    client = Client()
    for action in ("unregistered", "read", "write"):
        assert client.post(f"/gateway/console/act/{action}", {"focus": ""}).status_code == 302
    assert client.post("/gateway/console/run", {"focus": "run"}).url == "/gateway/console/?focus=run"
    for path in ("/gateway/", "/gateway/deck/", "/gateway/registry/", "/gateway/console/", "/gateway/console/?focus=run", "/gateway/audit/",
                 "/gateway/audit/?show=arrived", "/gateway/audit/?show=throttled", "/gateway/cost/"):
        response = client.get(path)
        assert response.status_code == 200, path
    assert b"Anypoint" in client.get("/gateway/registry/").content
    live = client.get("/gateway/deck/live").json()
    done = [item["done"] for item in live["sections"][0]["items"]]
    assert done == [True, True, True, False, True, False, False, False] and len(started) == 1  # no cohort run, no live change yet
    assert client.get("/gateway/cost/chargeback.csv")["Content-Type"] == "text/csv"


def test_console_revoke_needs_an_anypoint_sign_in_and_restore_waits_for_the_gateway(lane, monkeypatch):
    client = Client()
    assert client.post("/gateway/registry/revoke", {"next": "console", "focus": "run"}, follow=True).status_code == 200
    assert not Run.objects.filter(kind="registry").exists() and lane.contract == "APPROVED"  # no sign-in on this machine: nothing changed
    monkeypatch.setenv("ANYPOINT_USERNAME", "someone")
    monkeypatch.setenv("ANYPOINT_PASSWORD", "something")
    client.post("/gateway/registry/revoke", {"next": "console", "focus": "run"})
    assert lane.contract == "REVOKED" and Run.objects.filter(kind="registry", meta__action="revoke").count() == 1
    client.post("/gateway/registry/restore")
    assert lane.contract == "APPROVED" and Run.objects.filter(kind="registry", meta__action="restore").get().meta["gateway_accepts_after_s"] is not None


def test_pages_say_so_when_the_api_is_not_on_anypoint_yet(db, monkeypatch):
    seed.seed()
    client = Client()
    assert b"not on Anypoint yet" in client.get("/gateway/registry/").content
    called = []
    monkeypatch.setattr(followup, "read_patient_a", lambda: called.append(1))
    client.post("/gateway/console/act/read", {"focus": ""})
    assert not called and not Run.objects.filter(kind="api").exists()


def test_seeding_the_api_lane_leaves_the_orchestration_demo_alone(db):
    seed.seed()
    before = set(Agent.objects.exclude(name="followup-agent").values_list("name", "registered"))
    runs = Run.objects.count()
    seed.seed_api_lane()
    seed.seed_api_lane()
    assert set(Agent.objects.exclude(name="followup-agent").values_list("name", "registered")) == before
    assert Agent.objects.filter(name="followup-agent").count() == 1 and Run.objects.count() == runs


# --- the setup script, against a faked Anypoint ------------------------------------------------------
class FakeAnypoint:
    """Just enough of API Manager and Exchange to drive apigw_setup, and to see what it sent."""

    def __init__(self, allow_duplicate_policies: bool = True):
        self.allow_duplicate, self.calls = allow_duplicate_policies, []
        self.asset = False
        self.instances = {11: {"id": 11, "assetId": "outreach_agent", "technology": "flexGateway", "endpoint": {"proxyUri": "http://0.0.0.0:8081/outreach_agent"},
                               "deployment": {"type": "HY", "targetId": "gw-1", "targetName": "agent-network-shared-gw", "gatewayVersion": "1.15.0"}}}
        self.tiers, self.policies, self.apps, self.contracts, self.next_id = [], [], [], [], 100
        self.upstreams = {}

    def new_id(self) -> int:
        self.next_id += 1
        return self.next_id

    def handle(self, request: httpx.Request) -> httpx.Response:
        path, method = request.url.path, request.method
        body = json.loads(request.content) if request.headers.get("content-type", "").startswith("application/json") and request.content else {}
        self.calls.append((method, path))
        tail = path.split("/apis", 1)[1] if "/apimanager/" in path and "/apis" in path else None
        if path.endswith("/exchange/api/v2/assets/" + f"{apimanager.ORG}/{apilane.ASSET_ID}"):
            return httpx.Response(200 if self.asset else 404, json={})
        if "/assets/" in path and method == "POST":
            self.asset = True
            return httpx.Response(201, json={})
        if tail == "" and method == "GET":
            return httpx.Response(200, json={"assets": [{"assetId": i["assetId"], "apis": [{"id": i["id"], "technology": i["technology"], "assetVersion": "1.0.0", "productVersion": "v1"}]} for i in self.instances.values()]})
        if tail == "" and method == "POST":
            inst = {"id": self.new_id(), "assetId": body["spec"]["assetId"], "technology": body["technology"], "endpoint": body["endpoint"], "assetVersion": "1.0.0", "productVersion": "v1"}
            self.instances[inst["id"]] = inst
            self.upstreams[inst["id"]] = [{"id": f"up-{inst['id']}", "uri": body["endpoint"]["uri"], "label": None}]  # what the gateway forwards to
            return httpx.Response(201, json=inst)
        if "/proxies/xapi/" in path:
            api_id = int(path.split("/apis/")[1].split("/")[0])
            self.instances[api_id]["deployment"] = body
            return httpx.Response(201, json={})
        if tail is not None:
            parts = tail.strip("/").split("/")
            api_id = int(parts[0])
            if len(parts) == 1:
                if method == "PATCH":
                    self.instances[api_id].update(body)
                if method == "DELETE":
                    del self.instances[api_id]
                    return httpx.Response(204)
                return httpx.Response(200, json=self.instances[api_id])
            if parts[1] == "upstreams":
                if method == "PATCH":
                    next(u for u in self.upstreams[api_id] if u["id"] == parts[2]).update(body)
                    return httpx.Response(200, json={})
                return httpx.Response(200, json={"total": len(self.upstreams.get(api_id, [])), "upstreams": self.upstreams.get(api_id, [])})
            if parts[1] == "tiers":
                if method == "POST":
                    self.tiers.append({"id": self.new_id(), **body})
                    return httpx.Response(201, json=self.tiers[-1])
                if method == "PUT":
                    next(t for t in self.tiers if t["id"] == int(parts[2])).update(body)
                    return httpx.Response(200, json={})
                return httpx.Response(200, json={"tiers": self.tiers})
            if parts[1] == "policies":
                if method == "POST":
                    flagged = request.url.params.get("allowDuplicated") == "true"
                    if body["assetId"] == "rate-limiting-sla-based" and not flagged:  # as the real org answers: it overlaps Client ID Enforcement
                        return httpx.Response(409, json={"name": "DuplicatedPolicyValidationError", "message": "if you wish to apply the policy anyway use query parameter allowDuplicated."})
                    if any(p["assetId"] == body["assetId"] for p in self.policies) and not (self.allow_duplicate and flagged):
                        return httpx.Response(409, json={"message": "Policy already applied"})
                    self.policies.append({"id": self.new_id(), **body})
                    return httpx.Response(201, json=self.policies[-1])
                if method == "PATCH":
                    next(p for p in self.policies if p["id"] == int(parts[2])).update(body)
                    return httpx.Response(200, json={})
                return httpx.Response(200, json={"policies": self.policies})
            if parts[1] == "contracts":
                if method == "GET":
                    return httpx.Response(200, json={"contracts": self.contracts})
                if method == "POST" and parts[-1] in ("revoke", "restore"):
                    next(c for c in self.contracts if c["id"] == int(parts[2]))["status"] = "REVOKED" if parts[-1] == "revoke" else "APPROVED"
                    return httpx.Response(200, json={})
        if path.endswith("/applications") and method == "GET":
            return httpx.Response(200, json=[{"id": a["id"], "name": a["name"]} for a in self.apps])
        if path.endswith("/applications") and method == "POST":
            self.apps.append({"id": self.new_id(), "name": body["name"], "description": body["description"], "clientId": CLIENT[0], "clientSecret": CLIENT[1]})
            return httpx.Response(201, json=self.apps[-1])
        if "/applications/" in path and path.endswith("/contracts"):
            app = next(a for a in self.apps if a["id"] == int(path.split("/applications/")[1].split("/")[0]))
            self.contracts.append({"id": self.new_id(), "status": "APPROVED", "application": {"name": app["name"]}, "tier": {"id": body["requestedTierId"]}})
            return httpx.Response(201, json={})
        if "/applications/" in path:
            app_id = int(path.rsplit("/", 1)[1])
            if method == "DELETE":
                self.apps = [a for a in self.apps if a["id"] != app_id]
                self.contracts = []
                return httpx.Response(204)
            return httpx.Response(200, json=next(a for a in self.apps if a["id"] == app_id))
        return httpx.Response(500, json={"unexpected": f"{method} {path}"})

    def client(self) -> apimanager.Anypoint:
        ap = apimanager.Anypoint.__new__(apimanager.Anypoint)  # no sign-in
        ap.http = httpx.Client(base_url="https://anypoint.test", transport=httpx.MockTransport(self.handle))
        ap.env = "env-sandbox"
        return ap


RECORD = {"name": "followup-agent", "owner": "Owner One", "risk_tier": "Medium", "lifecycle": "production", "cost_center": "CC-1001"}


def run_setup(fake: FakeAnypoint, upstream="https://tunnel.test/sor", limit=20):
    return apigw_setup.setup(fake.client(), upstream, "gw.example.cloudhub.io", RECORD, limit, 10, say=lambda line: None)


def test_setup_publishes_the_api_on_the_gateway_and_registers_the_agent(db):
    fake = FakeAnypoint()
    result = run_setup(fake)
    snapshot = result["snapshot"]
    instance = next(i for i in fake.instances.values() if i["assetId"] == apilane.ASSET_ID)
    assert instance["endpoint"] == {"deploymentType": "HY", "type": "http", "uri": "https://tunnel.test/sor/", "proxyUri": "http://0.0.0.0:8081/sor-fhir-api", "isCloudHub": None}
    assert instance["deployment"]["targetId"] == "gw-1"  # deployed to the gateway that already hosts the agent networks
    assert [p["label"] for p in fake.policies] == ["pennmed-audit-log", "pennmed-registered-agent", "pennmed-agent-quota", "pennmed-api-token",
                                                   "pennmed-write-scope", "pennmed-sor-key"]
    write_rule = next(p for p in fake.policies if p["label"] == "pennmed-write-scope")
    assert write_rule["pointcutData"][0]["methodRegex"] == "POST|PUT|PATCH|DELETE"
    assert write_rule["configurationData"]["mandatoryCustomClaims"] == [{"key": "fhir_write", "value": "true"}]
    token_rule = next(p for p in fake.policies if p["label"] == "pennmed-api-token")["configurationData"]
    assert token_rule["signingMethod"] == "rsa" and token_rule["textKey"] == apilane.public_key_text() and "BEGIN" not in token_rule["textKey"]
    assert fake.tiers[0]["limits"] == [{"visible": True, "maximumRequests": 20, "timePeriodInMilliseconds": 10000}]
    assert fake.contracts[0]["tier"]["id"] == fake.tiers[0]["id"] and "Owner One" in fake.apps[0]["description"] and "Medium" in fake.apps[0]["description"]
    assert snapshot["gateway_url"] == "https://gw.example.cloudhub.io/sor-fhir-api" and snapshot["contract"]["status"] == "APPROVED"
    assert CLIENT[1] not in json.dumps(snapshot) and apilane.gateway_key() not in json.dumps(snapshot)  # no secret in the saved snapshot
    assert result["env"]["FOLLOWUP_CLIENT_SECRET"] == CLIENT[1]


def test_setup_can_be_run_again_for_a_new_tunnel_and_quota(db):
    fake = FakeAnypoint()
    run_setup(fake)
    counts = (len(fake.instances), len(fake.policies), len(fake.tiers), len(fake.apps), len(fake.contracts))
    result = run_setup(fake, upstream="https://new-tunnel.test/sor", limit=30)
    assert (len(fake.instances), len(fake.policies), len(fake.tiers), len(fake.apps), len(fake.contracts)) == counts
    instance = next(i for i in fake.instances.values() if i["assetId"] == apilane.ASSET_ID)
    assert instance["endpoint"]["uri"] == "https://new-tunnel.test/sor/" and fake.tiers[0]["limits"][0]["maximumRequests"] == 30
    # The gateway forwards to the upstream record. Changing endpoint.uri alone left it calling the old tunnel.
    assert [u["uri"] for u in fake.upstreams[instance["id"]]] == ["https://new-tunnel.test/sor/"]
    assert result["snapshot"]["tier"]["limit"] == 30


def test_setup_folds_the_write_rule_into_one_policy_when_a_second_is_not_accepted(db):
    fake = FakeAnypoint(allow_duplicate_policies=False)
    result = run_setup(fake)
    jwt_policies = [p for p in fake.policies if p["assetId"] == "jwt-validation"]
    assert len(jwt_policies) == 1
    claim = jwt_policies[0]["configurationData"]["mandatoryCustomClaims"][0]
    assert "attributes.method == 'GET'" in claim["value"] and "fhir_write" in claim["value"]
    assert [p["label"] for p in result["snapshot"]["policies"]].count("pennmed-api-token") == 1


def test_teardown_removes_the_application_and_the_instance(db):
    fake = FakeAnypoint()
    run_setup(fake)
    apigw_setup.teardown(fake.client(), say=lambda line: None)
    assert not fake.apps and [i["assetId"] for i in fake.instances.values()] == ["outreach_agent"]


def test_protection_is_counted_per_gateway_window_and_shows_when_two_replicas_each_let_a_full_tier_through():
    """Seen on the real gateway: after an idle spell two replicas each allowed a full tier in the same 10 s. The figure must show that, not hide it."""
    def call(at_s, reset_ms, status="ok"):
        return {"start_ns": int(at_s * 1e9), "duration_ms": 100, "status": status, "detail": {"quota": {"limit": "20", "remaining": "1", "reset": str(reset_ms)}}}
    one_window = [call(0.1 * i, 10_000 - 100 * i) for i in range(20)]
    next_window = [call(10.2 + 0.1 * i, 10_000 - 100 * i) for i in range(20)]
    assert gw_metrics.most_in_a_gateway_window(one_window + next_window) == 20
    second_replica = [call(2.1 + 0.1 * i, 8_300 - 100 * i) for i in range(20)]  # its window ends 0.4 s after the first one's
    assert gw_metrics.most_in_a_gateway_window(one_window + second_replica + next_window) == 40
    assert gw_metrics.most_in_a_gateway_window(one_window + [call(2.0, 8_000, status="throttled")]) == 20  # a 429 was not let through
    assert gw_metrics.most_in_a_gateway_window([]) == 0


def test_anypoint_log_lines_are_filtered_by_trace_and_put_in_time_order():
    from demo.apimanager import log_lines

    lines = [{"timestamp": 2000, "message": "second : trace_id=abc agent_id=x", "deployment": "broker", "replicaId": "r1", "logLevel": "INFO"},
             {"timestamp": 1000, "message": "pennmed-audit GET /fhir/Patient traceparent=00-abc-1-01", "deployment": "gateway", "replicaId": "g1", "logLevel": "INFO"},
             {"timestamp": 1500, "message": "other : trace_id=zzz", "deployment": "broker"}]
    found = log_lines(lines, "abc")
    assert [(line["source"], line["when"]) for line in found] == [("gateway", "1970-01-01 00:00:01Z"), ("broker", "1970-01-01 00:00:02Z")]
    assert len(log_lines(lines)) == 3


def test_log_paging_walks_back_until_a_short_page():
    from demo.apimanager import Anypoint

    calls = []

    class Paged(Anypoint):
        def __init__(self):
            self.env = "env"

        def get(self, path, **params):
            calls.append(params["endTime"])
            return [{"timestamp": params["endTime"] - i - 1, "message": "m"} for i in range(100 if len(calls) < 3 else 7)]

    found = Paged()._log_pages("/logs", "gw", hours=1)
    assert len(found) == 207 and calls[1] < calls[0] and all(line["deployment"] == "gw" for line in found)


def test_run_page_reads_anypoints_log_for_the_runs_trace(client, db, monkeypatch):
    from demo import apimanager
    from demo.models import Run

    run = Run.objects.create(kind="proof", status="completed", trace_id="a" * 32, meta={"calls": [{"request": "planted", "trace_id": "b" * 32}]})
    assert "Read it from Anypoint" in client.get(f"/runs/{run.id}/").content.decode()
    assert "no Anypoint sign-in" in client.get(f"/runs/{run.id}/anypoint-log").content.decode()  # the test guard removes the credentials
    asked = {}
    monkeypatch.setattr(apimanager, "configured", lambda: True)
    monkeypatch.setattr(apimanager, "anypoint_log", lambda trace, hours, host: asked.update(trace=trace) or
                        [{"when": "2026-12-14 03:28:02Z", "source": "pennmed-patient-front-door", "replica": "r1", "level": "WARN", "message": f"Prompt guardrail verdict=block : trace_id={trace[1]}"}])
    page = client.get(f"/runs/{run.id}/anypoint-log").content.decode()
    assert asked["trace"] == ["a" * 32, "b" * 32] and "Prompt guardrail verdict=block" in page  # the run's id and its requests' ids and "Written by Anypoint" in page


def test_anypoint_request_counts_become_rows_with_policy_and_client_names():
    metrics = [{"timestamp": 1797220320000, "SUM(requests)": 3, "http.method": "GET", "http.status_code": "429", "request.disposition": "BLOCKED",
                "policy.id": "10129669", "client.id": "abc"},
               {"timestamp": 1797220380000, "SUM(requests)": 1, "http.method": "POST", "http.status_code": "200", "request.disposition": "PROCESSED"},
               {"timestamp": 1797220440000}]  # a minute with no requests
    rows = apimanager.request_rows(metrics, {"10129669": "rate-limiting-sla-based"}, {"abc": "pennmed-followup-agent"})
    assert [(r["status"], r["requests"], r["blocked"], r["policy"], r["client"]) for r in rows] == [
        ("200", 1, False, "", ""), ("429", 3, True, "rate-limiting-sla-based", "pennmed-followup-agent")]


def test_audit_page_sets_anypoints_own_counts_beside_the_demos(lane, client, monkeypatch):
    followup.read_patient_a()
    monkeypatch.setenv("ANYPOINT_USERNAME", "u")
    monkeypatch.setenv("ANYPOINT_PASSWORD", "p")
    asked = {}

    def anypoint_requests(api_id, start_ms, end_ms, clients=None):
        asked.update(api_id=api_id, clients=clients)
        return [{"minute_ms": 1, "when": "22:52", "method": "GET", "status": "200", "blocked": False, "policy": "", "client": "", "requests": 2},
                {"minute_ms": 1, "when": "22:52", "method": "GET", "status": "401", "blocked": True, "policy": "client-id-enforcement", "client": "", "requests": 1}]

    monkeypatch.setattr(apimanager, "anypoint_requests", anypoint_requests)
    page = client.get("/gateway/audit/anypoint").content.decode()
    assert asked["api_id"] == 4242 and "client-id-enforcement" in page and "Anypoint counted" in page
    assert "Read it from Anypoint" in client.get("/gateway/audit/").content.decode()


def test_audit_page_says_so_when_it_cannot_sign_in_to_anypoint(lane, client):
    assert "no Anypoint sign-in" in client.get("/gateway/audit/anypoint").content.decode()


def test_gateway_audit_lines_are_read_as_rows_in_both_formats():
    from demo import apimanager

    raw = [{"timestamp": 1797228270000, "message": "pennmed.audit: pennmed-audit client_id=abc GET /sor-fhir-api/fhir/Appointment traceparent=00-" + "a" * 32 + "-" + "b" * 16 + "-01"},
           {"timestamp": 1797228271000, "message": "pennmed.audit: pennmed-audit request client_id=none POST /sor-fhir-api/oauth/token traceparent=none"},
           {"timestamp": 1797228272000, "message": "pennmed.audit: pennmed-audit response status=429 agent=agent:outreach-agent cost_center=CC-1001 provider=none model=none wallet=pennmed-cc-1001-wallet correlation=none"},
           {"timestamp": 1797228273000, "message": "JWKS fetch failed for something else"}]
    first, second, third = apimanager.audit_lines(raw, {"abc": "pennmed-followup-agent"})
    assert (first["kind"], first["caller"], first["method"], first["path"], first["trace_id"], first["span_id"]) == ("request", "pennmed-followup-agent", "GET", "/sor-fhir-api/fhir/Appointment", "a" * 32, "b" * 16)
    assert (second["client_id"], second["method"], second["span_id"]) == ("", "POST", "")
    assert (third["kind"], third["status"], third["agent"], third["cost_center"], third["wallet"], third["model"]) == ("response", "429", "agent:outreach-agent", "CC-1001", "pennmed-cc-1001-wallet", "")


def test_the_audit_log_policy_writes_a_request_line_and_a_response_line_and_never_the_token():
    config = apilane.audit_log_config(apilane.AUDIT_MODEL_RESPONSE)["loggingConfiguration"]
    assert [(i["itemName"], i["itemData"]["firstSection"], i["itemData"]["secondSection"]) for i in config] == [("request", True, False), ("response", False, True)]
    for message in (apilane.AUDIT_REQUEST, apilane.AUDIT_API_RESPONSE, apilane.AUDIT_MODEL_RESPONSE):
        assert "principal" not in message and "Authorization" not in message and "client_secret" not in message  # authentication.principal is the raw token


def test_the_unregistered_copys_requests_are_shown_before_and_after_it_runs(client, lane):
    before = client.get("/gateway/console/").content.decode()
    assert "<details" not in before and "/oauth/token" in before and "grant_type=urn:ietf:params:oauth:grant-type:token-exchange" in before
    assert "&lt;made up&gt;" in before and "GET " in before and "/fhir/Appointment?patient=" in before
    run = followup.probe_unregistered()
    sent = [a["request"] for a in run.meta["attempts"]]
    assert len(sent) == 4 and sent[0].startswith("POST ") and "client_id" not in sent[0] and "client_id: " in sent[1]
    assert sent[2].startswith("GET ") and "Authorization" not in sent[2] and "Authorization: Bearer " in sent[3] and "…" in sent[3] and "not shown" in sent[3]   # the token is cut short and the secret is hidden
    after = client.get("/gateway/console/").content.decode()
    assert "Authorization: Bearer " in after and "&lt;made up&gt;" not in after


def test_every_step_on_the_console_shows_the_http_requests_it_sends(client, lane):
    before = client.get("/gateway/console/").content.decode()
    assert before.count("THE HTTP REQUESTS IT SENDS") == 3 and "THE FOUR WAYS IN IT TRIES" in before and before.count("not run yet") == 4 and "THE HTTP REQUESTS EACH RECORD TAKES" in before     # steps 16 and 18, then 17
    assert "&lt;the 120-second token from the exchange&gt;" in before and "POST " + GATEWAY + "/fhir/Appointment" in before
    read, write = followup.read_patient_a(), followup.attempt_write()
    sent = read.meta["requests"]
    assert [r["http"] for r in sent][:2] == [200, 200] and sent[0]["request"].startswith("POST ") and "/oauth/token" in sent[0]["request"]
    assert "Authorization: Bearer " in sent[1]["request"] and CLIENT[1] not in "".join(r["request"] for r in sent)     # the secret is never shown whole
    assert write.meta["requests"][0]["request"].startswith("POST ") and "Follow-up visit" in write.meta["requests"][0]["request"] and write.meta["requests"][0]["http"] in (401, 403)
    after = client.get("/gateway/console/").content.decode()
    assert after.count("THE HTTP REQUESTS IT SENT<") == 2 and after.count("THE HTTP REQUESTS IT SENDS") == 1 and "Follow-up visit" in after


def test_a_deck_slide_can_show_one_step_of_the_console_alone(client, lane):
    whole = client.get("/gateway/console/").content.decode()
    assert 'class="hidden ' not in whole
    one = client.get("/gateway/console/?focus=16").content.decode()
    assert one.count('<section class="hidden ') == 2 and '<div class="hidden grid' in one and "?focus=16" in one     # steps 15 and 18 and the cohort run are put away; the redraw keeps the layout
    assert '<section class="bg-white' in one and "Read Pat Anderson" in one
    assert client.post("/gateway/console/act/read", {"focus": "16"}).url == "/gateway/console/?focus=16"                   # pressing the button comes back to the same layout
    assert client.get("/gateway/console/?focus=nonsense").content.decode().count('class="hidden ') == 0


def test_each_step_of_the_console_links_to_its_logs(client, lane):
    page = client.get("/gateway/console/?focus=15").content.decode()
    assert page.count(">LOGS<") == 3 and "/gateway/audit/?show=refused" in page and "this run's record" not in page      # nothing run yet
    run = followup.probe_unregistered()
    page = client.get("/gateway/console/?focus=15").content.decode()
    assert f"/runs/{run.id}/" in page and "this run's record and trace" in page



def test_the_cohort_slides_show_step_17_and_the_live_change_without_the_other_steps(client, lane):
    page = client.get("/gateway/console/?focus=run").content.decode()
    assert '<div class="hidden grid' in page and "Run the agent across the cohort under its quota" in page and "Revoke" in page
    assert page.index('<div class="hidden grid') < page.index("STEP 15") < page.index("STEP 17")       # steps 15, 16 and 18 are inside the part that is put away


def test_latency_and_the_cost_close_out_each_have_their_own_view(client, lane):
    def shown(show):
        page = client.get("/gateway/cost/" + show).content.decode()
        return {name: f'{name}' in page and not any('hidden ' in s[:s.index(name)].rsplit("<section", 1)[-1] for s in [page]) for name in
                ("Latency through the API gateway", "Latency added by the AI gateway", "Model calls this session", "close-out list", "Savings")}
    assert all(shown("").values())
    assert shown("?show=cost") == {"Latency through the API gateway": False, "Latency added by the AI gateway": False, "Model calls this session": True, "close-out list": True, "Savings": True}
    assert shown("?show=ai-latency") == {"Latency through the API gateway": False, "Latency added by the AI gateway": True, "Model calls this session": False, "close-out list": False, "Savings": False}
    assert shown("?show=api-latency")["Latency through the API gateway"] and not shown("?show=api-latency")["Latency added by the AI gateway"]
    assert all(shown("?show=nonsense").values())


def test_the_close_out_list_on_the_cost_page_takes_the_presenters_mark(client, lane, tmp_path, monkeypatch):
    from demo import session
    monkeypatch.setattr(session, "MARKS_FILE", tmp_path / "marks.json")
    page = client.get("/gateway/cost/?show=cost").content.decode()
    assert 'data-index="3" data-on="1"' in page                                   # reconciliation: never ticked by the records
    client.post("/session/mark", {"key": "close", "index": 3, "on": "1"})
    page = client.get("/gateway/cost/?show=cost").content.decode()
    assert 'data-index="3" data-on="0"' in page and "marked as shown by the presenter" in page


def test_a_run_through_anypoint_links_to_its_distributed_trace(client, lane, monkeypatch):
    from demo import consolelinks
    monkeypatch.setattr(consolelinks, "lookup", lambda: {"env": "env-1", "instances": {}, "domain": "d"})
    run = followup.probe_unregistered()
    link = consolelinks.trace(run)
    assert f"/monitoring-new/organizations/{consolelinks.apimanager.ORG}/traces/{run.trace_id}?trace-params=%7B%22envId%22%3A%22env-1%22%7D&searchTime=" in link
    assert "Open in Anypoint distributed traces" in client.get(f"/runs/{run.id}/").content.decode()
    assert f"/traces/{run.trace_id}" in client.get("/runs/").content.decode()
    run.kind, run.meta = "realtime", {}                       # the local stand-in: nothing in Anypoint to open
    assert consolelinks.trace(run) == ""


def test_reset_restores_a_contract_a_rehearsal_left_revoked(monkeypatch):
    from demo import apimanager
    calls = []

    class Fake:
        def instance(self, asset): return {"id": {"a": 1, "b": 2}[asset]}
        def contract(self, api_id, app): return {"id": api_id * 10, "status": "REVOKED" if api_id == 1 else "APPROVED"}
        def set_contract(self, api_id, contract_id, action): calls.append((api_id, contract_id, action))

    monkeypatch.setattr(apimanager, "Anypoint", Fake)
    monkeypatch.setattr(apimanager, "configured", lambda: False)
    assert apimanager.restore_revoked([("a", "one"), ("b", "two")]) == [] and calls == []          # no sign-in: nothing is attempted
    monkeypatch.setattr(apimanager, "configured", lambda: True)
    assert apimanager.restore_revoked([("a", "one"), ("b", "two")]) == ["one"] and calls == [(1, 10, "restore")]
