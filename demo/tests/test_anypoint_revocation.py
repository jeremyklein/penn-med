"""Revocation enforced by Anypoint: the contract is revoked in API Manager, the gateway refuses the agent, and the
runner only reacts to that refusal. API Manager and the gateway are faked; the runner, the system of record and the
measurements are real."""

import httpx
import pytest

from demo import anypoint, apimanager, batch, frontdoor, metrics, registry, seed, tools
from demo.models import Communication, Grant, Run, Worker


@pytest.fixture
def gateway(db, monkeypatch):
    """A fake Anypoint: API Manager records the contract's state; the gateway lets `lag` more calls through after a revoke."""
    seed.seed()
    state = {"contract": "APPROVED", "lag": 2, "changes": [], "fail": False}

    def set_agent_contract(action, **_):
        if state["fail"]:
            raise apimanager.Failed("revoke: no known API shape worked")
        state["contract"] = {"revoke": "REVOKED", "restore": "APPROVED"}[action]
        state["changes"].append(action)
        return {"action": action, "application": "pennmed-outreach-agent", "api_instance": 21354751, "how": "POST …/" + action}

    def broker(conf, token, text, traceparent):
        if state["contract"] == "REVOKED":
            if state["lag"] > 0:
                state["lag"] -= 1  # the gateway has not picked the change up yet
            else:
                request = httpx.Request("POST", conf["endpoint"])
                raise httpx.HTTPStatusError("401", request=request, response=httpx.Response(401, request=request))
        run, mrn = Run.objects.filter(kind="batch").first(), text.split()[3]
        agent_token = registry.issue_agent_token("outreach-agent")
        finding = batch.apply_rules(tools.call(run, agent_token, "get_chart", mrn=mrn))
        if finding["category"] == "no_action":
            return f"no_action: {mrn}"
        if finding["exception"]:
            return f"in_review: {mrn} ({finding['exception']})"
        tools.call(run, agent_token, "write_communication", mrn=mrn, category=finding["category"], message="draft", idempotency_key=f"{run.id}:{mrn}")
        return f"written: {mrn} ({finding['category']})"

    monkeypatch.setattr(apimanager, "set_agent_contract", set_agent_contract)
    monkeypatch.setattr(apimanager, "wait_for_gateway", lambda *a, **k: 7.5)
    monkeypatch.setattr(frontdoor, "_a2a_send", broker)
    monkeypatch.setattr(batch, "spawn_supervisor", lambda run: state["changes"].append("supervisor"))
    monkeypatch.setenv("ANYPOINT_USERNAME", "someone")
    monkeypatch.setenv("ANYPOINT_PASSWORD", "not-a-real-password")
    return state


def start(workers=1):
    run = batch.start_run("test", workers=workers, pace_ms=0, engine="anypoint")
    run.meta["broker"] = "https://gw.example/outreach_agent/"
    run.save()
    Worker.objects.get_or_create(run=run, name="worker-01")
    return run


def test_contract_revoked_mid_run_halts_the_run_on_the_gateways_refusal_not_on_this_apps_say_so(gateway):
    run = start()
    assert batch.work(run, "worker-01", max_items=20) == "paused"
    written_before = Communication.objects.filter(run=run).count()

    batch.revoke_in_anypoint(run, "Penn Medicine operator")
    assert gateway["changes"] == ["revoke"]
    assert Grant.objects.get(agent__name="outreach-agent").active  # nothing was revoked in this app
    assert batch.work(run, "worker-01") == "halted"
    batch.finalize(run)

    run.refresh_from_db()
    report = run.meta["revocation"]
    assert run.status == "halted" and run.outcome == "halted_by_revocation"
    assert report["enforced_by"] == "anypoint" and report["gateway_refusals"] == 1
    assert report["records_started_after_revocation"] == 2  # the two calls the gateway still let through
    assert 0 <= report["new_work_blocked_s"] < 60 and report["workers_halted"] == 1 and report["max_halt_s"] < 60
    assert report["parked_records"] == 1 and run.items.filter(status="parked").count() == 1
    assert Communication.objects.filter(run=run).count() <= written_before + 2


def test_restore_waits_for_the_gateway_then_finishes_the_run_with_no_duplicate_outreach(gateway):
    run = start()
    batch.work(run, "worker-01", max_items=20)
    batch.revoke_in_anypoint(run, "Penn Medicine operator")
    batch.work(run, "worker-01")
    batch.finalize(run)
    run.refresh_from_db()

    batch.restore_in_anypoint(run, "Penn Medicine operator")
    run.refresh_from_db()
    assert gateway["changes"] == ["revoke", "restore", "supervisor"] and run.status == "running" and run.meta["await_gateway"]
    assert not run.items.filter(status="parked").exists()

    batch._await_gateway(run)  # what the supervisor does before it starts workers
    run.refresh_from_db()
    assert run.meta["revocation"]["gateway_accepts_after_s"] == 7.5 and not run.meta["await_gateway"]
    assert not batch.revoked_in_anypoint(run)
    assert batch.work(run, "worker-01") == "finished"
    batch.finalize(run)

    run.refresh_from_db()
    summary = run.meta["summary"]
    assert run.status in ("completed", "awaiting_review") and summary["duplicate_writes"] == 0
    assert summary["by_status"]["pending"] == summary["by_status"]["parked"] == 0
    assert run.meta["revocation"]["enforced_by"] == "anypoint"  # the measurement survives the resume


