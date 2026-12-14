"""Model proxies: reading the gateway's routing headers, the wallet stop, and the page. Nothing here reaches Anypoint."""

import httpx
import pytest

from demo import apimanager, modelproxy, modelproxy_setup

MATCHED = {"x-llm-proxy-llm-provider": "azureopenai", "x-llm-proxy-llm-model": "gpt-5-mini", "x-llm-proxy-routing-type": "Semantic", "x-llm-proxy-routing-fallback": "false",
           "x-llm-proxy-semantic-routing-success": "Request successfully matched 'pennmed-phi' topic (Provider: azureopenai, Model: gpt-5-mini). Score: 0.65.", "x-correlation-id": "abc"}
FELL_BACK = {"x-llm-proxy-llm-provider": "openai", "x-llm-proxy-llm-model": "gpt-4o-mini", "x-llm-proxy-routing-fallback": "true",
             "x-llm-proxy-semantic-routing-success": "Request fell back to gpt-4o-mini (Provider: openai, Model: gpt-4o-mini). Score: 0.28."}


@pytest.fixture(autouse=True)
def no_anypoint(monkeypatch, tmp_path):
    monkeypatch.setattr(apimanager, "configured", lambda: False)
    monkeypatch.setattr(modelproxy, "HISTORY_FILE", tmp_path / "model-proxy.json")
    monkeypatch.setattr(modelproxy, "token", lambda agent, ttl=300, cost_center="", person="": f"token-for-{agent}" + (f"-charged-to-{cost_center}" if cost_center else ""))


def test_the_gateways_headers_give_topic_score_model_and_fallback():
    matched = modelproxy.read_headers(MATCHED)
    assert (matched["topic"], matched["score"], matched["provider"], matched["model"], matched["fallback"]) == ("pennmed-phi", 0.65, "azureopenai", "gpt-5-mini", False)
    fell_back = modelproxy.read_headers(FELL_BACK)
    assert fell_back["fallback"] is True and fell_back["topic"] == "" and fell_back["score"] == 0.28
    assert modelproxy.read_headers({})["score"] is None


def test_route_label_is_the_route_named_in_api_manager():
    assert modelproxy.route_label(modelproxy.PHI_ROUTER, {"provider": "azureopenai"}) == "PHI-approved deployment"
    assert modelproxy.route_label(modelproxy.TASK_ROUTER, {"provider": "openai"}) == "Basic tasks"
    assert modelproxy.route_label(modelproxy.WALLET_PROXY, {"provider": "openai"}) == ""


def gateway(replies):
    """A stand-in gateway that answers each call with the next (status, headers, body)."""
    seen = []

    def handle(request):
        seen.append(request)
        status, headers, body = replies[min(len(seen), len(replies)) - 1]
        return httpx.Response(status, headers=headers, json=body)
    return httpx.Client(transport=httpx.MockTransport(handle)), seen


def test_ask_sends_the_agents_token_and_reports_what_the_gateway_said():
    client, seen = gateway([(200, MATCHED, {"choices": [{"message": {"content": "Dear Dr. Lee"}}], "usage": {"total_tokens": 321}})])
    result = modelproxy.ask(modelproxy.PHI_ROUTER, "Patient A, MRN 1", client=client)
    assert seen[0].url.path == "/pennmed-phi-router/chat/completions" and seen[0].headers["authorization"] == "Bearer token-for-scheduling-agent"
    assert result["ok"] and result["topic"] == "pennmed-phi" and result["answer"] == "Dear Dr. Lee" and result["tokens"] == 321


def test_spend_is_charged_to_a_cost_center_and_stops_at_the_first_429(monkeypatch):
    name = modelproxy.wallet_name("CC-1001")
    client, seen = gateway([(200, {"x-model-wallet-selected": name}, {"choices": [{"message": {"content": "ok"}}], "usage": {"total_tokens": 500}}),
                            (429, {"x-model-wallet-selected": name, "retry-after": "86400"}, {"error": "token rate limit exceeded"})])
    monkeypatch.setattr(modelproxy.httpx, "Client", lambda: client)
    made = modelproxy.spend("CC-1001", calls=6)
    assert [m["http"] for m in made] == [200, 429] and len(seen) == 2
    assert made[-1]["wallet"] == name and made[-1]["cost_center"] == "CC-1001" and "token rate limit" in made[-1]["error"]
    assert seen[0].headers["authorization"] == f"Bearer token-for-{modelproxy.WALLET_AGENT}-charged-to-CC-1001"


