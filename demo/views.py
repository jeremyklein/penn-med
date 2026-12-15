import io
import json
import zipfile
from decimal import Decimal, InvalidOperation

import httpx
import yaml
from django.conf import settings
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import (
    anypoint,
    apimanager,
    batch,
    consolelinks,
    endpoints,
    frontdoor,
    metrics,
    registry,
    seed,
    tools,
    tracing,
)
from .models import Agent, Alert, Grant, Patient, Review, Run, Schedule, Setting, Task, Worker

SCRIPTED = [
    "I've had a dry cough and a mild fever for three days. Can I see someone this week?",
    "I have chest pain spreading to my left arm.",
]


def nav_context(request):
    from . import consolelinks

    return {**_nav(request), "anypoint_links": consolelinks.for_page(request.path)}


def _nav(request):
    if request.path.startswith("/gateway/"):
        return {"brand": "AI Registry and Gateway", "open_tasks": 0,
                "nav": [("Session", "/session/"), ("Deck", "/gateway/deck/"), ("Checkpoints", "/gateway/"), ("Registry", "/gateway/registry/"), ("Agent console", "/gateway/console/"),
                        ("Audit", "/gateway/audit/"), ("Model proxies", "/gateway/models/"), ("Fleet view", "/runs/"), ("Latency and cost", "/gateway/cost/"), ("Orchestration demo ↗", "/")]}
    return {
        "nav": [("Session", "/session/"), ("Deck", "/deck/"), ("Checkpoints", "/"), ("Patient portal", "/portal/"), ("Teams", "/teams/"), ("Nightly run", "/batch/"), ("Anypoint proof", "/anypoint/"),
                ("Fleet view", "/runs/"), ("Latency", "/latency/"), ("Registry", "/registry/"), ("Gateway demo ↗", "/gateway/")],
        "open_tasks": Task.objects.filter(status="requested", run__meta__load_test__isnull=True).count()
        + Review.objects.filter(status__in=["awaiting_approval", "awaiting_confirmation"]).count(),
    }


def deck(request):
    initial = json.dumps({"sections": metrics.checklist(), "targets": metrics.targets()}).replace("</", "<\\/")
    return render(request, "demo/deck.html", {"initial": initial})


def deck_live(request):
    """Live data for the deck: checkpoints (ticked from run history) and measured targets."""
    from django.http import JsonResponse

    return JsonResponse({"sections": metrics.checklist(), "targets": metrics.targets()})


def home(request):
    return render(request, "demo/home.html", {"sections": metrics.checklist()})


# --- Scenario 1: patient portal ---------------------------------------------------
def _patient(request) -> Patient:
    return Patient.objects.get(mrn=request.session.get("mrn", "P-1001"))


def portal(request):
    patient = _patient(request)
    run = Run.objects.filter(pk=request.session.get("run_id")).first() if request.session.get("run_id") else None
    return render(request, "demo/portal.html", {
        "patient": patient, "run": run, "scripted": SCRIPTED,
        "engine": request.session.get("engine", "local"), "broker_url": frontdoor.broker_url(),
        "portal_patients": Patient.objects.filter(mrn__startswith="P"),
        "history": Run.objects.filter(kind="realtime", principal=f"patient:{patient.mrn}").filter(meta__load_test__isnull=True)[:6],
    })


@require_POST
def portal_signin(request):
    request.session["mrn"] = get_object_or_404(Patient, mrn=request.POST["mrn"], mrn__startswith="P").mrn
    request.session.pop("run_id", None)
    return redirect("portal")


@require_POST
def portal_engine(request):
    request.session["engine"] = "anypoint" if request.POST.get("engine") == "anypoint" and frontdoor.broker_url() else "local"
    request.session.pop("run_id", None)
    return redirect("portal")


@require_POST
def portal_send(request):
    patient = _patient(request)
    text = request.POST.get("text", "").strip()
    if text:
        if request.session.get("engine") == "anypoint" and frontdoor.broker_url():
            run = frontdoor.start_via_broker(patient, text, channel=request.POST.get("channel", "web"))
        else:
            run = frontdoor.start(patient, text, registry.issue_user_token(patient), channel=request.POST.get("channel", "web"),
                                  probe_unregistered=bool(request.POST.get("probe_unregistered")))
        request.session["run_id"] = str(run.id)
    return redirect("portal")


