"""Links from the demo's pages to where each thing is configured in Anypoint.

Two consoles are linked. API Manager (anypoint.mulesoft.com) has each instance's policies, contracts, SLA tiers, settings
and message log. The newer console (omni.mulesoft.com) has the model proxies with their routes, the agents, the semantic
service and cost management. The address forms were read from the consoles' own links on 14 December 2026.
"""
import json
import pathlib
import time

import httpx
from django.conf import settings

from . import apimanager

HOST, OMNI = "https://anypoint.mulesoft.com", "https://omni.mulesoft.com"
FILE = pathlib.Path(settings.BASE_DIR) / "exports" / "anypoint-console.json"
KEEP_S, RETRY_S = 3600, 300
_seen = {"at": 0.0, "data": {}}


def lookup() -> dict:
    """Instance ids by asset and by label, the environment id and the console's domain. Asked of Anypoint at most once an hour; the last answer is kept in a file."""
    if time.time() < _seen["at"]:
        return _seen["data"]
    data, keep = {}, RETRY_S
    if apimanager.configured():
        try:
            ap = apimanager.Anypoint()
            found = {}
            for inst in ap.instances():
                found.setdefault(inst["assetId"], inst["id"])
                if inst.get("label"):
                    found[inst["label"]] = inst["id"]
            domain = ap.get("/accounts/api/me")["user"]["organization"]["domain"]
            data, keep = {"instances": found, "env": ap.env, "domain": domain, "org": apimanager.ORG}, KEEP_S
            FILE.parent.mkdir(exist_ok=True)
            FILE.write_text(json.dumps(data, indent=1))
        except (apimanager.Failed, httpx.HTTPError, KeyError, TypeError, ValueError, OSError):
            data = {}
    if not data and FILE.exists():
        try:
            data = json.loads(FILE.read_text())
        except ValueError:
            data = {}
    if data.get("org") not in (None, apimanager.ORG):       # a file from another org is no use
        data = {}
    _seen.update(at=time.time() + keep, data=data)
    return data


def instance(key: str, page: str = "settings") -> str:
    """An API instance's page in API Manager: settings, policies, contracts, tiers, message-logs or summary. Empty when the instance is not known."""
    data = lookup()
    api_id = data.get("instances", {}).get(key)
    if not api_id:
        return ""
    return f"{HOST}/apimanager/{data['domain']}/#/organizations/{apimanager.ORG}/environments/{data['env']}/apis/{api_id}/api-{page}"


def omni(path: str) -> str:
    return f"{OMNI}/{path}?org={apimanager.ORG}"


def exchange(asset: str = "") -> str:
    return f"{HOST}/exchange/{apimanager.ORG}/{asset}/" if asset else f"{HOST}/exchange/?show=agents"


AUDIT_LOG = f"{HOST}/accounts/auditLogs"
FHIR, FRONT_DOOR, OUTREACH = "pennmed-sor-fhir-api", "patient_front_door", "outreach_agent"
PHI, TASK, PROXY = "pennmed-phi-router", "pennmed-task-router", "pennmed-model-proxy"

