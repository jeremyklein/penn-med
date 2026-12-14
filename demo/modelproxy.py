"""Model proxies on Anypoint Omni Gateway: a model wallet that stops spend, and semantic routing between models.

Three model proxies run on the gateway (built by `manage.py setup_model_proxies`):

  pennmed-model-proxy   one route to GPT-5 mini. A model wallet gives outreach-agent a small daily allowance here.
  pennmed-phi-router    semantic routing: prompts that carry patient identifiers go to the PHI-approved deployment,
                        general questions to the general deployment. Anything it cannot place goes to the PHI one.
  pennmed-task-router   semantic routing: complex tasks to the reasoning model, basic tasks to the small one.

The caller presents a short-lived token from this demo's issuer (the same key the API lane uses). The gateway
validates it, and the wallet matches on the token's `sub` claim. Everything shown about a call (which model, which
topic matched and its score, which wallet stopped it) is read from the gateway's own response headers.
"""

import json
import os
import pathlib
import time

import httpx
from django.conf import settings

from . import apilane, registry
from .apimanager import ORG, Anypoint, Failed

GATEWAY = os.environ.get("MODEL_PROXY_GATEWAY", "https://penn-demo-gw-t1a4w5.rajrd4-1.usa-e1.cloudhub.io").rstrip("/")
AUDIENCE = "urn:pennmed:model-proxy"
WALLET_PROXY, PHI_ROUTER, TASK_ROUTER = "pennmed-model-proxy", "pennmed-phi-router", "pennmed-task-router"
WALLET, WALLET_AGENT, WALLET_MODEL = "pennmed-outreach-wallet", "outreach-agent", "gpt-5-mini"
LOW_BUDGET, RAISED_BUDGET = 0.0003, 0.05  # dollars a day
HISTORY_FILE = pathlib.Path(settings.BASE_DIR) / "exports" / "model-proxy.json"

ROUTERS = {
    PHI_ROUTER: {"title": "PHI or not", "routes": [("pennmed-phi", "PHI-approved deployment", "azureopenai", "gpt-5-mini"), ("pennmed-general", "General deployment", "openai", "gpt-4o-mini")],
                 "fallback": "PHI-approved deployment",
                 "prompts": ["Patient Robert Hayes, medical record number 4471902, has a potassium of 5.8. Draft a message to his cardiologist.",
                             "Draft a reminder for patient Karen Mills, MRN 20417, about her mammogram on Friday.",
                             "What are the visiting hours at the hospital?", "Write a newsletter paragraph about heart health month."]},
    TASK_ROUTER: {"title": "Basic or complex", "routes": [("pennmed-complex-task", "Complex tasks", "azureopenai", "gpt-5-mini"), ("pennmed-basic-task", "Basic tasks", "openai", "gpt-4o-mini")],
                  "fallback": "Basic tasks",
                  "prompts": ["What time does the clinic open?", "Translate 'your appointment is tomorrow' into Spanish.",
                              "Design a staffing model for the emergency department that balances cost, wait times and nurse ratios, and explain the trade-offs.",
                              "Analyze why our 30-day readmission rate rose and propose root causes with a plan to reduce it."]},
}
SPEND_PROMPT = "Write a two-sentence reminder to a patient about a follow-up visit next week."


def token(agent: str, ttl: int = 300) -> str:
    """A short-lived token for the model proxies, signed by the demo's issuer. The gateway holds only the public key."""
    import jwt

    now = int(time.time())
    claims = {"iss": registry.ISSUER, "sub": f"agent:{agent}", "client_id": f"pennmed-{agent}", "aud": AUDIENCE, "iat": now, "exp": now + ttl}
    return jwt.encode(claims, apilane._private_key(), algorithm="RS256")


def read_headers(headers) -> dict:
    """What the gateway said about a call, from its response headers."""
    h = {k.lower(): v for k, v in headers.items()}
    said = h.get("x-llm-proxy-semantic-routing-success") or h.get("x-llm-proxy-model-based-routing-success") or ""
    found = {"provider": h.get("x-llm-proxy-llm-provider", ""), "model": h.get("x-llm-proxy-llm-model", ""), "routing": h.get("x-llm-proxy-routing-type", ""),
             "fallback": h.get("x-llm-proxy-routing-fallback") == "true", "wallet": h.get("x-model-wallet-selected", ""), "said": said,
             "correlation": h.get("x-correlation-id", ""), "topic": "", "score": None}
    if "matched '" in said:
        found["topic"] = said.split("matched '", 1)[1].split("'", 1)[0]
    if "Score:" in said:
        try:
            found["score"] = float(said.rsplit("Score:", 1)[1].strip().rstrip("."))
        except ValueError:
            pass
    return found


def ask(proxy: str, prompt: str, agent: str = "scheduling-agent", model: str = "auto", client: httpx.Client | None = None) -> dict:
    """One chat completion through a model proxy, and what the gateway reported about it."""
    started = time.time()
    body = {"model": model, "messages": [{"role": "user", "content": prompt}], "max_completion_tokens": 400}
    send = (client or httpx).post
    try:
        reply = send(f"{GATEWAY}/{proxy}/chat/completions", json=body, headers={"Authorization": f"Bearer {token(agent)}"}, timeout=90)
    except httpx.HTTPError as problem:
        return {"proxy": proxy, "prompt": prompt, "agent": agent, "http": 0, "ok": False, "error": str(problem)[:200], "seconds": round(time.time() - started, 1),
                "at": time.strftime("%H:%M:%S"), **read_headers({})}
    result = {"proxy": proxy, "prompt": prompt, "agent": agent, "http": reply.status_code, "ok": reply.status_code == 200, "seconds": round(time.time() - started, 1),
              "at": time.strftime("%H:%M:%S"), "error": "", "answer": "", "tokens": 0, **read_headers(reply.headers)}
    try:
        data = reply.json()
    except ValueError:
        data = {}
    if result["ok"]:
        result["answer"] = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "")[:600]
        result["tokens"] = (data.get("usage") or {}).get("total_tokens", 0)
        result["model"] = result["model"] or data.get("model", "")
    else:
        result["error"] = str(data.get("error") or reply.text)[:200]
    return result


