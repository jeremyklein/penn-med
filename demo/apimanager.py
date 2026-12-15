"""Anypoint API Manager client: the agent's grant is its client application's contract on the broker's API instance.

Plain Python (no Django) so scripts/anypoint_clients.py can use it too. Signs in with ANYPOINT_USERNAME /
ANYPOINT_PASSWORD (env.txt, local only). Nothing here prints or stores a secret.
"""

import os
import re
import time

import httpx

HOST = "https://anypoint.mulesoft.com"
ORG = os.environ.get("ANYPOINT_ORG", "642b4800-4189-4862-a662-8f3260c4524c")
ENV_NAME = os.environ.get("ANYPOINT_ENV", "Sandbox")
OUTREACH_BROKER = "outreach_agent"


class Failed(Exception):
    """An API Manager call did not succeed. The message says which call and what came back."""


def outreach_application() -> str:
    return os.environ.get("OUTREACH_CLIENT_APP", "pennmed-outreach-agent")


def configured() -> bool:
    return bool(os.environ.get("ANYPOINT_USERNAME") and os.environ.get("ANYPOINT_PASSWORD"))


class Anypoint:
    def __init__(self) -> None:
        self.http = httpx.Client(base_url=HOST, timeout=40)
        reply = self.http.post("/accounts/login", json={"username": os.environ["ANYPOINT_USERNAME"], "password": os.environ["ANYPOINT_PASSWORD"]})
        self.check(reply, "sign in")
        self.http.headers["Authorization"] = f"Bearer {reply.json()['access_token']}"
        envs = self.get(f"/accounts/api/organizations/{ORG}/environments")["data"]
        self.env = next(e["id"] for e in envs if e["name"] == ENV_NAME)

    @staticmethod
    def check(reply: httpx.Response, what: str) -> None:
        if reply.status_code >= 300:
            raise Failed(f"{what}: HTTP {reply.status_code} {reply.request.method} {reply.request.url.path}\n{reply.text[:600]}")

    def get(self, path: str, **params):
        reply = self.http.get(path, params=params)
        self.check(reply, f"GET {path}")
        return reply.json()

    def post(self, path: str, what: str, body: dict | None = None, **params):
        reply = self.http.post(path, json=body or {}, params=params)
        self.check(reply, what)
        return reply.json() if reply.text else {}

    def request_metrics(self, api_id: int, start_ms: int, end_ms: int) -> list[dict]:
        """Anypoint's own count of the requests an API instance received, per minute, by method, status, client and policy.

        This is the metrics store behind API Manager's and Anypoint Monitoring's charts for the instance, read with the
        same query the console sends. Anypoint writes it; nothing in it comes from this demo.
        """
        groups = '"client.id", "http.method", "http.status_code", "request.disposition", "policy.id"'
        query = (f'SELECT timestamp, SUM(requests), {groups} FROM "mulesoft.api.summary" WHERE "sub_org.id" = \'{ORG}\' '
                 f'AND "env.id" = \'{self.env}\' AND "api.instance.id" = \'{int(api_id)}\' AND timestamp BETWEEN {int(start_ms)} AND {int(end_ms)} '
                 f"GROUP BY {groups} TIMESERIES PT1M")
        rows, page = [], 2000  # the most Anypoint returns in one call
        for offset in range(0, 10 * page, page):
            reply = self.http.post("/observability/api/v1/metrics:search", json={"query": query}, params={"offset": offset, "limit": page})
            self.check(reply, "read Anypoint's request metrics")
            data = reply.json().get("data", [])
            rows += data
            if len(data) < page:
                break
        return rows

    def policy_names(self, api_id: int) -> dict[str, str]:
        """Policy id -> the policy's name, for the policies applied to an API instance."""
        data = self.get(f"/apimanager/api/v1/organizations/{ORG}/environments/{self.env}/apis/{api_id}/policies")
        policies = data.get("policies", []) if isinstance(data, dict) else data
        return {str(p.get("policyId") or p.get("id")): (p.get("template") or {}).get("assetId") or p.get("assetId") or "" for p in policies}

    def instances(self) -> list[dict]:
        data = self.get(f"/apimanager/api/v1/organizations/{ORG}/environments/{self.env}/apis", limit=100)
        found = []
        for asset in data.get("assets", []):
            for api in asset.get("apis", []):
                found.append({"id": api["id"], "assetId": asset.get("assetId") or api.get("assetId"), "groupId": api.get("groupId", ORG),
                              "version": api.get("assetVersion"), "productVersion": api.get("productVersion"), "label": api.get("instanceLabel"),
                              "technology": api.get("technology")})
        return found

    def instance(self, broker: str) -> dict:
        matches = [i for i in self.instances() if i["assetId"] == broker]
        if not matches:
            raise Failed(f"No API instance for '{broker}' in {ENV_NAME}. Instances: {[i['assetId'] for i in self.instances()]}")
        return matches[0]

    def _log_pages(self, path: str, source: str, hours: float, pages: int = 20, **extra) -> list[dict]:
        """Page back through one of Anypoint's log streams (it returns at most 100 lines a call, newest first)."""
        now = int(time.time() * 1000)
        start, end, found = now - int(hours * 3600 * 1000), now, []
        for _ in range(pages):
            lines = self.get(path, limit=100, startTime=start, endTime=end, descending="true", **extra)
            found += [{**line, "deployment": source} for line in lines]
            if len(lines) < 100:
                break
            end = min(line.get("timestamp", end) for line in lines) - 1
        return found

    def broker_logs(self, hours: float = 2) -> list[dict]:
        """Anypoint's own runtime log lines for the agent network deployments (read-only)."""
        root = f"/amc/application-manager/api/v2/organizations/{ORG}/environments/{self.env}/deployments"
        found = []
        for item in self.get(root)["items"]:
            described = self.get(f"{root}/{item['id']}")
            spec = described.get("desiredVersion") or described.get("lastSuccessfulVersion")
            found += self._log_pages(f"{root}/{item['id']}/specs/{spec}/logs", item["name"], hours)
        return found

    def gateway_logs(self, hours: float = 2, host: str = "") -> list[dict]:
        """The managed Omni Gateway's own log lines (read-only): the stream Runtime Manager shows under Omni Gateways, Logs."""
        root = f"/gatewaymanager/api/v1/organizations/{ORG}/environments/{self.env}/gateways"
        found = []
        for gateway in self.get(root).get("content", []):
            if not host or gateway["name"] in host:
                found += self._log_pages(f"/standalone/api/v1/organizations/{ORG}/environments/{self.env}/gateways/{gateway['id']}/logs", gateway["name"], hours)
        return found

    def api_log(self, api_id: int, start_ms: int, end_ms: int, contains: str = "pennmed-audit", pages: int = 25) -> list[dict]:
        """The gateway's own log lines for one API instance, newest first: what API Manager shows under the instance's Logs.

        These are the lines the Message Logging policy writes on the gateway, one as a request arrives and one as its
        response leaves. API Manager keeps them per instance, by the gateway the instance is deployed to.
        """
        gateway = (self.get(f"/apimanager/api/v1/organizations/{ORG}/environments/{self.env}/apis/{api_id}").get("deployment") or {}).get("targetId")
        if not gateway:
            raise Failed(f"API instance {api_id} is not deployed to a gateway")
        path = f"/apimanager/xapi/v1/organizations/{ORG}/environments/{self.env}/clusters/{gateway}/apis/{api_id}/logs"
        found, after = [], None
        for _ in range(pages):
            lines = self.get(path, startTime=start_ms, endTime=end_ms, descending="true", regexp=contains, length=200, **({"afterDocId": after} if after else {}))
            fresh = [line for line in lines if line.get("docId") not in {f.get("docId") for f in found}]
            if not fresh:
                break
            found += fresh
            after = fresh[-1].get("docId")
        return found

    def contracts(self, api_id: int) -> list[dict]:
        return self.get(f"/apimanager/api/v1/organizations/{ORG}/environments/{self.env}/apis/{api_id}/contracts", limit=100).get("contracts", [])

    def contract(self, api_id: int, app_name: str) -> dict:
        for c in self.contracts(api_id):
            if c.get("application", {}).get("name") == app_name:
                return c
        raise Failed(f"No contract for application '{app_name}' on instance {api_id}")

    def set_contract(self, api_id: int, contract_id: int, action: str) -> str:
        """Revoke or restore a contract. Tries the known API shapes and reports which one worked."""
        base = f"/organizations/{ORG}/environments/{self.env}/apis/{api_id}/contracts/{contract_id}"
        status = {"revoke": "REVOKED", "restore": "APPROVED"}[action]
        attempts = [("POST", f"/apimanager/xapi/v1{base}/{action}", {}), ("PATCH", f"/apimanager/api/v1{base}", {"status": status}),
                    ("POST", f"/apimanager/api/v1{base}/{action}", {}), ("PATCH", f"/apimanager/xapi/v1{base}", {"status": status})]
        seen = []
        for method, path, body in attempts:
            reply = self.http.request(method, path, json=body)
            seen.append(f"{method} {path.split('/organizations')[0]}…/{path.rsplit('/', 1)[-1]} -> {reply.status_code}")
            if reply.status_code < 300:
                return seen[-1]
        raise Failed(f"{action}: no known API shape worked:\n  " + "\n  ".join(seen) + f"\n{reply.text[:300]}")