# For each page of the demo: what it refers to, and where that is configured. ("instance", key, page), ("omni", path), ("exchange", asset) or ("url", address).
PAGES = {
    "/gateway/": [("The gateway", ("omni", "gateways")), ("Every API instance on it", ("omni", "apis")), ("Agents", ("omni", "agents")), ("Model proxies", ("omni", "model-proxies"))],
    "/gateway/registry/": [("FHIR API in Exchange", ("exchange", FHIR)), ("followup-agent's contract", ("instance", FHIR, "contracts")), ("SLA tiers", ("instance", FHIR, "tiers")),
                           ("Policies on the FHIR API", ("instance", FHIR, "policies"))],
    "/gateway/console/": [("Policies on the FHIR API", ("instance", FHIR, "policies")), ("Contracts", ("instance", FHIR, "contracts")), ("SLA tiers (the quota)", ("instance", FHIR, "tiers")),
                          ("Instance settings", ("instance", FHIR, "settings")), ("Message log", ("instance", FHIR, "message-logs"))],
    "/gateway/audit/": [("The FHIR API's message log", ("instance", FHIR, "message-logs")), ("The logging policy", ("instance", FHIR, "policies")), ("Anypoint's audit log", ("url", AUDIT_LOG))],
    "/gateway/models/": [("PHI router: routes and topics", ("omni", f"llms/{PHI}")), ("Task router: routes and topics", ("omni", f"llms/{TASK}")), ("Model proxy", ("omni", f"llms/{PROXY}")),
                         ("Semantic prompt guard: its policies", ("instance", "pennmed-guarded-proxy", "policies")), ("Semantic service", ("omni", "semantic-services")), ("Model wallets and budgets", ("omni", "cost-management")),
                         ("PHI router's policies", ("instance", PHI, "policies")), ("Model proxy's message log", ("instance", PROXY, "message-logs")), ("Anypoint's audit log", ("url", AUDIT_LOG))],
    "/gateway/cost/": [("Cost management: tokens, cost, wallets and model prices", ("omni", "cost-management")), ("Model proxy", ("omni", f"llms/{PROXY}")),
                       ("FHIR API summary", ("instance", FHIR, "summary"))],
    "/anypoint/": [("Front door broker", ("omni", f"agents/{FRONT_DOOR}")), ("Its policies", ("instance", FRONT_DOOR, "policies")), ("Its model connection's policies", ("instance", "azure_openai_connection", "policies")),
                   ("Its tools connection's policies", ("instance", "pennmed_tools_obo_connection", "policies")), ("Outreach agent's policies", ("instance", OUTREACH, "policies")),
                   ("Outreach model connection's policies", ("instance", "outreach_llm_connection", "policies")), ("The gateway", ("omni", "gateways"))],
    "/portal/": [("Front door broker", ("omni", f"agents/{FRONT_DOOR}")), ("In Exchange", ("exchange", FRONT_DOOR)), ("Its policies", ("instance", FRONT_DOOR, "policies")),
                 ("Tool grant: the tools connection's policies", ("instance", "pennmed_tools_obo_connection", "policies")), ("Model connection's policies", ("instance", "azure_openai_connection", "policies"))],
    "/batch/": [("Outreach agent", ("omni", f"agents/{OUTREACH}")), ("Its contracts (revoked in the live change)", ("instance", OUTREACH, "contracts")), ("Its policies", ("instance", OUTREACH, "policies")),
                ("Prompt guard and token budget: the model connection's policies", ("instance", "outreach_llm_connection", "policies")), ("Tool grant: the tools connection's policies", ("instance", "outreach_tools_connection", "policies"))],
    "/registry/": [("Agents", ("omni", "agents")), ("Tool servers", ("omni", "mcp-servers")), ("Model proxies", ("omni", "model-proxies")), ("Exchange", ("exchange", "")), ("Front door broker in Exchange", ("exchange", FRONT_DOOR))],
    "/": [("Agents", ("omni", "agents")), ("The gateway", ("omni", "gateways")), ("Front door broker", ("omni", f"agents/{FRONT_DOOR}")), ("Outreach agent", ("omni", f"agents/{OUTREACH}"))],
    "/runs/": [("Front door broker's message log", ("instance", FRONT_DOOR, "message-logs")), ("Outreach agent's message log", ("instance", OUTREACH, "message-logs")),
               ("FHIR API's message log", ("instance", FHIR, "message-logs")), ("Model proxy's message log", ("instance", PROXY, "message-logs"))],
}
PAGES["/gateway/deck/"] = PAGES["/gateway/"]
PAGES["/deck/"] = PAGES["/"]


def resolve(target: tuple) -> str:
    kind = target[0]
    if kind == "instance":
        return instance(target[1], target[2])
    if kind == "omni":
        return omni(target[1])
    if kind == "exchange":
        return exchange(target[1])
    return target[1]


def for_page(path: str) -> list[dict]:
    """The links for one page of the demo. A link whose instance Anypoint did not return is left out."""
    found = [{"label": label, "url": resolve(target)} for label, target in PAGES.get(path, [])]
    return [link for link in found if link["url"]]
