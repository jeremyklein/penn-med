"""Links from the demo's pages to where each thing is configured in Anypoint.

Two consoles are linked. API Manager (anypoint.mulesoft.com) has each instance's policies, contracts, SLA tiers, settings
and message log. The newer console (omni.mulesoft.com) has the model proxies with their routes, the agents, the semantic
service and cost management. The address forms were read from the consoles' own links on 14 December 2026.
"""
import json
import pathlib
import time
from urllib.parse import quote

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


def trace(run) -> str:
    """This run's trace in Anypoint Monitoring's distributed traces. Empty for a run that did not go through Anypoint: it has no spans there.

    Anypoint keeps the trace under the same W3C trace id the run carries, and looks for it around searchTime."""
    env = lookup().get("env")
    through_anypoint = run.kind == "api" or (run.meta or {}).get("engine") == "anypoint"
    if not env or not through_anypoint:
        return ""
    params = quote(json.dumps({"envId": env}, separators=(",", ":")))
    return f"{HOST}/monitoring-new/organizations/{apimanager.ORG}/traces/{run.trace_id}?trace-params={params}&searchTime={int(run.started_at.timestamp() * 1000)}"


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


def enhanced(section: str, asset: str, key: str = "", tab: str = "") -> str:
    """An instance's page in the newer console: its policies, or with tab its monitoring or activities. section is agents, mcp-servers, llms or apis.

    A model proxy has one instance, so its own page carries the tabs and no instance id is needed (key left empty)."""
    if not key:
        return omni(f"llms/{asset}") + (f"#{tab or 'policies'}")
    api_id = lookup().get("instances", {}).get(key)
    return omni(f"{section}/{asset}/instances/{api_id}") + (f"#{tab}" if tab else "") if api_id else ""


AUDIT_LOG = f"{HOST}/accounts/auditLogs"
FHIR, FRONT_DOOR, OUTREACH = "pennmed-sor-fhir-api", "patient_front_door", "outreach_agent"
PHI, TASK, PROXY, GUARDED = "pennmed-phi-router", "pennmed-task-router", "pennmed-model-proxy", "pennmed-guarded-proxy"
# Each instance's policies page in the newer console.
FHIR_POLICIES = ("enhanced", "apis", FHIR, FHIR)
FRONT_DOOR_POLICIES, OUTREACH_POLICIES = ("enhanced", "agents", FRONT_DOOR, FRONT_DOOR), ("enhanced", "agents", OUTREACH, OUTREACH)
FRONT_DOOR_MODEL, FRONT_DOOR_TOOLS = ("enhanced", "llms", "azure_openai", "azure_openai_connection"), ("enhanced", "mcp-servers", "pennmed_tools", "pennmed_tools_obo_connection")
OUTREACH_MODEL, OUTREACH_TOOLS = ("enhanced", "llms", "outreach_llm", "outreach_llm_connection"), ("enhanced", "mcp-servers", "outreach_tools", "outreach_tools_connection")
OLD = " (API Manager)"      # contracts, SLA tiers, message logs, and the audit log have no page in the newer console

