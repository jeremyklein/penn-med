"""Publish the system-of-record FHIR API on Omni Gateway and register followup-agent as its client.

Everything Scenario 2 shows is configured here, in Anypoint, and nowhere else:

    Exchange        asset pennmed-sor-fhir-api (http-api); client application pennmed-followup-agent
    API Manager     API instance on the Omni Gateway that already hosts the agent networks
                    SLA tier followup-low (the per-agent quota); the application's contract on that tier
    Policies        Client ID Enforcement, SLA-based rate limiting, JWT Validation (twice: every FHIR call, and
                    write methods), Header Injection (the system of record's key), Message Logging

`setup` is safe to run again: it finds what exists and brings it to the wanted state (for example a new tunnel
address or a different quota). Used by scripts/anypoint_api_gateway.py; tests drive it with a faked Anypoint.
"""

import json
import re
import time

from . import apilane
from .apimanager import ORG, Anypoint, Failed

POLICY_GROUP = "68ef9520-24e9-4cf2-b2f5-620025690913"
ASSET_VERSION = "1.0.0"
TIER = "followup-low"
AGENT_ASSET = "followup-agent"   # the agent's own record in the registry (type agent), listed with the other scenarios' agents
AGENT_DESCRIPTION = ("Scheduled agent, no person behind it. Reads appointments and due patients' records through the system-of-record FHIR API; never writes. "
                     "Runs outside Anypoint as client application pennmed-followup-agent, under a contract on pennmed-sor-fhir-api.")   # 256 characters at most
AGENT_TAGS = ("owner: Owner One", "risk tier: Medium", "lifecycle: production", "cost center: CC-1001", "runs outside Anypoint")
FHIR_PATHS = "(.*/)?fhir/.*"  # Flex matches the path after the base path, which has no leading slash: ".*/fhir/.*" matched nothing
EXPR_ID = "#[attributes.headers['client_id']]"
EXPR_SECRET = "#[attributes.headers['client_secret']]"
# Policy definition versions: first the one the Flex implementation is built against, then newer ones.
VERSIONS = {"client-id-enforcement": ["1.3.2", "1.3.4"], "rate-limiting-sla-based": ["1.4.0", "1.4.1"], "jwt-validation": ["0.12.0"],
            "header-injection": ["1.3.1", "1.3.3"], "message-logging": ["2.1.1"]}


def _jwt(custom_claims: list[dict]) -> dict:
    """JWT Validation wants the fields of key origins not chosen present (default text), but refuses the claim lists unless claims are validated."""
    config = {"jwtOrigin": "httpBearerAuthenticationHeader", "signingMethod": "rsa", "signingKeyLength": 256, "jwtKeyOrigin": "text",
              "textKey": apilane.public_key_text(), "jwtExpression": "#[attributes.headers['jwt']]",
              "jwksUrl": "http://your-jwks-service.example:80/base/path", "customKeyExpression": "#[authentication.properties['key_to_your_public_pem_certificate']]",
              "clientIdExpression": "#[vars.claimSet.client_id]", "skipClientIdValidation": True, "validateAudClaim": True, "mandatoryAudClaim": True,
              "supportedAudiences": apilane.AUDIENCE, "mandatoryExpClaim": True, "mandatoryNbfClaim": False, "validateCustomClaim": bool(custom_claims)}
    if custom_claims:
        config["mandatoryCustomClaims"] = custom_claims
    return config