def route_label(proxy: str, result: dict) -> str:
    """The route's name as it is in API Manager, from the provider the gateway reported."""
    for _topic, label, provider, _model in ROUTERS.get(proxy, {}).get("routes", []):
        if provider == result.get("provider"):
            return label
    return ""


# --- what was shown, kept across page loads --------------------------------------------------------------------
def history() -> list[dict]:
    try:
        return json.loads(HISTORY_FILE.read_text())
    except (OSError, ValueError):
        return []


def remember(*results: dict) -> None:
    HISTORY_FILE.parent.mkdir(exist_ok=True)
    HISTORY_FILE.write_text(json.dumps((list(reversed(results)) + history())[:60]))


def forget(proxy: str) -> None:
    """Drop one proxy's rows, for a clean start on it."""
    kept = [r for r in history() if r["proxy"] != proxy]
    HISTORY_FILE.parent.mkdir(exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(kept))


def clear_history() -> None:
    HISTORY_FILE.unlink(missing_ok=True)


# --- the wallet, in API Manager --------------------------------------------------------------------------------
def _wallets(ap: Anypoint) -> str:
    return f"/apimanager/xapi/v1/organizations/{ORG}/environments/{ap.env}/client-keys"


def wallet_body(api_id: int, dollars: float, name: str = WALLET) -> dict:
    return {"name": name, "description": "outreach-agent: what it may spend on the model in a day",
            "predicates": [{"type": "jwtClaim", "claim": "sub", "values": [f"agent:{WALLET_AGENT}"]}], "scope": {"apiInstanceIds": [api_id]},
            "limits": [{"value": dollars, "modelId": f"openai:{WALLET_MODEL}", "provider": "openai", "timeWindow": "day"}]}


def describe_wallet(raw: dict) -> dict:
    limit = ((raw.get("actions") or {}).get("tokenRateLimits") or [{}])[0]
    return {"id": raw.get("id", ""), "name": raw.get("name", ""), "status": raw.get("status", ""), "sync": raw.get("syncStatus", ""), "version": raw.get("version"),
            "dollars": limit.get("costLimit"), "tokens": limit.get("limit"), "window": limit.get("timeWindow", ""), "model": limit.get("model", ""),
            "claims": [f"{p.get('claim')} = {', '.join(p.get('values', []))}" for p in raw.get("predicates", [])],
            "updated": (raw.get("updatedDate") or raw.get("createdDate") or "")[:19].replace("T", " ")}


def wallet(ap: Anypoint | None = None) -> dict:
    """The wallet as API Manager holds it."""
    ap = ap or Anypoint()
    for raw in ap.get(_wallets(ap)).get("data", []):
        if raw.get("name", "").startswith(WALLET):
            return describe_wallet(raw)
    raise Failed(f"No model wallet named '{WALLET}'. Run: manage.py setup_model_proxies")


def set_budget(dollars: float) -> dict:
    """Change the wallet's daily allowance in API Manager. The gateway picks it up in about 20 seconds, and the count starts again."""
    ap = Anypoint()
    raw = next((w for w in ap.get(_wallets(ap)).get("data", []) if w.get("name", "").startswith(WALLET)), None)
    if not raw:
        raise Failed(f"No model wallet named '{WALLET}'. Run: manage.py setup_model_proxies")
    reply = ap.http.patch(f"{_wallets(ap)}/{raw['id']}", json=wallet_body(raw["scope"]["apiInstanceIds"][0], dollars, raw["name"]))
    if reply.status_code >= 300:
        raise Failed(f"Anypoint refused the budget change: {reply.status_code} {reply.text[:200]}")
    return describe_wallet(reply.json())


def new_wallet() -> dict:
    """Start again: replace the wallet with a new one at the low budget, so nothing is counted against it yet.

    The gateway keeps a wallet's count for the whole day under the wallet's name, whatever its budget is changed to,
    so a clean start needs a wallet with a new name. The name carries the time it was made.
    """
    ap = Anypoint()
    api_id = None
    for raw in ap.get(_wallets(ap)).get("data", []):
        if raw.get("name", "").startswith(WALLET):
            api_id = raw["scope"]["apiInstanceIds"][0]
            ap.http.delete(f"{_wallets(ap)}/{raw['id']}")
    if api_id is None:
        raise Failed(f"No model wallet named '{WALLET}'. Run: manage.py setup_model_proxies")
    reply = ap.http.post(_wallets(ap), json=wallet_body(api_id, LOW_BUDGET, f"{WALLET}-{time.strftime('%m%d-%H%M%S')}"))
    if reply.status_code >= 300:
        raise Failed(f"Anypoint refused the new wallet: {reply.status_code} {reply.text[:200]}")
    return describe_wallet(reply.json())


def spend(calls: int = 5) -> list[dict]:
    """outreach-agent makes model calls until the wallet stops it (or `calls` have gone through)."""
    made = []
    with httpx.Client() as client:
        for _ in range(calls):
            made.append(ask(WALLET_PROXY, SPEND_PROMPT, agent=WALLET_AGENT, model=WALLET_MODEL, client=client))
            if made[-1]["http"] == 429:
                break
    return made
