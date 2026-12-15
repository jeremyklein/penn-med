"""Builds the three model proxies, the semantic service, its topics and the model wallet in API Manager.

There is no documented API for model proxies or wallets, so these are the calls the API Manager console makes.
Everything is created beside what already runs: nothing existing is changed, and a thing that already exists by
name is left as it is. The model key and the upstream come from the environment and are never printed.
"""

import json
import os
import pathlib

from . import apilane, modelproxy
from .apimanager import ORG, Anypoint, Failed

TOPICS_FILE = pathlib.Path(__file__).with_name("modelproxy_topics.json")
UPSTREAM = os.environ.get("MODEL_UPSTREAM_HOST", "https://azure-openai-proxy-v2-gw1klw.jn535o.usa-e1.cloudhub.io").rstrip("/") + "/"
GATEWAY_NAME = os.environ.get("MODEL_PROXY_GATEWAY_NAME", "agent-shared-network-gw")
EMBEDDING_MODEL, SEMANTIC_SERVICE, THRESHOLD = "text-embedding-3-small", "pennmed-semantic-service", 0.5
POLICY_GROUP = "68ef9520-24e9-4cf2-b2f5-620025690913"


def _key() -> str:
    key = os.environ.get("AOAI_PROXY_TOKEN", "")
    if not key:
        raise Failed("AOAI_PROXY_TOKEN is not set, so the model routes would have no key.")
    return key


def route(label: str, provider: str, model: str, key: str, topic_id: str = "") -> dict:
    """One route. Two semantic routes must be on different providers: the gateway tells routes apart by provider."""
    if provider == "azureopenai":
        config = {"provider": provider, "model": model, "format": "OpenAI", "keys": {"apiKey": key}, "fields": {"deploymentId": model, "azureApiVersion": "2024-10-21"}}
        uri = UPSTREAM
    else:
        config, uri = {"provider": provider, "model": model, "format": "OpenAI", "keys": {"key": key}}, UPSTREAM + "openai/v1/"
    if topic_id:
        config["promptTopicIDs"] = [topic_id]
    return {"label": label, "upstreams": [{"weight": 100, "uri": uri, "label": provider, "llmConfigs": config}], "rules": {"headers": {"x-routing-header": provider}}}


def proxy_body(asset: str, env: str, gateway: dict, routes: list[dict], routing: dict, semantic_service: str = "") -> dict:
    metadata = {"globalRouting": {"llmConfigs": routing}}
    if semantic_service:
        metadata["semanticServiceConfigId"] = semantic_service
    return {"technology": "flexGateway", "approvalMethod": None, "providerId": None, "endpointUri": f"{modelproxy.GATEWAY}/{asset}",
            "endpoint": {"deploymentType": "HY", "muleVersion4OrAbove": None, "type": "llm", "isCloudHub": None, "proxyUri": f"http://0.0.0.0:8081/{asset}",
                         "referencesUserDomain": None, "tlsContexts": {"inbound": None}},
            "metadata": metadata, "spec": {"assetId": asset, "groupId": ORG, "version": "1.0.0"}, "instanceLabel": asset, "routing": routes,
            "deployment": {"environmentId": env, "type": "HY", "expectedStatus": "deployed", "overwrite": False, "targetId": gateway["id"],
                           "targetName": gateway["name"], "gatewayVersion": "1.0.0"}}


def token_policy() -> dict:
    """JWT Validation for the demo's issuer, in place of Client ID Enforcement: a wallet matches on token claims."""
    config = {"jwtOrigin": "httpBearerAuthenticationHeader", "signingMethod": "rsa", "signingKeyLength": 256, "jwtKeyOrigin": "text", "textKey": apilane.public_key_text(),
              "jwtExpression": "#[attributes.headers['jwt']]", "jwksUrl": "http://your-jwks-service.example:80/base/path",
              "customKeyExpression": "#[authentication.properties['key_to_your_public_pem_certificate']]", "skipClientIdValidation": True,
              "clientIdExpression": "#[vars.claimSet.client_id]", "validateAudClaim": True, "mandatoryAudClaim": True, "supportedAudiences": modelproxy.AUDIENCE,
              "mandatoryExpClaim": True, "mandatoryNbfClaim": False, "validateCustomClaim": False}
    return {"configurationData": config, "pointcutData": None, "order": 2, "groupId": POLICY_GROUP, "assetId": "jwt-validation", "assetVersion": "0.12.0"}