def set_agent_contract(action: str, broker: str = OUTREACH_BROKER, app_name: str = "") -> dict:
    """Revoke or restore the agent's contract. Returns what was changed and when API Manager confirmed it."""
    app_name = app_name or outreach_application()
    ap = Anypoint()
    inst = ap.instance(broker)
    contract = ap.contract(inst["id"], app_name)
    how = ap.set_contract(inst["id"], contract["id"], action)
    return {"action": action, "broker": broker, "application": app_name, "api_instance": inst["id"], "contract": contract["id"],
            "how": how, "confirmed_at": time.time()}


def restore_revoked(contracts: list[tuple[str, str]]) -> list[str]:
    """Restore any of these (instance asset, application) contracts that a rehearsal left revoked. Returns the applications restored.

    A revocation lives in Anypoint, not in this app's records: clearing the run history does not undo it."""
    if not configured():
        return []
    ap, restored = Anypoint(), []
    for asset, app_name in contracts:
        inst = ap.instance(asset)
        contract = ap.contract(inst["id"], app_name)
        if contract.get("status") != "APPROVED":
            ap.set_contract(inst["id"], contract["id"], "restore")
            restored.append(app_name)
    return restored


def gateway_accepts(broker_url: str, client_id: str, client_secret: str) -> bool:
    """Does the gateway let this client through? An empty request is cheap: 401 means refused at the gateway."""
    headers = {"client_id": client_id, "client_secret": client_secret, "A2A-Version": "1.0"}
    return httpx.post(broker_url, json={}, headers=headers, timeout=30).status_code != 401