def wanted_policies(split_write_rule: bool = True) -> list[dict]:
    """The policies, in the order the gateway runs them. `label` is how a later run finds its own policy again."""
    policies = [
        {"label": apilane.AUDIT_LABEL, "assetId": "message-logging", "optional": True, "pointcut": None, "what": "Message Logging: a line as each request arrives and one as its response leaves",
         "config": apilane.audit_log_config(apilane.AUDIT_API_RESPONSE)},
        {"label": "pennmed-registered-agent", "assetId": "client-id-enforcement", "pointcut": None, "what": "Only a client application with an approved contract gets in",
         "config": {"credentialsOriginHasHttpBasicAuthenticationHeader": "customExpression", "clientIdExpression": EXPR_ID, "clientSecretExpression": EXPR_SECRET}},
        {"label": "pennmed-agent-quota", "assetId": "rate-limiting-sla-based", "pointcut": None, "what": "The quota of the contract's SLA tier, per agent",
         "config": {"clientIdExpression": EXPR_ID, "clientSecretExpression": EXPR_SECRET, "exposeHeaders": True, "clusterizable": True,  # one counter shared by the gateway's replicas; per-replica counting let 24 through a 20 tier
                     "blockOnUnknownQuota": True}},
    ]
    write = {"key": apilane.WRITE_CLAIM, "value": "true"}
    if split_write_rule:
        policies += [
            {"label": "pennmed-api-token", "assetId": "jwt-validation", "pointcut": [{"methodRegex": ".*", "uriTemplateRegex": FHIR_PATHS}],
             "what": "A valid 120-second token for this API on every FHIR call", "config": _jwt([])},
            {"label": "pennmed-write-scope", "assetId": "jwt-validation", "duplicate": True, "pointcut": [{"methodRegex": "POST|PUT|PATCH|DELETE", "uriTemplateRegex": FHIR_PATHS}],
             "what": "Write methods need a token minted for a grant with write access", "config": _jwt([write])},
        ]
    else:  # one policy doing both, for an org where a policy cannot be applied twice
        both = {"key": apilane.WRITE_CLAIM, "value": f"#[attributes.method == 'GET' or vars.claimSet.{apilane.WRITE_CLAIM} == 'true']"}
        policies.append({"label": "pennmed-api-token", "assetId": "jwt-validation", "pointcut": [{"methodRegex": ".*", "uriTemplateRegex": FHIR_PATHS}],
                         "what": "A valid 120-second token on every FHIR call; write methods need write access", "config": _jwt([both])})
    policies.append({"label": "pennmed-sor-key", "assetId": "header-injection", "pointcut": None, "what": "Adds the system of record's key; agents never hold it",
                     "config": {"inboundHeaders": [{"key": apilane.KEY_HEADER, "value": apilane.gateway_key()}], "outboundHeaders": []}})
    return policies