def test_contract_revoked_in_the_api_manager_console_still_halts_the_run_but_claims_no_times(gateway):
    run = start()
    gateway.update(contract="REVOKED", lag=0)  # an operator did it in Anypoint; this app was never told when
    assert batch.work(run, "worker-01") == "halted"
    batch.finalize(run)
    run.refresh_from_db()
    report = run.meta["revocation"]
    assert run.status == "halted" and batch.revoked_in_anypoint(run)
    assert report["enforced_by"] == "anypoint" and report["new_work_blocked_s"] is None and report["gateway_refusals"] == 1
    assert not metrics.checklist()[1]["items"][-1]["done"]  # no measured time, so the checkpoint is not claimed


def test_checklist_targets_and_proof_page_cite_the_anypoint_measurement(gateway, client):
    run = start()
    batch.work(run, "worker-01", max_items=10)
    batch.revoke_in_anypoint(run, "Penn Medicine operator")
    batch.work(run, "worker-01")
    batch.finalize(run)
    item = metrics.checklist()[1]["items"][-1]
    assert item["done"] and item["by"] == "Anypoint · API Manager contract revocation"
    target = next(t for t in metrics.targets() if t["objective"] == "New-run block after revocation")
    assert target["ok"] and "Anypoint gateway, mid-run" in target["measured"]
    assert anypoint.revocation_proof()["run"].id == run.id
    page = client.get("/anypoint/?scenario=2").content.decode()
    assert "pennmed-outreach-agent revoked: gateway refused it after" in page and "95% of workers halted" in page


def test_revoke_button_changes_anypoint_for_a_broker_run_and_reports_a_failure_without_changing_anything(gateway, client):
    run = start()
    page = client.get("/batch/").content.decode()
    assert "Revoke contract in Anypoint" in page and "Revoke grant now" not in page

    gateway["fail"] = True
    reply = client.post("/batch/revoke", follow=True)
    assert "Anypoint did not revoke the contract; nothing changed" in reply.content.decode()
    run.refresh_from_db()
    assert "anypoint_revocation" not in run.meta and Grant.objects.get(agent__name="outreach-agent").active

    gateway["fail"] = False
    client.post("/batch/revoke")
    run.refresh_from_db()
    assert run.meta["anypoint_revocation"]["application"] == "pennmed-outreach-agent" and gateway["changes"] == ["revoke"]
    assert Grant.objects.get(agent__name="outreach-agent").active
    page = client.get("/batch/").content.decode()
    assert "Contract revoked in API Manager by Penn Medicine operator (console)" in page and "Waiting for the gateway" in page
    # While workers are still halting, a restore is held back rather than racing them.
    assert "Workers are still halting" in client.post("/batch/restore", follow=True).content.decode()
    assert gateway["changes"] == ["revoke"]


def test_revoke_button_needs_an_anypoint_sign_in_and_the_local_stand_in_still_works(gateway, client, monkeypatch):
    start()
    monkeypatch.delenv("ANYPOINT_PASSWORD")
    assert "No Anypoint sign-in is configured" in client.post("/batch/revoke", follow=True).content.decode()
    assert gateway["changes"] == [] and Grant.objects.get(agent__name="outreach-agent").active
    client.post("/batch/revoke", {"where": "local"})
    assert not Grant.objects.get(agent__name="outreach-agent").active and gateway["changes"] == []


def test_gateway_wait_needs_an_unbroken_run_of_answers(monkeypatch):
    """The gateway's replicas change one at a time, so one acceptance is not yet the end of a restore."""
    from demo import apimanager

    answers = iter([False, True, False, True, True, True, True])
    clock = iter(range(100))
    monkeypatch.undo()  # the real wait_for_gateway, with the gateway call itself replaced below
    monkeypatch.setattr(apimanager, "gateway_accepts", lambda *a: next(answers))
    monkeypatch.setattr(apimanager.time, "time", lambda: next(clock))
    monkeypatch.setattr(apimanager.time, "sleep", lambda s: None)
    assert apimanager.wait_for_gateway("https://gw/x", "id", "secret", True, steady=3) is not None
    assert next(answers) is True  # it stopped at the third acceptance in a row, not at the first one