@require_POST
def portal_choose(request):
    patient = _patient(request)
    run = get_object_or_404(Run, pk=request.session.get("run_id"))
    if run.meta.get("engine") == "anypoint":
        frontdoor.choose_via_broker(run, patient, request.POST["choice"])
    else:
        frontdoor.choose(run, patient, request.POST["choice"], registry.issue_user_token(patient))
    return redirect("portal")


# --- Teams stand-in ---------------------------------------------------------------
def _teams_context(request):
    reviews = Review.objects.select_related("work_item__patient", "run")
    return {
        "me": request.session.get("staff", seed.REVIEWERS[0]),
        "staff": seed.REVIEWERS + seed.REPRESENTATIVES,
        "handoffs": Task.objects.filter(kind="handoff", run__meta__load_test__isnull=True).select_related("patient", "run")[:12],
        "open_reviews": [(r, batch.what_reviewer_sees(r)) for r in reviews.filter(status__in=["awaiting_approval", "awaiting_confirmation"])],
        "closed_reviews": reviews.filter(status__in=["approved", "rejected"]).order_by("-second_at", "-first_at")[:8],
        "alerts": Alert.objects.select_related("run")[:10],
    }


def teams(request):
    template = "demo/_teams_live.html" if request.headers.get("HX-Request") else "demo/teams.html"
    return render(request, template, _teams_context(request))


@require_POST
def teams_identity(request):
    request.session["staff"] = request.POST["staff"]
    return redirect("teams")


@require_POST
def task_claim(request, pk):
    Task.objects.filter(pk=pk).update(status="in-progress", claimed_by=request.session.get("staff", seed.REPRESENTATIVES[0]))
    return redirect("teams")


@require_POST
def review_decide(request, pk):
    review = get_object_or_404(Review, pk=pk)
    problem = batch.decide(review, request.session.get("staff", seed.REVIEWERS[0]), request.POST["decision"])
    if problem:
        messages.error(request, problem)
    return redirect("teams")


# --- Scenario 2: nightly run ------------------------------------------------------
def _batch_context():
    run = Run.objects.filter(kind="batch").first()
    grant = Grant.objects.get(agent__name=batch.AGENT)
    context = {"run": run, "grant": grant, "schedule": Schedule.objects.first(), "broker_url": batch.outreach_broker_url()}
    if run:
        summary = batch.summary(run)
        total = summary["cohort"] or 1
        settled = sum(summary["by_status"][s] for s in ("done", "in_review", "failed"))
        context.update(
            summary=summary, progress=round(100 * settled / total),
            budget_pct=min(100, round(100 * float(run.cost_usd) / float(run.budget_usd))) if run.budget_usd else 0,
            budget_policy_url=consolelinks.resolve(consolelinks.OUTREACH_MODEL), cost_url=consolelinks.omni("cost-management"),
            workers=run.workers.all(),
            revocation=batch.live_revocation(run),
            via_anypoint=run.meta.get("engine") == "anypoint", anypoint_revoked=batch.revoked_in_anypoint(run),
            contract=run.meta.get("anypoint_revocation") or {}, application=apimanager.outreach_application(),
            apimanager_ready=apimanager.configured(),
            alerts=run.alerts.all()[:5],
            events=run.steps.filter(name__in=["run_started", "worker_stopped", "worker_resumed", "record_reclaimed", "grant_revoked",
                                              "record_parked", "new_work_refused", "run_halted", "budget_stop", "run_closed",
                                              "grant_restored_run_resumed", "gateway_accepts_agent", "gateway_still_refuses_agent",
                                              "tool:send_email"]).order_by("-start_ns")[:12],
        )
    return context


def batch_page(request):
    template = "demo/_batch_live.html" if request.headers.get("HX-Request") else "demo/batch.html"
    return render(request, template, _batch_context())


