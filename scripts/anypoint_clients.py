"""Register, revoke and restore a caller of a deployed Agent Network broker in Anypoint.

A broker with the Client ID Enforcement policy only accepts callers that have a client application with an
approved contract on the broker's API instance. This script manages that in Anypoint (Exchange + API Manager):

    python scripts/anypoint_clients.py list
    python scripts/anypoint_clients.py register patient_front_door portal        # -> FRONT_DOOR_CLIENT_ID/SECRET in .env
    python scripts/anypoint_clients.py register outreach_agent outreach-agent     # -> OUTREACH_CLIENT_ID/SECRET in .env
    python scripts/anypoint_clients.py revoke outreach_agent outreach-agent       # Penn's live change, done in Anypoint
    python scripts/anypoint_clients.py restore outreach_agent outreach-agent
    python scripts/anypoint_clients.py revoke-test outreach_agent outreach-agent  # revoke, time the block, restore

Signs in with ANYPOINT_USERNAME / ANYPOINT_PASSWORD from env.txt. Secrets are written to .env (git-ignored)
and never printed.
"""

import os
import pathlib
import sys

import httpx

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOST = "https://anypoint.mulesoft.com"
ORG = "71ab9dda-aa31-4e63-9f07-3a9f05795cfd"
ENV_NAME = "Sandbox"
ENV_KEYS = {"patient_front_door": "FRONT_DOOR", "outreach_agent": "OUTREACH"}


def load_env() -> None:
    for name in ("env.txt", ".env"):
        path = ROOT / name
        if path.exists():
            for line in path.read_text().splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key.strip(), value.strip())


def save_env(values: dict) -> None:
    path = ROOT / ".env"
    lines = [ln for ln in (path.read_text().splitlines() if path.exists() else []) if ln.split("=", 1)[0] not in values]
    path.write_text("\n".join(lines + [f"{k}={v}" for k, v in values.items()]) + "\n")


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
            sys.exit(f"FAILED: {what}: HTTP {reply.status_code} {reply.request.method} {reply.request.url.path}\n{reply.text[:600]}")

    def get(self, path: str, **params):
        reply = self.http.get(path, params=params)
        self.check(reply, f"GET {path}")
        return reply.json()

    def post(self, path: str, what: str, body: dict | None = None, **params):
        reply = self.http.post(path, json=body or {}, params=params)
        self.check(reply, what)
        return reply.json() if reply.text else {}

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
            sys.exit(f"No API instance for '{broker}' in {ENV_NAME}. Instances: {[i['assetId'] for i in self.instances()]}")
        return matches[0]

    def contracts(self, api_id: int) -> list[dict]:
        return self.get(f"/apimanager/api/v1/organizations/{ORG}/environments/{self.env}/apis/{api_id}/contracts", limit=100).get("contracts", [])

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
        sys.exit(f"FAILED: {action}: no known API shape worked:\n  " + "\n  ".join(seen) + f"\n{reply.text[:300]}")

    def contract(self, api_id: int, app_name: str) -> dict:
        for c in self.contracts(api_id):
            if c.get("application", {}).get("name") == app_name:
                return c
        sys.exit(f"No contract for application '{app_name}' on instance {api_id}")


def main() -> None:
    load_env()
    command = sys.argv[1] if len(sys.argv) > 1 else "list"
    ap = Anypoint()
    if command == "list":
        for i in ap.instances():
            contracts = [(c.get("application", {}).get("name"), c.get("status")) for c in ap.contracts(i["id"])]
            print(f"{i['assetId']:<28} instance {i['id']}  v{i['version']}  contracts: {contracts}")
        return
    broker, app_name = sys.argv[2], sys.argv[3]
    inst = ap.instance(broker)
    if command == "register":
        app = ap.post(f"/exchange/api/v2/organizations/{ORG}/applications", "create client application",
                      {"name": app_name, "description": f"Registered caller of {broker} (Penn demo)", "url": "", "redirectUri": [],
                       "grantTypes": [], "apiEndpoints": False}, apiInstanceId=inst["id"])
        ap.post(f"/exchange/api/v2/organizations/{ORG}/applications/{app['id']}/contracts", "request access (contract)",
                {"apiId": str(inst["id"]), "environmentId": ap.env, "instanceType": "api", "acceptedTerms": True,
                 "organizationId": ORG, "groupId": inst["groupId"], "assetId": inst["assetId"], "version": inst["version"],
                 "productAPIVersion": inst["productVersion"], "versionGroup": inst["productVersion"]})
        prefix = ENV_KEYS.get(broker, broker.upper())
        save_env({f"{prefix}_CLIENT_ID": app["clientId"], f"{prefix}_CLIENT_SECRET": app["clientSecret"]})
        status = ap.contract(inst["id"], app_name).get("status")
        print(f"Registered '{app_name}' for {broker}: contract {status}. Credentials saved to .env as {prefix}_CLIENT_ID / {prefix}_CLIENT_SECRET.")
    elif command == "revoke-test":
        import time

        load_env()
        prefix = ENV_KEYS.get(broker, broker.upper())
        url = f"https://agent-network-shared-gw-t1a4w5.5sc6y6-1.usa-e2.cloudhub.io/{broker}/"
        creds = {"client_id": os.environ[f"{prefix}_CLIENT_ID"], "client_secret": os.environ[f"{prefix}_CLIENT_SECRET"], "A2A-Version": "1.0"}

        def accepted() -> bool:  # an empty request is cheap: 401 = refused at the gateway, anything else = let through
            return httpx.post(url, json={}, headers=creds, timeout=30).status_code != 401

        def wait_until(want: bool, limit: float = 180) -> float | None:
            start = time.time()
            while time.time() - start < limit:
                if accepted() is want:
                    return round(time.time() - start, 1)
                time.sleep(0.5)
            return None

        contract = ap.contract(inst["id"], app_name)
        print("before:", "accepted" if accepted() else "refused")
        if not accepted():
            print("waiting for the new contract to reach the gateway:", wait_until(True), "s")
        print("revoke:", ap.set_contract(inst["id"], contract["id"], "revoke"))
        blocked = wait_until(False)
        print("revoked in API Manager; gateway refuses the caller after", blocked, "s")
        print("restore:", ap.set_contract(inst["id"], contract["id"], "restore"))
        restored = wait_until(True)
        print("restored in API Manager; gateway accepts the caller again after", restored, "s")
        import datetime
        import json

        out = ROOT / "exports" / "anypoint-revocation.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps({"broker": broker, "application": app_name, "blocked_s": blocked, "restored_s": restored,
                                   "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}))
        print("saved to", out.relative_to(ROOT))
    elif command in ("revoke", "restore"):
        contract = ap.contract(inst["id"], app_name)
        print(f"{command}:", ap.set_contract(inst["id"], contract["id"], command))
        print(f"{command}d contract of '{app_name}' on {broker}: now {ap.contract(inst['id'], app_name).get('status')}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
