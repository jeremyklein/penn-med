"""Pages for the AI Registry and Gateway demonstration, Scenario 2 (API gateway lane on Omni Gateway)."""

import json
import time
from collections import Counter

import httpx
from django.contrib import messages
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import apilane, apimanager, consolelinks, followup, gw_metrics, modelcost
from .models import Run, Step

OPERATOR = "Penn Medicine operator (console)"


def _live() -> dict:
    return {"sections": gw_metrics.checklist(), "targets": gw_metrics.targets()}


def home(request):
    return render(request, "demo/gw/home.html", {"sections": gw_metrics.checklist(), "access": gw_metrics.registry_record()["access"]})


def deck(request):
    return render(request, "demo/gw/deck.html", {"initial": json.dumps(_live()).replace("</", "<\\/"), "access": gw_metrics.registry_record()["access"]})


def deck_live(request):
    return JsonResponse(_live())


def registry_page(request):
    changes = Run.objects.filter(kind="registry", meta__agent=followup.AGENT)[:6]
    return render(request, "demo/gw/registry.html", {**gw_metrics.registry_record(), "changes": changes, "copy": followup.COPY,
                                                     "registry_url": consolelinks.omni("agents/followup-agent"), "contract_url": consolelinks.omni(f"apis/{consolelinks.FHIR}") + "#instances",
                                                     "tier_url": consolelinks.instance(consolelinks.FHIR, "tiers"), "policies_url": consolelinks.enhanced("apis", consolelinks.FHIR, consolelinks.FHIR),
                                                     "revocation": gw_metrics.revocation(), "can_sign_in": apimanager.configured()})


FOCUS = ("run", "15", "16", "18")   # layouts of the console page the deck asks for


def _console_context() -> dict:
    cohort = followup.latest("cohort")
    record = gw_metrics.registry_record()
    context = {"cohort": cohort, "copy": followup.latest("unregistered"), "copy_requests": followup.unregistered_requests(), "previews": followup.request_previews(), "read": followup.latest("read_a"), "write": followup.latest("write"),
               "grant": record["grant"], "access": record["access"], "patient_a": followup.PATIENT_A, "revocation": gw_metrics.revocation(),
               "can_sign_in": apimanager.configured(), "message_log_url": consolelinks.instance(consolelinks.FHIR, "message-logs")}
    if cohort:
        progress = cohort.meta.get("progress", {})
        total = progress.get("cohort") or 100
        context.update(progress=progress, pct=round(100 * progress.get("processed", 0) / total),
                       events=cohort.steps.filter(Q(name__in=["backoff", "run_started", "run_closed", "run_halted"]) | (Q(kind__in=["api", "token"]) & ~Q(status="ok"))).order_by("-start_ns")[:10],
                       forwarded=cohort.steps.filter(kind="sor").count(), worklist=(cohort.meta.get("worklist") or [])[:8],
                       worklist_total=len(cohort.meta.get("worklist") or []))
    return context


def console(request):
    template = "demo/gw/_console_live.html" if request.headers.get("HX-Request") else "demo/gw/console.html"
    # ?focus=run shows the cohort run and the live change alone; ?focus=15, 16 or 18 shows that step's box alone (one deck slide each)
    focus = request.GET.get("focus") if request.GET.get("focus") in FOCUS else ""
    return render(request, template, {**_console_context(), "focus": focus, "only": focus if focus != "run" else ""})


def _back(request):
    """Return to the page and layout the presenter was looking at."""
    if request.POST.get("next") != "console" and "focus" not in request.POST:
        return redirect("gw_registry")
    return redirect(f"/gateway/console/?focus={request.POST['focus']}" if request.POST.get("focus") in FOCUS else "/gateway/console/")


def _ready(request) -> bool:
    if not apilane.configured():
        messages.error(request, "The API is not on Anypoint yet. Run: python scripts/anypoint_api_gateway.py setup")
    return apilane.configured()


@require_POST
def act(request, action: str):
    """Steps 15, 16 and 18: one real call sequence to Omni Gateway each."""
    actions = {"unregistered": followup.probe_unregistered, "read": followup.read_patient_a, "write": followup.attempt_write}
    if action not in actions:
        return HttpResponse(status=404)
    if _ready(request):
        actions[action]()
    return _back(request)


@require_POST
def run_cohort(request):
    if Run.objects.filter(kind="api", meta__action="cohort", status="running").exists():
        messages.error(request, "followup-agent is already running.")
    elif _ready(request):
        followup.spawn(followup.start_cohort())
    return _back(request)


def _change(request, action: str):
    """Penn Medicine's live change, made in Anypoint API Manager. This signs in to Anypoint with the workshop account."""
    if not apimanager.configured():
        messages.error(request, "No Anypoint sign-in on this machine. Revoke the contract in the API Manager console instead; the agent is refused the same way.")
        return _back(request)
    try:
        change = apilane.registry_change(action, OPERATOR)
    except (apimanager.Failed, httpx.HTTPError, KeyError, StopIteration) as problem:
        messages.error(request, f"Anypoint did not {action} the contract: {str(problem).splitlines()[0][:200]}")
        return _back(request)
    if action == "restore":
        followup.spawn_await(change)
    return _back(request)


@require_POST
def revoke(request):
    return _change(request, "revoke")


@require_POST
def restore(request):
    return _change(request, "restore")