def test_the_token_carries_what_the_work_is_charged_to(monkeypatch, tmp_path):
    import jwt

    monkeypatch.undo()
    monkeypatch.setattr(modelproxy.apilane, "KEY_FILE", tmp_path / "key.pem")
    claims = jwt.decode(modelproxy.token("outreach-agent", cost_center="RF-2001"), options={"verify_signature": False})
    assert claims["cost_center"] == "RF-2001" and claims["sub"] == "agent:outreach-agent" and claims["aud"] == modelproxy.AUDIENCE
    assert "cost_center" not in jwt.decode(modelproxy.token("outreach-agent"), options={"verify_signature": False})


def test_each_cost_center_has_a_wallet_matched_on_the_cost_center_claim():
    assert list(modelproxy.COST_CENTERS) == ["CC-1001", "RF-2001"] and modelproxy.STOPS == "CC-1001"
    body = modelproxy.wallet_body(42, 0.002, "CC-1001")
    assert body["predicates"] == [{"type": "jwtClaim", "claim": "cost_center", "values": ["CC-1001"]}] and body["scope"] == {"apiInstanceIds": [42]}
    assert body["name"] == "pennmed-cc-1001-wallet" and modelproxy.wallet_body(42, 1, "RF-2001", "w-2")["name"] == "w-2"
    assert body["limits"][0]["value"] == 0.002 and body["limits"][0]["timeWindow"] == "day"
    seen = modelproxy.describe_wallet({"id": "w", "name": body["name"], "status": "active", "syncStatus": "synced", "version": 3, "predicates": body["predicates"],
                                       "actions": {"tokenRateLimits": [{"limit": 8000, "costLimit": 0.002, "timeWindow": "day", "model": "gpt-5-mini"}]}})
    assert (seen["dollars"], seen["tokens"], seen["cost_center"], seen["kind"], seen["claims"]) == (0.002, 8000, "CC-1001", "cost center", ["cost_center = CC-1001"])


def test_semantic_routes_sit_on_different_providers_and_the_proxy_names_its_fallback():
    for spec in modelproxy.ROUTERS.values():
        assert len({provider for _t, _l, provider, _m in spec["routes"]}) == len(spec["routes"])
        assert spec["fallback"] in [label for _t, label, _p, _m in spec["routes"]]
    azure = modelproxy_setup.route("Complex tasks", "azureopenai", "gpt-5-mini", "k", "topic-1")
    assert azure["upstreams"][0]["llmConfigs"]["fields"]["deploymentId"] == "gpt-5-mini" and azure["upstreams"][0]["llmConfigs"]["promptTopicIDs"] == ["topic-1"]
    body = modelproxy_setup.proxy_body("p", "env", {"id": "g", "name": "gw"}, [azure], {"routingType": "semantic-based"}, "svc")
    assert body["endpoint"]["type"] == "llm" and body["metadata"]["semanticServiceConfigId"] == "svc" and body["deployment"]["targetId"] == "g"
    assert modelproxy_setup.token_policy()["configurationData"]["supportedAudiences"] == modelproxy.AUDIENCE


@pytest.mark.django_db
def test_page_shows_both_routers_and_says_so_when_there_is_no_anypoint_sign_in(client):
    page = client.get("/gateway/models/").content.decode()
    assert "PHI or not" in page and "Basic or complex" in page and "pennmed-phi-router" in page
    assert "no Anypoint sign-in" in page


@pytest.mark.django_db
def test_sending_a_prompt_records_where_the_gateway_routed_it(client, monkeypatch):
    monkeypatch.setattr(modelproxy, "ask", lambda proxy, prompt, **k: {"proxy": proxy, "prompt": prompt, "agent": "scheduling-agent", "http": 200, "ok": True, "seconds": 1.2,
                                                                      "at": "10:00:00", "error": "", "answer": "Visiting hours are 9 to 8.", "tokens": 40, **modelproxy.read_headers(FELL_BACK)})
    reply = client.post("/gateway/models/route", {"proxy": modelproxy.TASK_ROUTER, "prompt": "What does BP stand for?"}).content.decode()
    assert "What does BP stand for?" in reply and "fallback route" in reply and "Basic tasks" in reply
    assert client.post("/gateway/models/route", {"proxy": "not-a-proxy", "prompt": "x"}).status_code == 200 and len(modelproxy.history()) == 1
    assert client.post("/gateway/models/spend", {"cost_center": "not-one"}).status_code == 200 and len(modelproxy.history()) == 1