# For each page of the demo: what it refers to, and where that is configured. Everything the newer console has is linked there.
PAGES = {
    "/gateway/": [("The gateway", ("omni", "gateways")), ("Every API instance on it", ("omni", "apis")), ("Agents", ("omni", "agents")), ("Model proxies", ("omni", "model-proxies"))],
    "/gateway/registry/": [("followup-agent in the agent registry", ("omni", "agents/followup-agent")), ("Policies on the FHIR API", FHIR_POLICIES), ("followup-agent's contract" + OLD, ("instance", FHIR, "contracts")), ("SLA tiers" + OLD, ("instance", FHIR, "tiers")),
                           ("FHIR API in the registry", ("omni", f"apis/{FHIR}"))],
    "/gateway/console/": [("Policies on the FHIR API", FHIR_POLICIES), ("Its monitoring", ("enhanced", "apis", FHIR, FHIR, "monitoring")), ("Contracts" + OLD, ("instance", FHIR, "contracts")),
                          ("SLA tiers: the quota" + OLD, ("instance", FHIR, "tiers")), ("Message log" + OLD, ("instance", FHIR, "message-logs"))],
    "/gateway/audit/": [("The logging policy on the FHIR API", FHIR_POLICIES), ("Its message log" + OLD, ("instance", FHIR, "message-logs")), ("Anypoint's audit log" + " (Access Management)", ("url", AUDIT_LOG))],
    "/gateway/models/": [("PHI router: routes and topics", ("omni", f"llms/{PHI}")), ("Task router: routes and topics", ("omni", f"llms/{TASK}")), ("Model proxy", ("omni", f"llms/{PROXY}")),
                         ("PHI router's policies", ("enhanced", "llms", PHI)), ("Semantic prompt guard: its policies", ("enhanced", "llms", GUARDED)),
                         ("Semantic service", ("omni", "semantic-services")), ("Model wallets and budgets", ("omni", "cost-management")),
                         ("Model proxy's message log" + OLD, ("instance", PROXY, "message-logs")), ("Anypoint's audit log (Access Management)", ("url", AUDIT_LOG))],
    "/gateway/cost/": [("Cost management: tokens, cost, wallets and model prices", ("omni", "cost-management")), ("Model proxy", ("omni", f"llms/{PROXY}")),
                       ("Model proxy's monitoring", ("enhanced", "llms", PROXY, "", "monitoring")), ("FHIR API's monitoring", ("enhanced", "apis", FHIR, FHIR, "monitoring"))],
    "/anypoint/": [("Front door broker", ("omni", f"agents/{FRONT_DOOR}")), ("Its policies", FRONT_DOOR_POLICIES), ("Its model connection's policies", FRONT_DOOR_MODEL),
                   ("Its tools connection's policies", FRONT_DOOR_TOOLS), ("Outreach agent's policies", OUTREACH_POLICIES),
                   ("Outreach model connection's policies", OUTREACH_MODEL), ("The gateway", ("omni", "gateways"))],
    "/portal/": [("Front door broker", ("omni", f"agents/{FRONT_DOOR}")), ("Its policies", FRONT_DOOR_POLICIES), ("Its requests: monitoring", ("enhanced", "agents", FRONT_DOOR, FRONT_DOOR, "monitoring")), ("Tool grant: the tools connection's policies", FRONT_DOOR_TOOLS),
                 ("Model connection's policies", FRONT_DOOR_MODEL)],
    "/batch/": [("Outreach agent", ("omni", f"agents/{OUTREACH}")), ("Its policies", OUTREACH_POLICIES), ("Prompt guard and token budget: the model connection's policies", OUTREACH_MODEL),
                ("Tool grant: the tools connection's policies", OUTREACH_TOOLS), ("Its contracts, revoked in the live change" + OLD, ("instance", OUTREACH, "contracts"))],
    "/registry/": [("Agents", ("omni", "agents")), ("Tool servers", ("omni", "mcp-servers")), ("Model proxies", ("omni", "model-proxies")), ("Front door broker", ("omni", f"agents/{FRONT_DOOR}")),
                   ("Outreach agent", ("omni", f"agents/{OUTREACH}"))],
    "/": [("Agents", ("omni", "agents")), ("The gateway", ("omni", "gateways")), ("Front door broker", ("omni", f"agents/{FRONT_DOOR}")), ("Outreach agent", ("omni", f"agents/{OUTREACH}"))],
    "/runs/": [("Front door broker's monitoring", ("enhanced", "agents", FRONT_DOOR, FRONT_DOOR, "monitoring")), ("Outreach agent's monitoring", ("enhanced", "agents", OUTREACH, OUTREACH, "monitoring")),
               ("FHIR API's message log" + OLD, ("instance", FHIR, "message-logs")), ("Model proxy's message log" + OLD, ("instance", PROXY, "message-logs"))],
}
PAGES["/gateway/deck/"] = PAGES["/gateway/"]
PAGES["/deck/"] = PAGES["/"]


def resolve(target: tuple) -> str:
    kind = target[0]
    if kind == "instance":
        return instance(target[1], target[2])
    if kind == "enhanced":
        return enhanced(*target[1:])
    if kind == "omni":
        return omni(target[1])
    if kind == "exchange":
        return exchange(target[1])
    return target[1]


def for_page(path: str) -> list[dict]:
    """The links for one page of the demo. A link whose instance Anypoint did not return is left out."""
    found = [{"label": label, "url": resolve(target)} for label, target in PAGES.get(path, [])]
    return [link for link in found if link["url"]]
