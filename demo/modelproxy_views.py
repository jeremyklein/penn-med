"""The model proxy page: semantic routing between models, and a model wallet that stops spend."""

import time

import httpx
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import apimanager, modelproxy

NO_SIGN_IN = "This server has no Anypoint sign-in, so it cannot read or change the wallet. The wallet is in API Manager under Model Wallets."


def _wallets() -> dict:
    if not apimanager.configured():
        return {"wallets": [], "problem": NO_SIGN_IN}
    try:
        return {"wallets": modelproxy.wallets(), "problem": ""}
    except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError, StopIteration) as problem:
        return {"wallets": [], "problem": f"Anypoint did not return the wallets: {str(problem)[:200]}"}


def _rows() -> dict:
    seen = modelproxy.history()
    for row in seen:
        row["route"] = modelproxy.route_label(row["proxy"], row)
    return {"routed": [r for r in seen if r["proxy"] in modelproxy.ROUTERS][:12], "spent": [r for r in seen if r["proxy"] == modelproxy.WALLET_PROXY][:10]}


def _wallet_context(**more) -> dict:
    return {"low": modelproxy.LOW_BUDGET, "raised": modelproxy.RAISED_BUDGET, "stops": modelproxy.STOPS, "agent": modelproxy.WALLET_AGENT,
            "cost_centers": list(modelproxy.COST_CENTERS), "claim": modelproxy.WALLET_CLAIM, **_wallets(), **_rows(), **more}


def page(request):
    routers = [{"key": key, **spec} for key, spec in modelproxy.ROUTERS.items()]
    return render(request, "demo/gw/models.html", {"routers": routers, "gateway": modelproxy.GATEWAY, **_wallet_context()})


@require_POST
def route(request):
    proxy, prompt = request.POST.get("proxy", ""), request.POST.get("prompt", "").strip()
    if proxy in modelproxy.ROUTERS and prompt:
        modelproxy.remember(modelproxy.ask(proxy, prompt[:2000]))
    return render(request, "demo/gw/_models_routed.html", _rows())


@require_POST
def spend(request):
    """The agent's model calls, charged to the cost center named in the request."""
    cost_center = request.POST.get("cost_center", "")
    if cost_center in modelproxy.COST_CENTERS:
        modelproxy.remember(*modelproxy.spend(cost_center, calls=5 if cost_center == modelproxy.STOPS else 2))
    return render(request, "demo/gw/_models_wallet.html", _wallet_context())


@require_POST
def budget(request):
    """Change the stopping cost center's wallet in API Manager: a fresh one at the low budget, or the raised budget for the override."""
    changed = problem = ""
    if not apimanager.configured():
        return render(request, "demo/gw/_models_wallet.html", _wallet_context())
    try:
        if request.POST.get("to") == "raised":
            modelproxy.set_budget(modelproxy.STOPS, modelproxy.RAISED_BUDGET)
            changed = f"{modelproxy.STOPS}'s budget raised to ${modelproxy.RAISED_BUDGET:g} a day in API Manager. The gateway applies it in about 20 seconds."
        else:
            modelproxy.new_wallet(modelproxy.STOPS)
            modelproxy.forget(modelproxy.WALLET_PROXY)
            changed = f"A new wallet for {modelproxy.STOPS} at ${modelproxy.LOW_BUDGET:g} a day, with nothing spent. The gateway applies it in about 20 seconds."
    except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError) as failed:
        problem = f"Anypoint refused the change: {str(failed)[:200]}"
    context = _wallet_context(changed=changed)
    if problem:
        context["problem"] = problem
    return render(request, "demo/gw/_models_wallet.html", context)


def gateway_log(request):
    """The gateway's own response lines for the model proxies, read from API Manager: status, agent, cost center, model and wallet."""
    context = {"rows": [], "problem": "", "read_at": timezone.localtime().strftime("%H:%M:%S")}
    if not apimanager.configured():
        context["problem"] = NO_SIGN_IN
    else:
        try:
            ap, now, rows = apimanager.Anypoint(), int(time.time() * 1000), []
            for inst in ap.instances():
                if inst["assetId"] in (modelproxy.WALLET_PROXY, *modelproxy.ROUTERS):
                    rows += [{**line, "proxy": inst["assetId"]} for line in apimanager.audit_lines(ap.api_log(inst["id"], now - 3_600_000, now, pages=3)) if line["kind"] == "response"]
            context["rows"] = sorted(rows, key=lambda r: -r["at_ms"])[:60]
        except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError) as problem:
            context["problem"] = f"Anypoint did not return the gateway's log: {str(problem)[:200]}"
    return render(request, "demo/gw/_models_log.html", context)