def audit(request):
    show = request.GET.get("show", "")
    steps = (gw_metrics.behind_gateway() if show == "arrived" else Step.objects.filter(kind__in=["api", "token"], detail__recorded_by__startswith="caller")).select_related("run").order_by("-start_ns")
    if show in ("refused", "throttled"):
        steps = steps.filter(status=show)
    sent = Step.objects.filter(kind__in=["api", "token"], detail__recorded_by="caller")
    counts = {s: sent.filter(status=s).count() for s in ("ok", "throttled", "refused")}
    return render(request, "demo/gw/audit.html", {"steps": steps[:150], "show": show, "counts": counts, "total": sent.count(),
                                                  "arrived": gw_metrics.behind_gateway().count(), "access": gw_metrics.registry_record()["access"]})


def audit_anypoint(request):
    """Anypoint's own per-minute record of the requests on the API instance, beside what this demo recorded for the same minutes."""
    sent = Step.objects.filter(kind__in=["api", "token"], detail__recorded_by="caller")
    first = sent.order_by("start_ns").values_list("start_ns", flat=True).first()
    start_ms = int(first / 1e6) - 60_000 if first else int(time.time() * 1000) - 3_600_000
    start_ms -= start_ms % 60_000  # whole minutes, as Anypoint keeps them
    ours = Counter(str(http) for http in sent.values_list("detail__http", flat=True))
    context = {"rows": [], "problem": "", "read_at": timezone.localtime().strftime("%H:%M:%S"), "compare": [],
               "since": time.strftime("%H:%M", time.localtime(start_ms / 1000))}
    access = gw_metrics.registry_record()["access"]
    api_id, client = (access.get("instance") or {}).get("id"), access.get("application") or {}
    if not apimanager.configured() or not api_id:
        context["problem"] = "This server has no Anypoint sign-in, so it cannot read Anypoint's metrics. The same numbers are on the API instance in API Manager."
    else:
        try:
            rows = apimanager.anypoint_requests(api_id, start_ms, int(time.time() * 1000), {client.get("client_id", ""): client.get("name", "")})
            theirs = Counter()
            for row in rows:
                theirs[row["status"]] += row["requests"]
            context.update(rows=rows, total=sum(theirs.values()), ours_total=sum(ours.values()),
                           compare=[{"status": s, "anypoint": theirs.get(s, 0), "ours": ours.get(s, 0)} for s in sorted(set(theirs) | set(ours))])
        except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError) as problem:
            context["problem"] = f"Anypoint did not return its metrics: {str(problem)[:200]}"
    return render(request, "demo/gw/_anypoint_requests.html", context)


def audit_gateway_log(request):
    """The gateway's own line for each request on the API instance, read from API Manager, matched to this demo's records by trace."""
    sent = Step.objects.filter(kind__in=["api", "token"], detail__recorded_by="caller")
    first = sent.order_by("start_ns").values_list("start_ns", flat=True).first()
    start_ms = int(first / 1e6) - 60_000 if first else int(time.time() * 1000) - 3_600_000
    context = {"rows": [], "problem": "", "read_at": timezone.localtime().strftime("%H:%M:%S"), "since": time.strftime("%H:%M", time.localtime(start_ms / 1000))}
    access = gw_metrics.registry_record()["access"]
    api_id, client = (access.get("instance") or {}).get("id"), access.get("application") or {}
    if not apimanager.configured() or not api_id:
        context["problem"] = "This server has no Anypoint sign-in, so it cannot read the gateway's log. The same lines are on the API instance in API Manager, under Logs."
    else:
        try:
            lines = apimanager.gateway_audit(api_id, start_ms, int(time.time() * 1000), {client.get("client_id", ""): client.get("name", "")})
            requests = [line for line in lines if line["kind"] == "request"]
            ours = set(sent.values_list("span_id", flat=True))
            theirs = {line["span_id"] for line in requests if line.get("span_id")}
            for line in requests:
                line["ours"] = line.get("span_id") in ours
            context.update(rows=requests[:400], total=len(requests), ours_total=len(ours), matched=len(ours & theirs), responses=[line for line in lines if line["kind"] == "response"][:400],
                           no_credentials=sum(1 for line in requests if not line.get("client_id")))
        except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError) as problem:
            context["problem"] = f"Anypoint did not return the gateway's log: {str(problem)[:200]}"
    return render(request, "demo/gw/_gateway_log.html", context)


COST_VIEWS = {"cost": "Cost close-out", "latency": "Latency added by the gateways", "ai-latency": "Latency added by the AI gateway", "api-latency": "Latency through the API gateway"}


def cost_context(show: str = "") -> dict:
    """show picks one part of the page for a deck slide: the cost close-out, or the latency of one gateway or both. Empty shows everything."""
    from . import session  # session reads this module's metrics

    rows = modelcost.calls()
    show = show if show in COST_VIEWS else ""
    return {"show": show, "heading": COST_VIEWS.get(show, "Latency and cost close-out"), "no_cost": show.endswith("latency"),
            "no_api_latency": show in ("cost", "ai-latency"), "no_ai_latency": show in ("cost", "api-latency"),
            "volume": gw_metrics.volume(), "lat": gw_metrics.latency(), "rate": gw_metrics.API_CALL_RATE_USD, "throttling": gw_metrics.throttling(),
            "closeout": next(s["items"] for s in session.sections() if s["key"] == "close"),   # with the presenter's marks
             "calls": list(reversed(rows))[:40], "calls_total": len(rows), "model": modelcost.summary(rows),
            "totals": modelcost.totals(rows), "savings": modelcost.savings(rows), "ai_lat": modelcost.latency(rows)}


def cost(request):
    return render(request, "demo/gw/cost.html", cost_context(request.GET.get("show", "")))


def chargeback(request):
    response = HttpResponse(gw_metrics.chargeback_csv(), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="pennmed-api-chargeback.csv"'
    return response