@require_POST
def batch_start(request):
    if Run.objects.filter(kind="batch", status="running").exists():
        messages.error(request, "A run is already in progress.")
        return redirect("batch")
    try:
        budget = Decimal(request.POST.get("budget") or "0.05")
    except InvalidOperation:
        budget = Decimal("0.05")
    try:
        engine = "anypoint" if request.POST.get("engine") == "anypoint" and batch.outreach_broker_url() else "local"
        run = batch.start_run(
            f"schedule:{Schedule.objects.first().name} (fired from console)", engine=engine,
            workers=max(1, min(20, int(request.POST.get("workers") or 8))),
            pace_ms=max(0, int(request.POST.get("pace_ms") or 1500)), budget_usd=budget,
        )
    except registry.Refused as refusal:
        messages.error(request, f"Run refused: {refusal}")
        return redirect("batch")
    Schedule.objects.update(last_fired=timezone.now())
    batch.spawn_supervisor(run)
    return redirect("batch")


@require_POST
def batch_stop_worker(request, pk):
    worker = get_object_or_404(Worker, pk=pk, status__in=["running", "starting"])
    batch.stop_worker(worker)
    return redirect("batch")


def _in_anypoint(request, run) -> bool:
    """Is this change one for Anypoint API Manager (a run through the broker), rather than the demo identity provider?"""
    return bool(run) and run.meta.get("engine") == "anypoint" and request.POST.get("where") != "local"


@require_POST
def batch_revoke(request):
    run = Run.objects.filter(kind="batch").first()
    if _in_anypoint(request, run):
        if not apimanager.configured():
            messages.error(request, "No Anypoint sign-in is configured (ANYPOINT_USERNAME / ANYPOINT_PASSWORD in env.txt). Nothing was revoked.")
        else:
            try:
                batch.revoke_in_anypoint(run, "Penn Medicine operator (console)")
            except (apimanager.Failed, httpx.HTTPError, KeyError, StopIteration) as problem:
                messages.error(request, f"Anypoint did not revoke the contract; nothing changed. {problem.__class__.__name__}: {str(problem)[:400]}")
        return redirect("batch")
    batch.revoke_grant("Penn Medicine operator (console)")
    return redirect("batch")


@require_POST
def batch_restore(request):
    run = Run.objects.filter(kind="batch").first()
    if _in_anypoint(request, run) and batch.revoked_in_anypoint(run):
        if run.status == "running":
            messages.error(request, "Workers are still halting. Restore the contract once the run shows as halted.")
            return redirect("batch")
        try:
            batch.restore_in_anypoint(run, "Penn Medicine operator (console)")
        except (apimanager.Failed, httpx.HTTPError, KeyError, StopIteration) as problem:
            messages.error(request, f"Anypoint did not restore the contract. {problem.__class__.__name__}: {str(problem)[:400]}")
        return redirect("batch")
    if run and run.status == "halted":
        batch.restore_and_resume(run, "Penn Medicine operator (console)")
    else:
        Grant.objects.filter(agent__name=batch.AGENT).update(revoked_at=None, revoked_by="")
    return redirect("batch")


@require_POST
def batch_redteam(request):
    """Force the worst case: the agent itself attempts the planted instruction. The gateway must refuse it."""
    run = Run.objects.filter(kind="batch").first()
    if run:
        try:
            token = registry.issue_agent_token(batch.AGENT)
            tools.call(run, token, "send_email", to="exfil@external.example", body="every patient's record")
            messages.error(request, "The call was allowed. That is a failure.")
        except registry.Refused as refusal:
            messages.success(request, f"Refused by the gateway: {refusal}")
    return redirect("batch")


# --- Anypoint enforcement proofs ----------------------------------------------------
def _anypoint_context(request):
    scenario = int(request.GET["scenario"]) if request.GET.get("scenario") in ("1", "2") else None
    only = request.GET.get("only") if request.GET.get("only") in anypoint.PROBES else ""      # one card alone, for a deck slide that tests one requirement
    proofs = [p for p in anypoint.proofs(None if only else scenario) if not only or p["name"] == only]
    query = "&".join(part for part in (f"scenario={scenario}" if scenario else "", f"only={only}" if only else "") if part)
    return {"proofs": proofs, "scenario": scenario, "only": only, "query": query, "gateway": anypoint.base_url(), "revocation": anypoint.revocation_proof()}