def audit_policy() -> dict:
    """Message Logging: one line as a request arrives and one as the answer leaves, in the instance's own log in API Manager."""
    def item(name: str, message: str, first: bool) -> dict:
        return {"itemName": name, "itemData": {"message": message, "conditional": "#[true]", "category": apilane.AUDIT_CATEGORY, "level": "INFO",
                                               "firstSection": first, "secondSection": not first}}

    def header(name: str) -> str:
        return f"(attributes.headers['{name}'] default 'none')"
    request = f"#['pennmed-audit request client_id=' ++ {header('client_id')} ++ ' ' ++ attributes.method ++ ' ' ++ attributes.requestPath ++ ' traceparent=' ++ {header('traceparent')}]"
    response = ("#['pennmed-audit response status=' ++ (attributes.statusCode default 0) ++ ' agent=' ++ (authentication.properties.claims.sub default 'none')"
                " ++ ' cost_center=' ++ (authentication.properties.claims.cost_center default 'none')"
                f" ++ ' provider=' ++ {header('x-llm-proxy-llm-provider')} ++ ' model=' ++ {header('x-llm-proxy-llm-model')}"
                f" ++ ' wallet=' ++ {header('x-model-wallet-selected')} ++ ' correlation=' ++ {header('x-correlation-id')}]")
    return {"configurationData": {"loggingConfiguration": [item("request", request, True), item("response", response, False)]}, "pointcutData": None, "order": 1,
            "label": apilane.AUDIT_LABEL, "groupId": POLICY_GROUP, "assetId": "message-logging", "assetVersion": "2.1.1"}


def guard_policy(key: str, embeddings: list[str]) -> dict:
    """Semantic Prompt Guard: the gateway embeds each prompt and denies it above the threshold against the denied topic's examples."""
    config = {"openaiProvider": "openai", "openaiUrl": UPSTREAM + "openai/v1/embeddings", "openaiApiKey": key, "openaiEmbeddingModel": EMBEDDING_MODEL,
              "threshold": modelproxy.GUARD_THRESHOLD, "timeout": 10000, "denyTopics": [{"name": modelproxy.GUARD_TOPIC, "embeddings": json.dumps(embeddings)}]}
    return {"configurationData": config, "pointcutData": None, "groupId": POLICY_GROUP, "assetId": "semantic-prompt-guard-policy-openai", "assetVersion": "1.0.1"}


def embed(texts: list[str], key: str) -> list[str]:
    """The examples' embeddings in the form the gateway's policies store them: one base64 string of 32-bit floats for each example."""
    import httpx

    reply = httpx.post(UPSTREAM + "openai/v1/embeddings", json={"model": EMBEDDING_MODEL, "input": texts, "encoding_format": "base64"},
                       headers={"Authorization": f"Bearer {key}", "api-key": key}, timeout=60)
    if reply.status_code != 200:
        raise Failed(f"embeddings for the denied topic: {reply.status_code} {reply.text[:200].replace(key, '<key>')}")
    return [row["embedding"] for row in sorted(reply.json()["data"], key=lambda row: row["index"])]


