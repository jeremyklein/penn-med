"""Pages for the AI Registry and Gateway demonstration, Scenario 2 (API gateway lane)."""

import json

from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from . import apilane, followup, gw_metrics
from .models import Run, Step

OPERATOR = "Penn operator (console)"


def _live() -> dict:
    return {"sections": gw_metrics.checklist(), "targets": gw_metrics.targets()}


def home(request):
    return render(request, "demo/gw/home.html", {"sections": gw_metrics.checklist()})


def deck(request):
    return render(request, "demo/gw/deck.html", {"initial": json.dumps(_live()).replace("</", "<\\/"), "access": gw_metrics.registry_record()["access"]})


def deck_live(request):
    return JsonResponse(_live())


def registry_page(request):
    changes = Run.objects.filter(kind="registry")[:6]
    return render(request, "demo/gw/registry.html", {**gw_metrics.registry_record(), "changes": changes, "copy": followup.COPY,
                                                     "revocation": gw_metrics.revocation()})


def _console_context() -> dict:
    cohort = followup.latest("cohort")
    record = gw_metrics.registry_record()
    context = {"cohort": cohort, "copy": followup.latest("unregistered"), "read": followup.latest("read_a"), "write": followup.latest("write"),
               "grant": record["grant"], "access": record["access"], "patient_a": followup.PATIENT_A, "revocation": gw_metrics.revocation()}
    if cohort:
        progress = cohort.meta.get("progress", {})
        total = progress.get("cohort") or 100
        context.update(progress=progress, pct=round(100 * progress.get("processed", 0) / total),
                       events=cohort.steps.exclude(kind="api", status="ok").exclude(kind="token", status="ok").order_by("-start_ns")[:10],
                       forwarded=cohort.steps.filter(kind="api", status="ok").count(), worklist=(cohort.meta.get("worklist") or [])[:8],
                       worklist_total=len(cohort.meta.get("worklist") or []))
    return context


def console(request):
    template = "demo/gw/_console_live.html" if request.headers.get("HX-Request") else "demo/gw/console.html"
    # ?focus=run puts the cohort run and the live change at the top (the deck's second console slide)
    return render(request, template, {**_console_context(), "focus": "run" if request.GET.get("focus") == "run" else ""})


def _back(request):
    """Return to the console in the layout the presenter was looking at."""
    return redirect("/gateway/console/?focus=run" if request.POST.get("focus") == "run" else "/gateway/console/")


def _http(request):
    return followup.transport(request.build_absolute_uri("/").rstrip("/"))


@require_POST
def act(request, action: str):
    """Steps 15, 16 and 18: one real call sequence through the gateway each."""
    actions = {"unregistered": followup.probe_unregistered, "read": followup.read_patient_a, "write": followup.attempt_write}
    if action not in actions:
        return HttpResponse(status=404)
    actions[action](http=_http(request))
    return _back(request)


@require_POST
def run_cohort(request):
    if Run.objects.filter(kind="api", meta__action="cohort", status="running").exists():
        messages.error(request, "followup-agent is already running.")
        return _back(request)
    run = followup.start_cohort(base_url=request.build_absolute_uri("/").rstrip("/"))
    followup.spawn(run)
    return _back(request)


@require_POST
def revoke(request):
    apilane.registry_change("revoke", followup.AGENT, OPERATOR)
    return _back(request) if request.POST.get("next") == "console" else redirect("gw_registry")


@require_POST
def restore(request):
    apilane.registry_change("restore", followup.AGENT, OPERATOR)
    return _back(request) if request.POST.get("next") == "console" else redirect("gw_registry")


def audit(request):
    steps = Step.objects.filter(kind__in=["api", "token"]).select_related("run").order_by("-start_ns")
    show = request.GET.get("show", "")
    if show in ("refused", "throttled"):
        steps = steps.filter(status=show)
    counts = {s: Step.objects.filter(kind__in=["api", "token"], status=s).count() for s in ("ok", "throttled", "refused")}
    return render(request, "demo/gw/audit.html", {"steps": steps[:150], "show": show, "counts": counts, "total": sum(counts.values())})


def cost(request):
    return render(request, "demo/gw/cost.html", {"volume": gw_metrics.volume(), "lat": gw_metrics.latency(), "rate": gw_metrics.API_CALL_RATE_USD,
                                                 "throttling": gw_metrics.throttling(), "closeout": gw_metrics.checklist()[1]["items"]})


def chargeback(request):
    response = HttpResponse(gw_metrics.chargeback_csv(), content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="pennmed-api-chargeback.csv"'
    return response