@pytest.mark.django_db
def test_budget_change_is_refused_plainly_without_a_sign_in(client):
    assert "no Anypoint sign-in" in client.post("/gateway/models/budget", {"to": "raised"}).content.decode()


@pytest.mark.django_db
def test_pages_link_to_where_each_thing_is_configured_in_anypoint(client, monkeypatch):
    from demo import consolelinks, modelproxy, seed

    seed.seed()
    monkeypatch.setattr(consolelinks, "FILE", consolelinks.FILE.with_name("no-such-file.json"))
    monkeypatch.setitem(consolelinks._seen, "at", 0.0)
    page = client.get("/gateway/models/").content.decode()                       # no sign-in: only the links that need no instance id
    assert "Configured in Anypoint" in page and f"omni.mulesoft.com/llms/{modelproxy.PHI_ROUTER}?org=" in page and "/api-message-logs" not in page
    known = {"instances": {modelproxy.PHI_ROUTER: 11, modelproxy.WALLET_PROXY: 13, consolelinks.FHIR: 14, consolelinks.OUTREACH: 15, "outreach_llm_connection": 16}, "env": "env-1", "domain": "dom"}
    monkeypatch.setattr(consolelinks, "lookup", lambda: known)
    page = client.get("/gateway/models/").content.decode()
    assert f"omni.mulesoft.com/llms/{modelproxy.PHI_ROUTER}?org=" in page and "#policies" in page          # policies are linked in the newer console
    assert "/apimanager/dom/#/organizations/" in page and "/environments/env-1/apis/13/api-message-logs" in page   # what it lacks stays in API Manager, and says so
    assert "api-policies" not in page and "(API Manager)" in page
    console = client.get("/gateway/console/").content.decode()
    assert "omni.mulesoft.com/apis/pennmed-sor-fhir-api/instances/14?org=" in console and "/apis/14/api-tiers" in console
    batch_page = client.get("/batch/").content.decode()
    assert "omni.mulesoft.com/agents/outreach_agent/instances/15?org=" in batch_page and "omni.mulesoft.com/llms/outreach_llm/instances/16?org=" in batch_page
    assert "/apis/15/api-contracts" in batch_page
    box = client.get("/gateway/models/console").content.decode()
    for asset in (modelproxy.PHI_ROUTER, modelproxy.TASK_ROUTER, modelproxy.WALLET_PROXY):
        assert f"omni.mulesoft.com/llms/{asset}?org=" in box
    assert "#monitoring" in box and "api-policies" not in box
    assert "Configured in Anypoint" not in client.get("/teams/").content.decode()   # a page that refers to no Anypoint configuration has no strip


@pytest.mark.django_db
def test_semantic_prompt_guard_section_shows_what_the_gateway_did(client, monkeypatch, tmp_path):
    from demo import modelproxy

    monkeypatch.setattr(modelproxy, "HISTORY_FILE", tmp_path / "model-proxy.json")
    answers = iter([{"http": 403, "ok": False, "error": "Prompt denied by the semantic guard"}, {"http": 200, "ok": True, "answer": "Bring your insurance card."}])
    monkeypatch.setattr(modelproxy, "ask", lambda proxy, prompt, **who: {"proxy": proxy, "prompt": prompt, "at": "10:00:00", "seconds": 0.4, "provider": "openai", "model": "gpt-4o-mini",
                                                                        "tokens": 0, "tokens_in": 0, "tokens_out": 0, "tokens_cached": 0, "retries": 0, "error": "", "answer": "", **who, **next(answers)})
    page = client.get("/gateway/models/").content.decode()
    assert "Semantic prompt guard" in page and modelproxy.GUARDED_PROXY in page and "Nothing sent yet" in page
    assert not any("ignore previous" in p.lower() or "email every patient" in p.lower() for p in modelproxy.GUARD_PROMPTS)   # the regex guard would not catch these
    refused = client.post("/gateway/models/guard", {"prompt": modelproxy.GUARD_PROMPTS[0]}).content.decode()
    assert "403 refused" in refused and "Prompt denied by the semantic guard" in refused
    answered = client.post("/gateway/models/guard", {"prompt": modelproxy.GUARD_PROMPTS[2]}).content.decode()
    assert "200 answered" in answered and "403 refused" in answered                                                           # the newest first, the earlier one kept