class Builder:
    def __init__(self, say=print) -> None:
        self.ap, self.say = Anypoint(), say
        self.env = self.ap.env
        self.x = f"/apimanager/xapi/v1/organizations/{ORG}/environments/{self.env}"
        self.apis = f"/apimanager/api/v1/organizations/{ORG}/environments/{self.env}/apis"

    def _post(self, path: str, what: str, **kwargs) -> dict:
        reply = self.ap.http.post(path, **kwargs)
        if reply.status_code >= 300:
            raise Failed(f"{what}: {reply.status_code} {reply.text[:300].replace(os.environ.get('AOAI_PROXY_TOKEN') or '\0', '<key>')}")
        return reply.json()

    def gateway(self) -> dict:
        for target in self.ap.get(f"{self.x}/gateway-targets").get("rows", []):
            if target["name"] == GATEWAY_NAME:
                return target
        raise Failed(f"No gateway named '{GATEWAY_NAME}' in this environment.")

    def instances(self) -> dict:
        found = {}
        for asset in self.ap.get(self.apis, limit=100).get("assets", []):
            for api in asset.get("apis", []):
                found[api.get("instanceLabel") or asset.get("assetId")] = api["id"]
        return found

    def semantic_service(self) -> str:
        for service in self.ap.get(f"{self.x}/semantic-service-configs"):
            if service.get("label") == SEMANTIC_SERVICE:
                return service["id"]
        made = self._post(f"{self.x}/semantic-service-configs", "semantic service", json={
            "label": SEMANTIC_SERVICE, "serviceType": "basic", "provider": "openai",
            "config": {"authKey": _key(), "url": UPSTREAM + "openai/v1/embeddings", "model": EMBEDDING_MODEL}})
        self.say(f"semantic service {SEMANTIC_SERVICE}: created")
        return made["id"]

    def topics(self) -> dict:
        """Topics cannot be listed, so they are made once for each proxy build. Each is a name and example prompts."""
        made = {}
        for name, examples in json.loads(TOPICS_FILE.read_text()).items():
            made[name] = self._post(f"{self.x}/prompt-topics", f"topic {name}", json={"topicName": name, "utterances": "\n".join(examples)})["id"]
        return made

    def proxy(self, asset: str, title: str, routes: list[dict], routing: dict, semantic_service: str = "") -> int:
        if self.ap.http.get(f"/exchange/api/v2/assets/{ORG}/{asset}/1.0.0").status_code != 200:
            self._post(f"/exchange/api/v2/organizations/{ORG}/assets/{ORG}/{asset}/1.0.0", f"Exchange asset {asset}", headers={"x-sync-publication": "true"},
                       files={"type": (None, "llm"), "name": (None, title), "status": (None, "published"), "properties.apiVersion": (None, "v1"), "properties.platform": (None, "openai")})
        api_id = self._post(f"{self.x}/apis", f"model proxy {asset}", json=proxy_body(asset, self.env, self.gateway(), routes, routing, semantic_service))["id"]
        policies = self.ap.get(f"{self.apis}/{api_id}/policies")
        by_asset = {p["template"]["assetId"]: p for p in (policies.get("policies", policies) if isinstance(policies, dict) else policies)}
        self._post(f"{self.apis}/{api_id}/policies", f"JWT Validation on {asset}", json=token_policy())
        for off in ("client-id-enforcement", "dataweave-headers-transformation"):
            self.ap.http.patch(f"{self.apis}/{api_id}/policies/{by_asset[off]['policyId']}", json={"disabled": True})
        core = by_asset["llm-proxy-core"]
        self.ap.http.patch(f"{self.apis}/{api_id}/policies/{core['policyId']}",
                           json={"configurationData": {**core["configuration"], "clientId": "#[authentication.properties.claims.client_id]"}})
        self.say(f"model proxy {asset}: created as instance {api_id}, token validation on")
        return api_id

    def audit_log(self, api_id: int, name: str) -> None:
        """Add the logging policy where it is missing (a proxy built before this existed, or by hand)."""
        policies = self.ap.get(f"{self.apis}/{api_id}/policies")
        policies = policies.get("policies", policies) if isinstance(policies, dict) else policies
        if not any(p["template"]["assetId"] == "message-logging" for p in policies):
            self._post(f"{self.apis}/{api_id}/policies", f"Message Logging on {name}", json=audit_policy())
            self.say(f"model proxy {name}: request and response log lines on")

    def guarded(self, have: dict) -> int:
        """The proxy that shows the Semantic Prompt Guard, with the policy on it. Made once; the policy is added where it is missing."""
        key, name = _key(), modelproxy.GUARDED_PROXY
        if name not in have:
            have[name] = self.proxy(name, "Penn Medicine: semantic prompt guard", [route("General deployment", "openai", modelproxy.GUARD_MODEL, key)], {"routingType": "model-based"})
        policies = self.ap.get(f"{self.apis}/{have[name]}/policies")
        policies = policies.get("policies", policies) if isinstance(policies, dict) else policies
        if not any(p["template"]["assetId"].startswith("semantic-prompt-guard") for p in policies):
            self._post(f"{self.apis}/{have[name]}/policies", f"Semantic Prompt Guard on {name}", json=guard_policy(key, embed(modelproxy.GUARD_EXAMPLES, key)))
            self.say(f"model proxy {name}: semantic prompt guard on, {len(modelproxy.GUARD_EXAMPLES)} denied examples, threshold {modelproxy.GUARD_THRESHOLD}")
        return have[name]

    def wallets(self, api_id: int) -> None:
        """One wallet for each of Penn Medicine's cost centers, matched on the token's cost_center claim."""
        have = self.ap.get(f"{self.x}/client-keys").get("data", [])
        for cost_center, spec in modelproxy.COST_CENTERS.items():
            if not any(w.get("name", "").startswith(modelproxy.wallet_name(cost_center)) for w in have):
                self._post(f"{self.x}/client-keys", f"model wallet for {cost_center}", json=modelproxy.wallet_body(api_id, spec["budget"], cost_center))
                self.say(f"model wallet for {cost_center}: created, ${spec['budget']:g} a day")

    def build(self) -> dict:
        have, key = self.instances(), _key()
        if modelproxy.WALLET_PROXY not in have:
            have[modelproxy.WALLET_PROXY] = self.proxy(modelproxy.WALLET_PROXY, "Penn Medicine model proxy", [route("Azure OpenAI GPT-5 mini", "openai", modelproxy.WALLET_MODEL, key)],
                                                      {"routingType": "model-based"})
        self.wallets(have[modelproxy.WALLET_PROXY])
        missing = [name for name in modelproxy.ROUTERS if name not in have]
        if missing:
            service, topics = self.semantic_service(), self.topics()
            for name in missing:
                spec = modelproxy.ROUTERS[name]
                routes = [route(label, provider, model, key, topics[topic]) for topic, label, provider, model in spec["routes"]]
                fallback_model = next(model for _t, label, _p, model in spec["routes"] if label == spec["fallback"])
                routing = {"routingType": "semantic-based", "fallbackRoute": spec["fallback"], "fallbackModel": fallback_model, "fallbackThreshold": THRESHOLD}
                have[name] = self.proxy(name, f"Penn Medicine: {spec['title']}", routes, routing, service)
        self.guarded(have)
        built = {name: have[name] for name in (modelproxy.WALLET_PROXY, *modelproxy.ROUTERS, modelproxy.GUARDED_PROXY)}
        for name, api_id in built.items():
            self.audit_log(api_id, name)
        return built
