"""Scenario 2 of the AI Registry and Gateway demo: put the system-of-record FHIR API on Anypoint Flex Gateway.

    python scripts/anypoint_api_gateway.py setup [tunnel-url]   # publish, apply policies, register followup-agent
    python scripts/anypoint_api_gateway.py status               # read the contract back, refresh the saved snapshot
    python scripts/anypoint_api_gateway.py logs [trace-id] [--hours=2]   # read-only: Anypoint's own log lines, brokers and gateway
    python scripts/anypoint_api_gateway.py revoke               # Penn Medicine's live change, done in API Manager
    python scripts/anypoint_api_gateway.py restore
    python scripts/anypoint_api_gateway.py teardown             # remove the application and the API instance

`setup` can be run again at any time (new tunnel address, different quota). Without a tunnel url it asks the
local ngrok agent. The quota is FOLLOWUP_TIER_LIMIT requests per FOLLOWUP_TIER_WINDOW_S seconds (default 20 per 10).

Signs in with ANYPOINT_USERNAME / ANYPOINT_PASSWORD from env.txt. The agent's client secret goes to .env
(git-ignored) and is never printed. What was read back from Anypoint, without secrets, is saved to
exports/anypoint-api-gateway.json for the demo pages.
"""

import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

import httpx  # noqa: E402

from demo import apigw_setup, apilane, seed  # noqa: E402
from demo.apimanager import Anypoint, Failed  # noqa: E402
from demo.models import Agent  # noqa: E402


def save_env(values: dict) -> None:
    path = ROOT / ".env"
    lines = [ln for ln in (path.read_text().splitlines() if path.exists() else []) if ln.split("=", 1)[0] not in values]
    path.write_text("\n".join(lines + [f"{k}={v}" for k, v in values.items()]) + "\n")


def tunnel() -> str:
    try:
        tunnels = httpx.get("http://127.0.0.1:4040/api/tunnels", timeout=3).json()["tunnels"]
    except (httpx.HTTPError, KeyError, ValueError):
        sys.exit("No tunnel url given and no ngrok agent found. Start it with: ngrok http 8765 --host-header=rewrite")
    return next(t["public_url"] for t in tunnels if t["public_url"].startswith("https"))


def gateway_host() -> str:
    for key in ("OUTREACH_BROKER_URL", "FRONT_DOOR_BROKER_URL"):
        if os.environ.get(key):
            return httpx.URL(os.environ[key]).host
    sys.exit("Cannot tell the gateway's public host: OUTREACH_BROKER_URL / FRONT_DOOR_BROKER_URL are not in .env.")


def main() -> None:
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command not in ("setup", "status", "inspect", "logs", "revoke", "restore", "teardown"):
        sys.exit(__doc__)
    if command == "setup":
        agent = Agent.objects.filter(name=seed.FOLLOWUP_AGENT).first()
        if agent is None:
            sys.exit("followup-agent is not seeded yet. Run: python manage.py migrate && python manage.py seed_demo --api-lane-only")
        upstream = (sys.argv[2] if len(sys.argv) > 2 else tunnel()).rstrip("/") + "/sor"
        record = {"name": agent.name, "owner": agent.owner, "risk_tier": agent.risk_tier, "lifecycle": agent.lifecycle, "cost_center": agent.cost_center}
        result = apigw_setup.setup(Anypoint(), upstream, gateway_host(), record, int(os.environ.get("FOLLOWUP_TIER_LIMIT", "20")),
                                   int(os.environ.get("FOLLOWUP_TIER_WINDOW_S", "10")))
        save_env(result["env"])
        apigw_setup.save_snapshot(result["snapshot"])
        print(f"\nDone. Gateway address: {result['snapshot']['gateway_url']}\nCredentials saved to .env; snapshot saved to exports/anypoint-api-gateway.json."
              "\nRestart the tools server (python mcp_server.py) if it was started before this change, then: python manage.py gateway_check")
    elif command == "inspect":  # read-only: what API Manager holds for the instance's routing and deployment (no secrets)
        import json

        ap = Anypoint()
        inst = next(i for i in ap.instances() if i["assetId"] == apilane.ASSET_ID)
        base = f"/apimanager/api/v1/organizations/{apigw_setup.ORG}/environments/{ap.env}/apis/{inst['id']}"
        detail = ap.get(base)
        print(json.dumps({k: detail.get(k) for k in ("id", "status", "technology", "endpoint", "routing", "deployment", "lastActiveDate", "audit")}, indent=1, default=str))
        for label, path in (("upstreams", f"{base}/upstreams"),
                            ("deployments", f"/proxies/xapi/v1/organizations/{apigw_setup.ORG}/environments/{ap.env}/apis/{inst['id']}/deployments")):
            reply = ap.http.get(path)
            print(f"-- {label}: HTTP {reply.status_code}\n{reply.text[:1500]}")
    elif command == "logs":  # read-only: Anypoint's own log lines (agent brokers and the gateway), optionally for one trace id
        from demo.apimanager import anypoint_log

        args = [a for a in sys.argv[2:] if not a.startswith("--hours=")]
        hours = float(next((a.split("=", 1)[1] for a in sys.argv[2:] if a.startswith("--hours=")), "2"))
        found = anypoint_log(args[0] if args else "", hours, gateway_host())
        print("\n".join(f"{line['when']} {line['source']} {line['replica']} {line['level']} {line['message']}" for line in found)
              if found else "No lines in that window" + (f" for trace {args[0]}" if args else "") + ".")
    elif command == "status":
        snapshot = apilane.anypoint_snapshot()
        now = apigw_setup.status(Anypoint())
        if snapshot:
            snapshot["contract"].update(now["contract"])
            apigw_setup.save_snapshot(snapshot)
        print(f"instance {now['instance']}: contract {now['contract']['id']} is {now['contract']['status']}")
        print(f"gateway: {now.get('gateway')}")
        for policy in sorted(now.get("policies", []), key=lambda p: p.get("order") or 0):
            print(f"  {policy['order']}. {policy['label']} ({policy['policy']}){' DISABLED' if policy.get('disabled') else ''}: applies to {policy['applies_to'] or 'every request'}")
    elif command == "teardown":
        apigw_setup.teardown(Anypoint())
    else:
        run = apilane.registry_change(command, "operator (script)")
        print(f"{command}: contract {run.meta['contract']} of {run.meta['application']} via {run.meta['how']}")
        if command == "restore":  # as the page's button does: record how long the gateway takes to accept the agent again
            from demo import followup
            took = followup.await_gateway(run)
            print("gateway accepted the agent again after " + (f"{took:.1f} s" if took is not None else "more than 3 minutes: not yet"))


if __name__ == "__main__":
    try:
        main()
    except Failed as problem:
        sys.exit(f"FAILED: {problem}")