def wait_for_gateway(broker_url: str, client_id: str, client_secret: str, want: bool, limit: float = 180, every: float = 0.5,
                     steady: int = 1) -> float | None:
    """Seconds until the gateway accepts (want=True) or refuses (want=False) the client; None if it never did.

    A contract change reaches the gateway's replicas one at a time, so for a while the answers alternate. With `steady`,
    the answer has to come back that many times in a row; the time returned is when that unbroken run of answers began.
    """
    start, streak, since = time.time(), 0, None
    while time.time() - start < limit:
        try:
            ok = gateway_accepts(broker_url, client_id, client_secret) is want
        except httpx.HTTPError:
            ok = False
        if ok:
            streak, since = streak + 1, since if streak else round(time.time() - start, 1)
            if streak >= steady:
                return since
        else:
            streak = 0
        time.sleep(every)
    return None


def log_lines(lines: list[dict], trace: str | list = "") -> list[dict]:
    """Anypoint log lines, oldest first, as {when, source, replica, level, message}; with `trace` (one id or several), only the lines that carry one."""
    traces = [t for t in ([trace] if isinstance(trace, str) else trace) if t]
    kept = [line for line in lines if not traces or any(t in line.get("message", "") for t in traces)]
    return [{"when": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(line.get("timestamp", 0) / 1000)) + "Z", "source": line.get("deployment", ""),
             "replica": line.get("replicaId", ""), "level": line.get("logLevel", ""), "message": line.get("message", "")}
            for line in sorted(kept, key=lambda line: line.get("timestamp", 0))]


