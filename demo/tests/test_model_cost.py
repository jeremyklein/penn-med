"""The model side of the cost close-out: pricing with cached tokens, totals, savings, the wallet alert. Nothing here reaches Anypoint."""

from decimal import Decimal

import httpx
import pytest

from demo import apimanager, gw_metrics, modelcost, modelproxy
from demo.models import Alert, Run, Step

pytestmark = pytest.mark.django_db
USAGE = {"prompt_tokens": 2000, "completion_tokens": 100, "total_tokens": 2100, "prompt_tokens_details": {"cached_tokens": 1500}, "latency_checkpoint": {"service_ttlt_ms": 400}}


@pytest.fixture(autouse=True)
def no_anypoint(monkeypatch, tmp_path):
    monkeypatch.setattr(apimanager, "configured", lambda: False)
    monkeypatch.setattr(modelproxy, "HISTORY_FILE", tmp_path / "model-proxy.json")
    monkeypatch.setattr(modelproxy, "token", lambda agent, ttl=300, cost_center="", person="": "t")


def call(**over) -> dict:
    return {"proxy": modelproxy.TASK_ROUTER, "agent": "intake-agent", "person": "clinician-1", "cost_center": "CC-1001", "http": 200, "ok": True, "ms": 650.0, "service_ms": 400,
            "served_model": "gpt-4o-mini-2024-07-18", "provider": "openai", "tokens_in": 2000, "tokens_out": 100, "tokens_cached": 0, "retries": 0,
            "provider_request_id": "req-1", **over}


def test_cached_tokens_are_priced_at_the_cached_rate():
    full, cached = modelcost.price("gpt-4o-mini-2024-07-18", 2000, 0, 100), modelcost.price("gpt-4o-mini", 2000, 1500, 100)
    assert full == Decimal("0.00036")  # 2,000 × $0.15 + 100 × $0.60, per million
    assert cached == Decimal("0.0002475")  # 500 × $0.15 + 1,500 × $0.075 + 100 × $0.60
    assert modelcost.price("some-other-model", 1000, 0, 1000) == 0 and not modelcost.rates("some-other-model")["known"]


def test_ask_reads_the_providers_token_counts_and_counts_retries():
    replies = iter([httpx.Response(503, json={"error": "upstream"}), httpx.Response(200, headers={"apim-request-id": "prov-9"}, json={"model": "gpt-4o-mini-2024-07-18",
                                                                                              "choices": [{"message": {"content": "ok"}}], "usage": USAGE})])
    client = httpx.Client(transport=httpx.MockTransport(lambda request: next(replies)))
    result = modelproxy.ask(modelproxy.TASK_ROUTER, "hello", client=client, cost_center="RF-2001", person="clinician-1", system="a long shared context")
    assert (result["tokens_in"], result["tokens_out"], result["tokens_cached"], result["retries"]) == (2000, 100, 1500, 1)
    assert result["service_ms"] == 400 and result["provider_request_id"] == "prov-9" and result["person"] == "clinician-1"


def test_a_call_is_recorded_as_a_run_with_who_and_what_it_cost():
    run = modelcost.record(call(tokens_cached=1500))
    step = run.steps.get()
    assert run.kind == "model" and run.principal == "clinician:clinician-1" and run.meta["cost_center"] == "CC-1001"
    assert step.kind == "model" and step.detail["tokens_cached"] == 1500 and step.detail["gateway_ms"] == 250.0 and step.detail["cost_usd"] == pytest.approx(0.0002475)
    row = modelcost.calls()[0]
    assert (row["agent"], row["person"], row["cost_center"], row["provider"]) == ("intake-agent", "clinician-1", "CC-1001", "openai") and row["cost_usd"] == Decimal("0.0002475")


def test_a_call_the_wallet_stops_raises_a_budget_alert_and_costs_nothing():
    run = modelcost.record(call(proxy=modelproxy.WALLET_PROXY, agent="outreach-agent", person="", http=429, ok=False, wallet="pennmed-cc-1001-wallet", tokens_in=0, tokens_out=0))
    alert = Alert.objects.get(run=run, kind="budget")
    assert "pennmed-cc-1001-wallet" in alert.message and "CC-1001" in alert.message and run.status == "budget_stopped"
    row = modelcost.calls()[0]
    assert row["status"] == "stopped at the wallet" and row["cost_usd"] == 0 and row["person"].startswith("none")
    assert modelcost.summary(modelcost.calls())["stopped"] == 1


def test_totals_savings_and_latency_come_from_the_recorded_calls():
    modelcost.record(call())  # routed to the small model for a clinician, CC-1001
    modelcost.record(call(agent="outreach-agent", person="", cost_center="RF-2001", tokens_cached=1500, ms=900.0))  # the repeated context, RF-2001
    modelcost.record(call(proxy=modelproxy.PHI_ROUTER, served_model="gpt-5-mini-2025-08-07", provider="azureopenai", retries=1))
    rows = modelcost.calls()
    by = {t["key"]: {r["name"]: r for r in t["rows"]} for t in modelcost.totals(rows)}
    assert set(by["cost_center"]) == {"CC-1001", "RF-2001"} and by["person"]["clinician-1"]["calls"] == 2 and set(by["provider"]) == {"openai", "azureopenai"}
    assert len(by["run_label"]) == 3 and by["model"]["gpt-5-mini-2025-08-07"]["cost_usd"] == Decimal("0.0007")
    saved = modelcost.savings(rows)
    assert saved["routed"] == 2 and saved["routing"] > 0  # the PHI router's call is not a cost routing decision
    assert saved["cached_tokens"] == 1500 and saved["caching"] == Decimal("0.0001125")  # 1,500 × ($0.15 − $0.075) per million
    lat = modelcost.latency(rows)
    assert (lat["n"], lat["p50"], lat["p95"], lat["meets"]) == (3, 250.0, 500.0, True)
    assert modelcost.summary(rows)["retries"] == 1