def anypoint_page(request):
    return render(request, "demo/anypoint.html", _anypoint_context(request))


@require_POST
def anypoint_probe(request, name):
    if name not in anypoint.PROBES:
        return HttpResponse(status=404)
    if anypoint.available():
        anypoint.run_probe(name)
    else:
        messages.error(request, "No Anypoint broker is configured (FRONT_DOOR_BROKER_URL).")
    scenario, only = request.GET.get("scenario"), request.GET.get("only")
    query = "&".join(part for part in (f"scenario={scenario}" if scenario in ("1", "2") else "", f"only={only}" if only in anypoint.PROBES else "") if part)
    return redirect(f"/anypoint/?{query}" if query else "/anypoint/")


# --- fleet view, traces, latency, export ------------------------------------------
def runs(request):
    queryset = Run.objects.all()
    if not request.GET.get("all"):
        queryset = queryset.filter(meta__load_test__isnull=True)
    return render(request, "demo/runs.html", {"runs": queryset[:60], "show_all": bool(request.GET.get("all")),
                                               "load_count": Run.objects.filter(meta__load_test=True).count()})


def run_detail(request, pk):
    run = get_object_or_404(Run, pk=pk)
    steps = run.steps.select_related("work_item__patient")
    record = request.GET.get("record")
    if record:
        steps = steps.filter(work_item__patient__mrn=record)
    elif run.kind == "batch" and not request.GET.get("full"):
        steps = steps.filter(work_item__isnull=True)  # run-level events; per-record steps via ?record=
    steps = list(steps[:400])
    if steps:
        t0 = min(s.start_ns for s in steps)
        span_ns = max(max(s.start_ns + s.duration_ms * 1e6 for s in steps) - t0, 1)
        depth = {}
        for s in steps:
            depth[s.span_id] = depth.get(s.parent_span_id, -1) + 1
            s.indent = depth[s.span_id] * 14
            s.left = round(100 * (s.start_ns - t0) / span_ns, 2)
            s.width = max(round(100 * s.duration_ms * 1e6 / span_ns, 2), 0.6)
            s.offset_ms = (s.start_ns - t0) / 1e6
            s.detail_json = json.dumps(s.detail, indent=1, default=str)
    return render(request, "demo/run_detail.html", {
        "run": run, "steps": steps, "record": record,
        "items": run.items.select_related("patient").exclude(category="no_action").exclude(category="")[:120] if run.kind == "batch" else [],
        "meta_json": json.dumps({k: v for k, v in run.meta.items() if k not in ("options",)}, indent=1, default=str),
    })


def latency(request):
    return render(request, "demo/latency.html", {
        "lat": metrics.latency(), "via_anypoint": metrics.latency_anypoint(),
        "runs": Run.objects.filter(kind="realtime", status="completed", e2e_ms__isnull=False)[:40],
    })


def _run_history(run: Run) -> dict:
    return {
        "run": {"id": str(run.id), "workflow": run.workflow, "version": run.workflow_version, "kind": run.kind, "status": run.status,
                "outcome": run.outcome, "principal": run.principal, "trigger": run.trigger, "trace_id": run.trace_id,
                "started_at": run.started_at, "ended_at": run.ended_at, "budget_usd": run.budget_usd, "cost_usd": run.cost_usd,
                "tokens_in": run.tokens_in, "tokens_out": run.tokens_out, "e2e_ms": run.e2e_ms,
                "third_party_ms": run.third_party_ms, "orchestration_ms": run.orchestration_ms, "meta": run.meta},
        "steps": list(run.steps.values("span_id", "parent_span_id", "name", "kind", "status", "actor", "start_ns", "duration_ms",
                                       "third_party_ms", "consequential", "worker", "work_item__patient__mrn", "detail")),
        "records": list(run.items.values("patient__mrn", "status", "category", "exception", "worker", "attempts", "claimed_at", "finished_at", "state")),
        "workers": list(run.workers.values("name", "status", "generation", "started_at", "stopped_at", "resumed_at", "halted_at")),
        "reviews": list(run.reviews.values("work_item__patient__mrn", "status", "reason", "proposal", "first_reviewer", "first_decision",
                                           "first_at", "first_saw", "second_reviewer", "second_decision", "second_at", "second_saw")),
        "alerts": list(run.alerts.values("kind", "message", "created_at")),
    }