def request_rows(metrics: list[dict], policies: dict[str, str] | None = None, clients: dict[str, str] | None = None) -> list[dict]:
    """Anypoint's per-minute request counts as rows, newest first: {minute_ms, when, method, status, blocked, policy, client, requests}."""
    policies, clients, rows = policies or {}, clients or {}, []
    for m in metrics:
        count = m.get("SUM(requests)")
        if not count:
            continue  # the time series comes back with empty minutes
        policy, client = str(m.get("policy.id") or ""), m.get("client.id") or ""
        rows.append({"minute_ms": m["timestamp"], "when": time.strftime("%H:%M", time.localtime(m["timestamp"] / 1000)),
                     "method": m.get("http.method", ""), "status": str(m.get("http.status_code", "")),
                     "blocked": m.get("request.disposition") == "BLOCKED", "policy": policies.get(policy, policy),
                     "client": clients.get(client, client), "requests": int(count)})
    return sorted(rows, key=lambda r: (-r["minute_ms"], r["status"], r["method"]))


AUDIT_LINE = re.compile(r"pennmed-audit (?:(?P<kind>request|response) )?(?P<rest>.*)$")


def audit_lines(raw: list[dict], clients: dict[str, str] | None = None) -> list[dict]:
    """The gateway's audit lines as rows. A request line names the caller, method, path and trace; a response line the status and who the gateway took the caller to be."""
    clients, rows = clients or {}, []
    for line in raw:
        found = AUDIT_LINE.search(line.get("message", ""))
        if not found:
            continue
        kind, rest = found["kind"] or "request", found["rest"]
        fields = dict(part.split("=", 1) for part in rest.split(" ") if "=" in part)
        row = {"kind": kind, "at_ms": line.get("timestamp", 0), "when": time.strftime("%H:%M:%S", time.localtime(line.get("timestamp", 0) / 1000)),
               **{key: ("" if value == "none" else value) for key, value in fields.items()}}
        if kind == "request":
            words = [w for w in rest.split(" ") if "=" not in w]
            row.update(method=words[0] if words else "", path=words[1] if len(words) > 1 else "")
            trace = row.get("traceparent", "").split("-")
            row.update(trace_id=trace[1] if len(trace) == 4 else "", span_id=trace[2] if len(trace) == 4 else "", caller=clients.get(row.get("client_id", ""), ""))
        rows.append(row)
    return rows


def gateway_audit(api_id: int, start_ms: int, end_ms: int, clients: dict[str, str] | None = None) -> list[dict]:
    """The gateway's own per-request audit lines for an API instance, read back from Anypoint."""
    return audit_lines(Anypoint().api_log(api_id, start_ms, end_ms), clients)


def anypoint_requests(api_id: int, start_ms: int, end_ms: int, clients: dict[str, str] | None = None) -> list[dict]:
    """What Anypoint itself counted on an API instance between two times, read back from Anypoint."""
    ap = Anypoint()
    return request_rows(ap.request_metrics(api_id, start_ms, end_ms), ap.policy_names(api_id), clients)


def anypoint_log(trace: str | list = "", hours: float = 2, gateway_host: str = "") -> list[dict]:
    """What Anypoint itself logged, read back from Anypoint: the agent brokers' runtime logs and the Omni Gateway's log."""
    ap = Anypoint()
    return log_lines(ap.broker_logs(hours) + ap.gateway_logs(hours, gateway_host), trace)
