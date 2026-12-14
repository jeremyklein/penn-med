"""Register, revoke and restore a caller of a deployed Agent Network broker in Anypoint.

A broker with the Client ID Enforcement policy only accepts callers that have a client application with an
approved contract on the broker's API instance. This script manages that in Anypoint (Exchange + API Manager):

    python scripts/anypoint_clients.py list
    python scripts/anypoint_clients.py register patient_front_door portal        # -> FRONT_DOOR_CLIENT_ID/SECRET in .env
    python scripts/anypoint_clients.py register outreach_agent outreach-agent     # -> OUTREACH_CLIENT_ID/SECRET in .env
    python scripts/anypoint_clients.py revoke outreach_agent outreach-agent       # Penn Medicine's live change, done in Anypoint
    python scripts/anypoint_clients.py restore outreach_agent outreach-agent
    python scripts/anypoint_clients.py revoke-test outreach_agent outreach-agent  # revoke, time the block, restore

Signs in with ANYPOINT_USERNAME / ANYPOINT_PASSWORD from env.txt. Secrets are written to .env (git-ignored)
and never printed.
"""

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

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


load_env()  # before the import below: the org to work in comes from env.txt
from demo.apimanager import ORG, Anypoint, Failed, gateway_accepts, wait_for_gateway  # noqa: E402


def main() -> None:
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
                      {"name": app_name, "description": f"Registered caller of {broker} (Penn Medicine demo)", "url": "", "redirectUri": [],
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
        load_env()
        prefix = ENV_KEYS.get(broker, broker.upper())
        url = os.environ[f"{prefix}_BROKER_URL"]
        creds = {"client_id": os.environ[f"{prefix}_CLIENT_ID"], "client_secret": os.environ[f"{prefix}_CLIENT_SECRET"], "A2A-Version": "1.0"}

        def accepted() -> bool:
            return gateway_accepts(url, creds["client_id"], creds["client_secret"])

        def wait_until(want: bool) -> float | None:
            return wait_for_gateway(url, creds["client_id"], creds["client_secret"], want)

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
    try:
        main()
    except Failed as problem:
        sys.exit(f"FAILED: {problem}")
