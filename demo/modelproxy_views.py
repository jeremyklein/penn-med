"""The model proxy page: semantic routing between models, and a model wallet that stops spend."""

import httpx
from django.shortcuts import render
from django.views.decorators.http import require_POST

from . import apimanager, modelproxy

NO_SIGN_IN = "This server has no Anypoint sign-in, so it cannot read or change the wallet. The wallet is in API Manager under Model Wallets."


def _wallet() -> dict:
    if not apimanager.configured():
        return {"problem": NO_SIGN_IN}
    try:
        return modelproxy.wallet()
    except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError, StopIteration) as problem:
        return {"problem": f"Anypoint did not return the wallet: {str(problem)[:200]}"}


def _rows() -> dict:
    seen = modelproxy.history()
    for row in seen:
        row["route"] = modelproxy.route_label(row["proxy"], row)
    return {"routed": [r for r in seen if r["proxy"] in modelproxy.ROUTERS][:12], "spent": [r for r in seen if r["proxy"] == modelproxy.WALLET_PROXY][:10]}


def page(request):
    routers = [{"key": key, **spec} for key, spec in modelproxy.ROUTERS.items()]
    return render(request, "demo/gw/models.html", {"routers": routers, "wallet": _wallet(), "gateway": modelproxy.GATEWAY, "low": modelproxy.LOW_BUDGET,
                                                   "raised": modelproxy.RAISED_BUDGET, "agent": modelproxy.WALLET_AGENT, **_rows()})


@require_POST
def route(request):
    proxy, prompt = request.POST.get("proxy", ""), request.POST.get("prompt", "").strip()
    if proxy in modelproxy.ROUTERS and prompt:
        modelproxy.remember(modelproxy.ask(proxy, prompt[:2000]))
    return render(request, "demo/gw/_models_routed.html", _rows())


@require_POST
def spend(request):
    modelproxy.remember(*modelproxy.spend())
    return render(request, "demo/gw/_models_wallet.html", {"wallet": _wallet(), "low": modelproxy.LOW_BUDGET, "raised": modelproxy.RAISED_BUDGET, **_rows()})


@require_POST
def budget(request):
    """Change the wallet in API Manager: a fresh one at the low budget for the stop, or the raised budget for the override."""
    raised = request.POST.get("to") == "raised"
    context = {"low": modelproxy.LOW_BUDGET, "raised": modelproxy.RAISED_BUDGET}
    if not apimanager.configured():
        context["wallet"] = {"problem": NO_SIGN_IN}
    else:
        try:
            if raised:
                context["wallet"] = modelproxy.set_budget(modelproxy.RAISED_BUDGET)
                context["changed"] = f"Budget raised to ${modelproxy.RAISED_BUDGET:g} a day in API Manager. The gateway applies it in about 20 seconds."
            else:
                context["wallet"] = modelproxy.new_wallet()
                modelproxy.forget(modelproxy.WALLET_PROXY)
                context["changed"] = f"A new wallet at ${modelproxy.LOW_BUDGET:g} a day, with nothing spent. The gateway applies it in about 20 seconds."
        except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError) as problem:
            context["wallet"] = {"problem": f"Anypoint refused the change: {str(problem)[:200]}"}
    context.update(_rows())
    return render(request, "demo/gw/_models_wallet.html", context)
