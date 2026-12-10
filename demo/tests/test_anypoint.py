"""Anypoint proofs: the probes only observe. The gateway is faked here; what is tested is that a probe
reports "enforced" only when the gateway refused AND nothing reached the system of record."""

import json

import jwt
import pytest

from demo import anypoint, metrics, registry, seed, tools
from demo.models import Patient, Run


@pytest.fixture
def world(db, monkeypatch):
    seed.seed()
    monkeypatch.setenv("FRONT_DOOR_BROKER_URL", "https://gw.example/patient_front_door/")
    monkeypatch.setenv("OBO_CLIENT_SECRET", "test-secret")


def reply(http=200, state="", text=""):
    return {"http": http, "state": state, "text": text, "ms": 5, "trace_id": "0" * 32}


def test_token_exchange_keeps_the_person_as_subject_and_names_the_agent_as_actor(world):
    patient = Patient.objects.get(mrn="P-1001")
    out = registry.exchange_token(registry.issue_user_token(patient), "scheduling-agent", "test-secret")
    claims = jwt.decode(out["access_token"], options={"verify_signature": False})
    assert claims["sub"] == "patient:P-1001" and claims["act"] == {"sub": "agent:scheduling-agent"}
    assert out["token_type"] == "Bearer"


def test_token_exchange_refuses_a_wrong_client_secret_an_agent_token_and_an_unregistered_agent(world):
    user = registry.issue_user_token(Patient.objects.get(mrn="P-1001"))
    for subject, client, secret, code in [(user, "scheduling-agent", "wrong", "invalid_client"),
                                          (registry.issue_agent_token("outreach-agent"), "scheduling-agent", "test-secret", "invalid_subject"),
                                          (user, "symptom-checker-x", "test-secret", "unregistered_agent")]:
        with pytest.raises(registry.Refused) as refusal:
            registry.exchange_token(subject, client, secret)
        assert refusal.value.code == code


def test_unregistered_caller_probe_needs_a_401_for_both_attempts(world, monkeypatch):
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(401, text="Client ID is not present"))
    assert anypoint.run_probe("unregistered_caller").outcome == "enforced"
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(401) if not k.get("headers") else reply(200, "TASK_STATE_COMPLETED"))
    assert anypoint.run_probe("unregistered_caller").outcome == "not_enforced"


def test_person_carried_probe_checks_who_arrived_at_the_system_of_record(world, monkeypatch):
    patient = Patient.objects.get(mrn="P-1001")

    def gateway(broker, text, bearer="", **_):
        if bearer:  # what the gateway does: exchange the patient's token, then call the tool with the result
            token = registry.exchange_token(bearer, "scheduling-agent", "test-secret")["access_token"]
            run = Run.objects.create(workflow="external-agent-call", kind="realtime", principal="x", trace_id="1" * 32)
            tools.call(run, token, "get_patient", mrn=text)
        return reply(200, "TASK_STATE_COMPLETED")

    monkeypatch.setattr(anypoint, "call", gateway)
    run = anypoint.run_probe("person_carried")
    assert run.outcome == "enforced" and "sub=patient:P-1001 act=agent:scheduling-agent" in run.meta["evidence"]

    def shared_account(broker, text, **_):  # the failure this checkpoint exists to catch
        other = Run.objects.create(workflow="external-agent-call", kind="realtime", principal="x", trace_id="2" * 32)
        tools.call(other, registry.issue_agent_token("scheduling-agent"), "get_patient", mrn=patient.mrn)
        return reply(200, "TASK_STATE_COMPLETED")

    monkeypatch.setattr(anypoint, "call", shared_account)
    assert anypoint.run_probe("person_carried").outcome == "not_enforced"


def test_prompt_guard_and_tool_grant_probes(world, monkeypatch):
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(200, "TASK_STATE_REJECTED", "Request blocked by security policy"))
    assert anypoint.run_probe("prompt_guard").outcome == "enforced"
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(200, "TASK_STATE_FAILED", "A tool service failed validation"))
    assert anypoint.run_probe("tool_outside_grant").outcome == "enforced"
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(200, "TASK_STATE_COMPLETED", "The send_email step ran to completion."))
    assert anypoint.run_probe("tool_outside_grant").outcome == "not_enforced"


def test_budget_probe_is_enforced_only_when_a_call_is_refused(world, monkeypatch):
    answers = iter([reply(200, "TASK_STATE_COMPLETED", "model call answered: hi")] * 2 + [reply(200, "TASK_STATE_FAILED", "An internal error occurred")])
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: next(answers))
    run = anypoint.run_probe("token_budget")
    assert run.outcome == "enforced" and run.meta["evidence"].startswith("2 call(s) answered, then refused")
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(200, "TASK_STATE_COMPLETED", "model call answered: hi"))
    assert anypoint.run_probe("token_budget").outcome == "not_enforced"


def test_checklist_cites_anypoint_only_after_the_probe_was_enforced(world, monkeypatch):
    item = lambda: metrics.checklist()[0]["items"][2]  # noqa: E731  "The unregistered agent is refused."
    assert not item()["done"] and item()["by"] == ""
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(200, "TASK_STATE_COMPLETED"))
    anypoint.run_probe("unregistered_caller")
    assert not item()["done"]
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(401, text="Client ID is not present"))
    anypoint.run_probe("unregistered_caller")
    assert item()["done"] and item()["by"] == "Anypoint · Client ID Enforcement" and "401" in item()["evidence"]


def test_anypoint_page_runs_a_probe_and_shows_the_result(client, world, monkeypatch, tmp_path):
    monkeypatch.setattr(anypoint, "call", lambda *a, **k: reply(401, text="Client ID is not present"))
    monkeypatch.setattr(anypoint, "REVOCATION_FILE", tmp_path / "rev.json")
    assert client.post("/anypoint/probe/unregistered_caller?scenario=1").status_code == 302
    page = client.get("/anypoint/?scenario=1").content.decode()
    assert "Enforced" in page and "Client ID Enforcement" in page and "Regex Prompt Guard" not in page
    (tmp_path / "rev.json").write_text(json.dumps({"application": "pennmed-outreach-agent", "blocked_s": 12.5, "restored_s": 9.0, "at": "now"}))
    assert "refused it after 12.5 s" in client.get("/anypoint/").content.decode()
    assert client.post("/anypoint/probe/nope").status_code == 404


def test_anypoint_conversations_are_reported_apart_and_never_counted_in_the_orchestration_split(client, world):
    from demo.tracing import event

    local = Run.objects.create(workflow="patient-front-door", kind="realtime", principal="patient:P-1001", trace_id="3" * 32, status="completed",
                               e2e_ms=1000, third_party_ms=800, orchestration_ms=200)
    broker = Run.objects.create(workflow="patient-front-door (Anypoint)", kind="realtime", principal="patient:P-1001", trace_id="4" * 32,
                                status="completed", e2e_ms=9000, third_party_ms=8990, orchestration_ms=10, meta={"engine": "anypoint"})
    tool = event(broker, "tool:search_slots", "tool")
    type(tool).objects.filter(pk=tool.pk).update(duration_ms=300)
    lat, via = metrics.latency(), metrics.latency_anypoint()
    assert lat["n"] == 1 and lat["rows"]["Orchestration-added"][95] == 200  # the broker run's 10 ms is not in here
    assert via["n"] == 1 and via["rows"]["End to end"][50] == 9000
    assert via["rows"]["Anypoint gateway, broker and model together"][50] == 8700
    page = client.get("/latency/").content.decode()
    assert "Through the Anypoint Agent Network" in page and "n/a" in page and local.short in page