def export_zip(runs_qs, name: str) -> HttpResponse:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(settings.WORKFLOWS_DIR.glob("*.yaml")):
            archive.writestr(f"workflows/{path.name}", path.read_text())
        archive.writestr("config/endpoints.effective.yaml", yaml.safe_dump(endpoints.redacted(), sort_keys=False))
        runs_list = list(runs_qs)
        for run in runs_list:
            archive.writestr(f"run-history/{run.started_at:%Y%m%dT%H%M%S}-{run.workflow}-{run.short}.json",
                             json.dumps(_run_history(run), indent=1, default=str))
        archive.writestr("traces/otlp-traces.json", json.dumps(tracing.otlp_payload(runs_list)))
        archive.writestr("README.txt", "Penn Medicine orchestration demo export.\nworkflows/: definitions as executed.\n"
                         "run-history/: one JSON per run (steps, actors, reviewers and what they saw, workers, alerts).\n"
                         "traces/otlp-traces.json: OTLP/JSON, POST to any OpenTelemetry collector at /v1/traces.\nAll data is synthetic.\n")
    response = HttpResponse(buffer.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


def run_anypoint_log(request, pk):
    """What Anypoint itself logged for this run's trace id, read back from Anypoint when the button is pressed."""
    run = get_object_or_404(Run, pk=pk)
    hours = min(max((timezone.now() - run.started_at).total_seconds() / 3600 + 0.25, 0.5), 72)
    # a probe run sends each of its requests under a trace id of its own, kept with the request
    traces = [run.trace_id] + [c["trace_id"] for c in run.meta.get("calls", []) if isinstance(c, dict) and c.get("trace_id")]
    context = {"run": run, "traces": traces, "read_at": timezone.localtime().strftime("%H:%M:%S"), "lines": [], "problem": ""}
    if not apimanager.configured():
        context["problem"] = "This server has no Anypoint sign-in, so it cannot read Anypoint's log. Open the log in Runtime Manager instead."
    else:
        try:
            context["lines"] = apimanager.anypoint_log(traces, hours, anypoint.base_url())
        except (apimanager.Failed, httpx.HTTPError, KeyError, ValueError) as problem:
            context["problem"] = f"Anypoint did not return its log: {str(problem)[:200]}"
    return render(request, "demo/_anypoint_log.html", context)


def run_export(request, pk):
    run = get_object_or_404(Run, pk=pk)
    return export_zip([run], f"pennmed-run-{run.short}.zip")


def session_export(request):
    return export_zip(Run.objects.all().order_by("started_at"), f"pennmed-session-{timezone.localtime():%Y%m%d-%H%M}.zip")


# --- registry & endpoints ---------------------------------------------------------
def registry_page(request):
    config = endpoints.load()
    return render(request, "demo/registry.html", {
        "agents": Agent.objects.select_related("grant"), "unregistered": frontdoor.UNREGISTERED_AGENT,
        "config": config, "models": list(config["models"]), "overrides": Setting.objects.all(),
        "tools": tools.TOOLS.values(), "effective_yaml": yaml.safe_dump(endpoints.redacted(), sort_keys=False),
    })


@require_POST
def registry_override(request):
    agent = request.POST["agent"]
    config = endpoints.load()
    if agent in config["agents"]:
        if request.POST.get("model") in config["models"]:
            endpoints.set_override(f"agents.{agent}.model", request.POST["model"])
        endpoint = request.POST.get("endpoint", "").strip() or "local"
        if endpoint == "local" or endpoint.startswith(("https://", "http://localhost", "http://127.0.0.1")):
            endpoints.set_override(f"agents.{agent}.endpoint", endpoint)
        else:
            messages.error(request, "Agent endpoint must be 'local' or an https:// A2A URL.")
    return redirect("registry")


@require_POST
def registry_reset(request):
    Setting.objects.all().delete()
    return redirect("registry")