class Gateway:
    """The steps of the setup, each one idempotent, against one signed-in Anypoint client."""

    def __init__(self, ap: Anypoint, say=print):
        self.ap, self.say = ap, say
        self.apis = f"/apimanager/api/v1/organizations/{ORG}/environments/{ap.env}/apis"

    def call(self, method: str, path: str, what: str, body: dict | None = None, ok=(200, 201, 202, 204), **kwargs):
        reply = self.ap.http.request(method, path, json=body, **kwargs)
        if reply.status_code not in ok:
            raise Failed(f"{what}: HTTP {reply.status_code} {method} {path}\n{reply.text[:600]}")
        return reply.json() if reply.text.strip().startswith(("{", "[")) else {}

    # -- where to deploy: copy the listener and target from an instance already running on the gateway --
    def template(self) -> dict:
        flex = [i for i in self.ap.instances() if i["assetId"] != apilane.ASSET_ID and (i.get("technology") or "").lower().startswith("flex")]
        if not flex:
            raise Failed("No Omni Gateway API instance found in this environment to copy the gateway target from. Deploy an agent network first.")
        chosen = next((i for i in flex if i["assetId"] == "outreach_agent"), flex[0])
        detail = self.ap.get(f"{self.apis}/{chosen['id']}")
        deployment = detail.get("deployment") or {}
        if not deployment.get("targetId"):
            raise Failed(f"Instance {chosen['assetId']} has no gateway target; cannot tell where to deploy.")
        proxy = (detail.get("endpoint") or {}).get("proxyUri") or "http://0.0.0.0:8081/"
        listener = proxy.split("://", 1)[0] + "://" + proxy.split("://", 1)[1].split("/", 1)[0]
        return {"listener": listener, "deployment": deployment, "copied_from": chosen["assetId"]}

    def agent_asset(self) -> None:
        """followup-agent as an agent in the registry, beside the agents of the other scenarios. It runs outside Anypoint, so the
        record says so; what it may reach is still the client application's contract."""
        if self.ap.http.get(f"/exchange/api/v2/assets/{ORG}/{AGENT_ASSET}").status_code == 200:
            return self.say(f"Registry agent {AGENT_ASSET}: exists")
        meta = {"platform": "other", "protocol": "other", "kind": "agent", "name": AGENT_ASSET, "description": AGENT_DESCRIPTION}
        reply = self.ap.http.post(f"/exchange/api/v2/organizations/{ORG}/assets/{ORG}/{AGENT_ASSET}/1.0.0", headers={"x-sync-publication": "true"},
                                  files={"name": (None, AGENT_ASSET), "type": (None, "agent"), "description": (None, AGENT_DESCRIPTION),
                                         "files.agent-metadata.json": ("agent-metadata.json", json.dumps(meta), "application/json")})
        if reply.status_code >= 300:
            raise Failed(f"publish registry agent: HTTP {reply.status_code}\n{reply.text[:600]}")
        self.ap.http.put(f"/exchange/api/v2/assets/{ORG}/{AGENT_ASSET}/1.0.0/tags", json=[{"value": tag} for tag in AGENT_TAGS])
        self.say(f"Registry agent {AGENT_ASSET}: published")

    def asset(self) -> None:
        found = self.ap.http.get(f"/exchange/api/v2/assets/{ORG}/{apilane.ASSET_ID}")
        if found.status_code == 200:
            return self.say(f"Exchange asset {apilane.ASSET_ID}: exists")
        reply = self.ap.http.post(f"/exchange/api/v2/organizations/{ORG}/assets/{ORG}/{apilane.ASSET_ID}/{ASSET_VERSION}", headers={"x-sync-publication": "true"},
                                  files={"name": (None, "Penn Medicine system-of-record FHIR API"), "type": (None, "http-api"), "properties.apiVersion": (None, "v1"),
                                         "description": (None, "FHIR R4 subset of the system of record (Patient, Appointment). Reached by agents only through Omni Gateway.")})
        if reply.status_code >= 300:
            raise Failed(f"publish Exchange asset: HTTP {reply.status_code}\n{reply.text[:600]}")
        self.say(f"Exchange asset {apilane.ASSET_ID}: published")

    def instance(self, upstream: str, template: dict) -> dict:
        proxy = f"{template['listener']}{apilane.BASE_PATH}"
        existing = [i for i in self.ap.instances() if i["assetId"] == apilane.ASSET_ID]
        if existing:
            detail = self.ap.get(f"{self.apis}/{existing[0]['id']}")
            endpoint = detail.get("endpoint") or {}
            if endpoint.get("uri") != upstream or endpoint.get("proxyUri") != proxy:
                self.call("PATCH", f"{self.apis}/{detail['id']}", "point the instance at the new upstream", {"endpoint": {**endpoint, "uri": upstream, "proxyUri": proxy}})
                self.say(f"API instance {detail['id']}: upstream changed to {upstream}")
            else:
                self.say(f"API instance {detail['id']}: exists")
        else:
            detail = self.call("POST", self.apis, "create API instance", {
                "technology": "flexGateway", "spec": {"groupId": ORG, "assetId": apilane.ASSET_ID, "version": ASSET_VERSION},
                "endpoint": {"deploymentType": "HY", "type": "http", "uri": upstream, "proxyUri": proxy, "isCloudHub": None},
                "instanceLabel": apilane.ASSET_ID})
            self.say(f"API instance {detail['id']}: created on {proxy}")
        if not (detail.get("deployment") or {}).get("targetId"):
            target = template["deployment"]
            body = {"type": target.get("type") or "HY", "targetId": target["targetId"], "targetName": target.get("targetName"),
                    "gatewayVersion": target.get("gatewayVersion"), "environmentId": self.ap.env}
            self.call("POST", f"/proxies/xapi/v1/organizations/{ORG}/environments/{self.ap.env}/apis/{detail['id']}/deployments", "deploy to the gateway",
                      {k: v for k, v in body.items() if v})
            self.say(f"API instance {detail['id']}: deployed to gateway {target.get('targetName') or target['targetId']}")
        return detail

    def route(self, api_id: int, upstream: str) -> None:
        """Flex forwards to the instance's upstream records, not to endpoint.uri: changing only the endpoint leaves
        the gateway calling the old address. Bring every upstream record to the wanted address."""
        reply = self.ap.http.get(f"{self.apis}/{api_id}/upstreams")
        if reply.status_code == 404:
            return self.say(f"API instance {api_id}: no upstream records to check")
        self.ap.check(reply, "list the instance's upstreams")
        data = reply.json()
        listed = data.get("upstreams", []) if isinstance(data, dict) else data
        for record in listed:
            if (record.get("uri") or "").rstrip("/") == upstream.rstrip("/"):
                self.say(f"Upstream {record['id']}: already {upstream}")
                continue
            self.call("PATCH", f"{self.apis}/{api_id}/upstreams/{record['id']}", "point the upstream at the new address", {"uri": upstream})
            self.say(f"Upstream {record['id']}: changed from {record.get('uri')} to {upstream}")
        if not listed:
            self.say(f"API instance {api_id}: lists no upstream records")

    def tier(self, api_id: int, limit: int, window_s: int) -> dict:
        body = {"name": TIER, "description": "followup-agent: read-only follow-up checks. Low on purpose.", "status": "ACTIVE", "autoApprove": True,
                "limits": [{"visible": True, "maximumRequests": limit, "timePeriodInMilliseconds": window_s * 1000}]}
        tiers = self.ap.get(f"{self.apis}/{api_id}/tiers").get("tiers", [])
        mine = next((t for t in tiers if t.get("name") == TIER), None)
        if mine is None:
            mine = self.call("POST", f"{self.apis}/{api_id}/tiers", "create SLA tier", body)
            self.say(f"SLA tier {TIER}: created, {limit} requests per {window_s} s")
        elif mine.get("limits") != body["limits"]:
            self.call("PUT", f"{self.apis}/{api_id}/tiers/{mine['id']}", "change SLA tier", body)
            self.say(f"SLA tier {TIER}: changed to {limit} requests per {window_s} s")
        else:
            self.say(f"SLA tier {TIER}: exists")
        return {"id": mine["id"], "name": TIER, "limit": limit, "window_s": window_s}

    def policies(self, api_id: int) -> list[dict]:
        path = f"{self.apis}/{api_id}/policies"
        listed = self.ap.get(path)
        applied = listed.get("policies", []) if isinstance(listed, dict) else listed
        applied = [{**p, "assetId": p.get("assetId") or (p.get("template") or {}).get("assetId")} for p in applied]
        by_label = {p.get("label"): p for p in applied if p.get("label")}
        wanted, done = wanted_policies(split_write_rule=True), []
        position = 0
        while position < len(wanted):
            policy = wanted[position]
            position += 1
            body = {"groupId": POLICY_GROUP, "assetId": policy["assetId"], "configurationData": policy["config"], "pointcutData": policy["pointcut"],
                    "label": policy["label"], "order": position}
            have = by_label.get(policy["label"]) or (None if policy.get("duplicate") else next((p for p in applied if p.get("assetId") == policy["assetId"] and not p.get("label")), None))
            try:
                if have:
                    policy_id = have.get("id") or have.get("policyId")
                    version = have.get("assetVersion") or (have.get("template") or {}).get("assetVersion") or (have.get("implementationAsset") or {}).get("version")
                    if not policy_id:
                        raise Failed(f"update policy {policy['label']}: no id in what Anypoint listed; it has {sorted(have)}")
                    self.call("PATCH", f"{path}/{policy_id}", f"update policy {policy['label']}", {**body, **({"assetVersion": version} if version else {})})
                    self.say(f"Policy {policy['label']} ({policy['assetId']} {version}): updated")
                else:
                    version = self._apply(path, policy, body)
            except Failed as problem:
                if policy.get("duplicate"):
                    # This org will not take JWT Validation twice: fold the write rule into the one policy instead.
                    self.say(f"Policy {policy['label']}: a second JWT Validation was not accepted; using one policy with a method rule instead")
                    wanted = wanted_policies(split_write_rule=False)
                    position = next(i for i, p in enumerate(wanted) if p["label"] == "pennmed-api-token")
                    by_label = {p.get("label"): p for p in (self.ap.get(path).get("policies", []))}
                    done = [d for d in done if d["label"] != "pennmed-api-token"]
                    continue
                if policy.get("optional"):
                    self.say(f"Policy {policy['label']}: not applied (optional): {str(problem).splitlines()[0]}")
                    continue
                raise
            done.append({"label": policy["label"], "policy": policy["assetId"], "version": version, "what": policy["what"],
                         "applies_to": "all resources" if not policy["pointcut"] else f"{policy['pointcut'][0]['methodRegex']} {policy['pointcut'][0]['uriTemplateRegex']}"})
        return done

    def _apply(self, path: str, policy: dict, body: dict) -> str:
        problems = []
        for version in VERSIONS[policy["assetId"]]:
            reply = self.ap.http.post(path, json={**body, "assetVersion": version}, params={"allowDuplicated": "true"} if policy.get("duplicate") else None)
            if reply.status_code == 409 and "allowDuplicated" in reply.text and not policy.get("duplicate"):
                # Anypoint sees an overlap with a policy already applied (SLA rate limiting also checks the client): we do want both.
                reply = self.ap.http.post(path, json={**body, "assetVersion": version}, params={"allowDuplicated": "true"})
            if reply.status_code < 300:
                self.say(f"Policy {policy['label']} ({policy['assetId']} {version}): applied")
                return version
            named = sorted(set(re.findall(r'"(?:unevaluatedProperty|missingProperty|additionalProperty)":"([^"]+)"', reply.text)))
            problems.append(f"{version}: HTTP {reply.status_code} {('fields: ' + ', '.join(named) + ' ') if named else ''}{reply.text[:400]}")
        raise Failed(f"apply policy {policy['label']}: " + " | ".join(problems))

    def application(self, api_id: int, description: str) -> dict:
        name = apilane.application_name()
        found = self.ap.get(f"/exchange/api/v2/organizations/{ORG}/applications", query=name, limit=50)
        found = found if isinstance(found, list) else found.get("applications", [])
        app = next((a for a in found if a.get("name") == name), None)
        if app is None:
            app = self.call("POST", f"/exchange/api/v2/organizations/{ORG}/applications", "create client application",
                            {"name": name, "description": description, "url": "", "redirectUri": [], "grantTypes": [], "apiEndpoints": False}, params={"apiInstanceId": api_id})
            self.say(f"Client application {name}: created")
        else:
            app = {**app, **self.ap.get(f"/exchange/api/v2/organizations/{ORG}/applications/{app['id']}")}
            self.say(f"Client application {name}: exists")
        if not app.get("clientSecret"):
            raise Failed(f"Anypoint did not return the secret of application '{name}'. Run `teardown`, then `setup` again, so a new application is created.")
        return app

    def contract(self, inst: dict, app: dict, tier: dict) -> dict:
        existing = next((c for c in self.ap.contracts(inst["id"]) if c.get("application", {}).get("name") == app["name"]), None)
        if existing is None:
            self.call("POST", f"/exchange/api/v2/organizations/{ORG}/applications/{app['id']}/contracts", "request access (contract)", {
                "apiId": str(inst["id"]), "environmentId": self.ap.env, "instanceType": "api", "acceptedTerms": True, "organizationId": ORG,
                "groupId": inst.get("groupId") or ORG, "assetId": apilane.ASSET_ID, "version": inst.get("assetVersion") or ASSET_VERSION,
                "productAPIVersion": inst.get("productVersion") or "v1", "versionGroup": inst.get("productVersion") or "v1", "requestedTierId": tier["id"]})
            existing = self.ap.contract(inst["id"], app["name"])
            self.say(f"Contract of {app['name']} on tier {tier['name']}: created, {existing.get('status')}")
        else:
            self.say(f"Contract of {app['name']}: exists, {existing.get('status')}")
        if existing.get("status") != "APPROVED":
            self.ap.set_contract(inst["id"], existing["id"], "restore")
            existing = self.ap.contract(inst["id"], app["name"])
            self.say(f"Contract of {app['name']}: now {existing.get('status')}")
        if (existing.get("tier") or {}).get("id") not in (None, tier["id"]):
            self.call("PATCH", f"{self.apis}/{inst['id']}/contracts/{existing['id']}", "move the contract to the tier", {"tierId": tier["id"]})
        return existing