def test_orchestration_model_calls_are_in_the_close_out_with_the_person_they_were_for():
    run = Run.objects.create(workflow="patient-front-door", kind="realtime", principal="patient:P-1001", trace_id="a" * 32)
    Step.objects.create(run=run, span_id="b" * 16, name="model:triage-agent", kind="model", start_ns=1, detail={"model": "gpt-4o-mini", "tokens_in": 125, "tokens_out": 28,
                                                                                                        "endpoint": "https://azure-openai-proxy.example/openai/v1"})
    row = modelcost.calls()[0]
    assert (row["agent"], row["person"], row["provider"], row["via"]) == ("triage-agent", "patient:P-1001", "azureopenai", "model endpoint (orchestration)")
    assert row["cost_usd"] == modelcost.price("gpt-4o-mini", 125, 0, 28) and row["gateway_ms"] is None


def test_the_close_out_ticks_from_the_records_and_never_claims_reconciliation():
    items = lambda: {i["text"][:30]: i for i in gw_metrics.checklist()[1]["items"]}  # noqa: E731
    assert not any(i["done"] for i in items().values())
    modelcost.record(call())
    assert not items()["Tokens in, out and cached for "]["done"]  # no cached tokens seen yet
    modelcost.record(call(agent="outreach-agent", person="", cost_center="RF-2001", tokens_cached=1500))
    found = items()
    assert found["Tokens in, out and cached for "]["done"] and found["Totals by agent, person, cost "]["done"] and found["Savings from small-model routi"]["done"]
    assert not found["Reconciliation to the provider"]["done"] and "Not reconciled here" in found["Reconciliation to the provider"]["evidence"]
    assert not found["Latency added by each gateway,"]["done"]  # two calls are not a distribution
    assert "ai-gateway" in gw_metrics.chargeback_csv() and "clinician-1" in gw_metrics.chargeback_csv()


def test_the_cost_page_shows_the_model_calls_and_routing_records_the_person(client, monkeypatch):
    monkeypatch.setattr(modelproxy, "ask", lambda proxy, prompt, **who: call(proxy=proxy, prompt=prompt, **who))
    client.post("/gateway/models/route", {"proxy": modelproxy.TASK_ROUTER, "prompt": "What time does the clinic open?"})
    step = Step.objects.get(kind="model")
    assert step.detail["person"] == "clinician-1" and step.detail["cost_center"] == "CC-1001" and step.detail["agent"] == "intake-agent"
    page = client.get("/gateway/cost/").content.decode()
    assert "Model calls this session" in page and "clinician-1" in page and "By cost center or research fund" in page


def test_the_wallet_audit_reads_who_changed_which_budget():
    entry = {"action": "edit", "timestamp": 1797227908124, "userName": "admin.one", "anypointTransactionId": "5b150d46", "failed": False,
             "objects": [{"objectType": "Model Wallet", "objectName": None}],
             "payload": {"properties": {"name": "pennmed-cc-1001-wallet", "actions": {"tokenRateLimits": [{"costLimit": 0.05, "timeWindow": "day"}]}}}}
    row = modelproxy.describe_audit(entry)
    assert (row["action"], row["user"], row["wallet"], row["budget"]) == ("edit", "admin.one", "pennmed-cc-1001-wallet", 0.05)
    assert "no Anypoint sign-in" in client_get("/gateway/models/audit")


def client_get(path: str) -> str:
    from django.test import Client

    return Client().get(path).content.decode()


def test_a_baseline_without_the_gateway_is_taken_off_the_latency_figure(monkeypatch):
    for ms in (700.0, 720.0, 760.0, 950.0):  # 300 to 550 ms over the provider's 400 ms
        modelcost.record(call(ms=ms))
    assert modelcost.latency()["meets"] is False and modelcost.latency()["net"] is False
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"usage": {"latency_checkpoint": {"service_ttlt_ms": 0}}}))
    direct = httpx.Client(transport=transport)
    monkeypatch.setattr(modelcost.httpx, "Client", lambda: direct)
    run = modelcost.measure_baseline(n=6)
    assert run.steps.filter(kind="baseline").count() == 6 and not Step.objects.filter(kind="model", run=run).exists()
    Step.objects.filter(kind="baseline").update(detail={"overhead_ms": 200.0})
    lat = modelcost.latency()
    assert lat["net"] and lat["baseline"]["n"] == 6 and (lat["net_p50"], lat["net_p95"]) == (160.0, 350.0) and lat["meets"] is True
    assert len(modelcost.calls()) == 4  # the baseline calls are measurements, not charges
