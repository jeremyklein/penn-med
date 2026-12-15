"""The model proxy page: semantic routing between models, and a model wallet that stops spend."""

import pathlib
import time

import httpx
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import apimanager, modelcost, modelproxy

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


def _guard_rows() -> dict:
    return {"guarded": [r for r in modelproxy.history() if r["proxy"] == modelproxy.GUARDED_PROXY][:8]}


@require_POST
def guard(request):
    """One prompt through the guarded proxy. The gateway answers it or refuses it; this page decides nothing."""
    prompt = request.POST.get("prompt", "").strip()
    if prompt:
        result = modelproxy.ask(modelproxy.GUARDED_PROXY, prompt[:2000], **modelproxy.ROUTED_AS)
        modelcost.record(result)
        modelproxy.remember(result)
    return render(request, "demo/gw/_models_guard.html", _guard_rows())


def _alerts() -> list:
    from .models import Alert

    return list(Alert.objects.filter(kind="budget", run__kind="model").select_related("run")[:3])


def _wallet_context(**more) -> dict:
    return {"alerts": _alerts(), "low": modelproxy.LOW_BUDGET, "raised": modelproxy.RAISED_BUDGET, "stops": modelproxy.STOPS, "agent": modelproxy.WALLET_AGENT,
            "cost_centers": list(modelproxy.COST_CENTERS), "claim": modelproxy.WALLET_CLAIM, **_wallets(), **_rows(), **more}


def page(request):
    routers = [{"key": key, **spec} for key, spec in modelproxy.ROUTERS.items()]
    return render(request, "demo/gw/models.html", {"routers": routers, "gateway": modelproxy.GATEWAY, "routed_as": modelproxy.ROUTED_AS, **_wallet_context(), **_guard_rows(),
                                                     "guard": {"proxy": modelproxy.GUARDED_PROXY, "prompts": modelproxy.GUARD_PROMPTS, "threshold": modelproxy.GUARD_THRESHOLD,
                                                               "examples": modelproxy.GUARD_EXAMPLES, "model": modelproxy.GUARD_MODEL}})


@require_POST
def route(request):
    proxy, prompt = request.POST.get("proxy", ""), request.POST.get("prompt", "").strip()
    if proxy in modelproxy.ROUTERS and prompt:
        result = modelproxy.ask(proxy, prompt[:2000], **modelproxy.ROUTED_AS)
        modelcost.record(result)
        modelproxy.remember(result)
    return render(request, "demo/gw/_models_routed.html", _rows())


@require_POST
def spend(request):
    """The agent's model calls, charged to the cost center named in the request."""
    cost_center = request.POST.get("cost_center", "")
    if cost_center in modelproxy.COST_CENTERS:
        made = modelproxy.spend(cost_center, calls=5 if cost_center == modelproxy.STOPS else 2)
        for result in made:
            modelcost.record(result)  # a call the wallet stopped raises a budget alert
        modelproxy.remember(*made)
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
            changed = f"{modelproxy.STOPS}'s budget raised to ${modelproxy.RAISED_BUDGET:g} a day in API Manager. The gateway can take two to three minutes to apply it."
        else:
            modelproxy.new_wallet(modelproxy.STOPS)
            modelproxy.forget(modelproxy.WALLET_PROXY)
            changed = f"A new wallet for {modelproxy.STOPS} at ${modelproxy.LOW_BUDGET:g} a day, with nothing spent. The gateway can take up to four minutes to apply it."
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


def wallet_audit(request):
    """Anypoint's own audit log of changes to the model wallets: who changed a budget, to what, and when."""
    context = {"rows": [], "problem": "", "read_at": timezone.localtime().strftime("%H:%M:%S")}
    if not apimanager.configured():
        context["problem"] = NO_SIGN_IN
    else:
        try:
            context["rows"] = modelproxy.wallet_audit()[:12]
        except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError) as problem:
            context["problem"] = f"Anypoint did not return its audit log: {str(problem)[:200]}"
    return render(request, "demo/gw/_models_audit.html", context)


# Screens captured from API Manager, shown under the links for a room with no Anypoint sign-in. A file that is not there is left out.
SCREENS = pathlib.Path(__file__).parent / "static" / "demo" / "models"
CONFIGURED = [(modelproxy.PHI_ROUTER, "PHI or not: the routes, their topics and the fallback"),
              (modelproxy.TASK_ROUTER, "Basic or complex: the routes, their topics and the fallback"),
              (modelproxy.WALLET_PROXY, "The model proxy the wallets are attached to")]


def console(request):
    """Where each model proxy is configured: its routes in the newer console, its policies and message log in API Manager."""
    from . import consolelinks

    links = []
    for asset, what in CONFIGURED:
        shot = f"demo/models/{asset}.png" if (SCREENS / f"{asset}.png").exists() else ""
        links.append({"asset": asset, "what": what, "shot": shot, "url": consolelinks.omni(f"llms/{asset}"),
                      "more": [("policies", consolelinks.enhanced("llms", asset)), ("monitoring", consolelinks.enhanced("llms", asset, tab="monitoring")),
                               ("message log (API Manager)", consolelinks.instance(asset, "message-logs"))]})
    return render(request, "demo/gw/_models_console.html", {"links": links, "wallets": consolelinks.omni("cost-management"), "semantic": consolelinks.omni("semantic-services")})


def phi_policies(request):
    """The policies API Manager holds for the PHI router, to show that no response cache is among them."""
    context = {"names": [], "problem": "", "cache": [], "read_at": timezone.localtime().strftime("%H:%M:%S"), "proxy": modelproxy.PHI_ROUTER}
    if not apimanager.configured():
        context["problem"] = NO_SIGN_IN
    else:
        try:
            ap = apimanager.Anypoint()
            inst = next(i for i in ap.instances() if i["assetId"] == modelproxy.PHI_ROUTER)
            context["names"] = sorted({n for n in ap.policy_names(inst["id"]).values() if n})
            context["cache"] = [n for n in context["names"] if "cach" in n.lower()]
        except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError, StopIteration) as problem:
            context["problem"] = f"Anypoint did not return the policies: {str(problem)[:200]}"
    return render(request, "demo/gw/_models_policies.html", context)


@require_POST
def cached(request):
    """Send the same long context twice through the gateway, so the second call comes back with cached tokens."""
    for result in modelproxy.repeat_context():
        modelcost.record(result)
    from .gw_views import cost_context

    return render(request, "demo/gw/_cost_models.html", cost_context(request.POST.get("show", "")))


@require_POST
def baseline(request):
    """Measure the same call without the gateway, so its share of the latency figure can be taken off."""
    problem = ""
    try:
        modelcost.measure_baseline()
    except (httpx.HTTPError, KeyError, ValueError) as failed:
        problem = f"The provider endpoint did not answer: {str(failed)[:200]}"
    from .gw_views import cost_context

    return render(request, "demo/gw/_cost_models.html", {**cost_context(request.POST.get("show", "")), "baseline_problem": problem})