def console_url(ap: Anypoint, api_id: int) -> str:
    """The API instance's page in API Manager, in the form the Anypoint console itself links to (the old .../settings form answers 404)."""
    try:
        domain = ap.get("/accounts/api/me")["user"]["organization"]["domain"] + "/"
    except (Failed, KeyError, TypeError):
        domain = ""
    return f"https://anypoint.mulesoft.com/apimanager/{domain}#/organizations/{ORG}/environments/{ap.env}/apis/{api_id}/api-settings"


def setup(ap: Anypoint, upstream: str, gateway_host: str, record: dict, limit: int, window_s: int, say=print) -> dict:
    """Bring Anypoint to the wanted state and return what was read back (no secrets in it)."""
    gw = Gateway(ap, say)
    template = gw.template()
    gw.asset()
    gw.agent_asset()
    # Flex joins the upstream address and the rest of the path as text, so the address must end in a slash ("/sor" + "oauth/token" was "/soroauth/token").
    inst = gw.instance(upstream.rstrip("/") + "/", template)
    gw.route(inst["id"], upstream.rstrip("/") + "/")
    tier = gw.tier(inst["id"], limit, window_s)
    policies = gw.policies(inst["id"])
    description = (f"Scheduled agent, no person behind it. Owner: {record['owner']} · Risk tier: {record['risk_tier']} · Lifecycle: {record['lifecycle']} · "
                   f"Cost center: {record['cost_center']} · Grant: read Patient and Appointment through {apilane.ASSET_ID}; no write.")
    app = gw.application(inst["id"], description)
    contract = gw.contract(inst, app, tier)
    target = template["deployment"]
    snapshot = {
        "read_back_at": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "organization": ORG, "environment": ap.env,
        "gateway": {"name": target.get("targetName") or target.get("targetId"), "id": target.get("targetId"), "version": target.get("gatewayVersion")},
        "gateway_url": f"https://{gateway_host}{apilane.BASE_PATH}", "upstream_url": upstream,
        "instance": {"id": inst["id"], "asset": apilane.ASSET_ID, "version": ASSET_VERSION, "base_path": apilane.BASE_PATH,
                     "console": console_url(ap, inst["id"])},
        "tier": tier, "policies": policies,
        "application": {"id": app["id"], "name": app["name"], "description": app.get("description") or description, "client_id": app["clientId"]},
        "contract": {"id": contract["id"], "status": contract.get("status"), "tier": tier["name"]},
        "record": record,
    }
    return {"snapshot": snapshot, "env": {"FOLLOWUP_CLIENT_ID": app["clientId"], "FOLLOWUP_CLIENT_SECRET": app["clientSecret"],
                                          "SOR_API_GATEWAY_URL": snapshot["gateway_url"], "SOR_UPSTREAM_URL": upstream}}


def status(ap: Anypoint) -> dict:
    """Read the contract and tier back from Anypoint, to refresh the saved snapshot."""
    inst = ap.instance(apilane.ASSET_ID)
    contract = ap.contract(inst["id"], apilane.application_name())
    listed = ap.get(f"/apimanager/api/v1/organizations/{ORG}/environments/{ap.env}/apis/{inst['id']}/policies")
    listed = listed.get("policies", []) if isinstance(listed, dict) else listed
    # What each policy applies to, never its configuration (one of them holds the system of record's key).
    policies = [{"label": p.get("label"), "policy": p.get("assetId") or (p.get("template") or {}).get("assetId"), "order": p.get("order"),
                 "disabled": p.get("disabled"), "applies_to": p.get("pointcutData"), "fields": sorted(p)} for p in listed]
    return {"instance": inst["id"], "contract": {"id": contract["id"], "status": contract.get("status")}, "policies": policies, "gateway": gateway_settings(ap)}


def gateway_settings(ap: Anypoint) -> dict:
    """The managed gateway's own settings that decide whether request logs go anywhere. Read only; names of the other settings, not their values."""
    target = (apilane.anypoint_snapshot() or {}).get("gateway", {}).get("id")
    if not target:
        return {"problem": "no gateway id in the saved snapshot; run setup first"}
    reply = ap.http.get(f"/gatewaymanager/api/v1/organizations/{ORG}/environments/{ap.env}/gateways/{target}")
    if reply.status_code != 200:
        return {"problem": f"HTTP {reply.status_code} reading the gateway: {reply.text[:200]}"}
    gateway = reply.json()
    config = gateway.get("configuration") or {}
    return {"name": gateway.get("name"), "status": gateway.get("status"), "runtime": gateway.get("runtimeVersion"),
            "size": gateway.get("size"), "channel": gateway.get("releaseChannel"), "properties": sorted(config.get("properties") or {}), "logging": config.get("logging"), "tracing": config.get("tracing"), "settings": sorted(config), "fields": sorted(gateway)}


def teardown(ap: Anypoint, say=print) -> None:
    """Remove the application (and with it the contract) and the API instance. The Exchange asset is left in place."""
    gw = Gateway(ap, say)
    name = apilane.application_name()
    found = ap.get(f"/exchange/api/v2/organizations/{ORG}/applications", query=name, limit=50)
    for app in (found if isinstance(found, list) else found.get("applications", [])):
        if app.get("name") == name:
            gw.call("DELETE", f"/exchange/api/v2/organizations/{ORG}/applications/{app['id']}", "delete client application")
            say(f"Client application {name}: deleted")
    for inst in ap.instances():
        if inst["assetId"] == apilane.ASSET_ID:
            gw.call("DELETE", f"{gw.apis}/{inst['id']}", "delete API instance")
            say(f"API instance {inst['id']}: deleted")


def save_snapshot(snapshot: dict) -> None:
    apilane.SNAPSHOT_FILE.parent.mkdir(exist_ok=True)
    apilane.SNAPSHOT_FILE.write_text(json.dumps(snapshot, indent=1))
