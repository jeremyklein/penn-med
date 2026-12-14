"""The session deck (all four scenarios), the presenter's script, and the pre-flight page."""

import json
import os
import pathlib

import httpx
import markdown
from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from . import anypoint, apilane, architecture, features, session
from .models import Run

SCRIPT = pathlib.Path(settings.BASE_DIR) / "docs" / "demo-script-full-session.md"


def deck(request):
    scenarios = features.with_evidence(session.sections())
    return render(request, "demo/session/deck.html", {"initial": json.dumps(session.live()).replace("</", "<\\/"), "scn": {s["key"]: s for s in scenarios}, "arch": architecture.ARCHITECTURE,
                                                      "video": os.environ.get("SESSION_VIDEO_URL", "/media/pennmed-demo-walkthrough.mp4")})


def live(request):
    return JsonResponse(session.live())


@require_POST
def mark(request):
    try:
        session.mark(int(request.POST.get("index", "-1")), request.POST.get("on") == "1")
    except ValueError:
        return JsonResponse({"error": "no such checkpoint"}, status=400)
    return JsonResponse(session.live())


def script(request):
    html = markdown.markdown(SCRIPT.read_text(), extensions=["tables", "fenced_code", "toc"])
    return render(request, "demo/session/script.html", {"script": mark_safe(html)})  # our own file, not user input


def _answers(url: str, headers: dict | None = None) -> str:
    try:
        return str(httpx.get(url, headers=headers or {}, timeout=10).status_code)
    except httpx.HTTPError as problem:
        return problem.__class__.__name__


def _checks() -> list[dict]:
    """What "two minutes before" asks for, asked of the real gateway. Each line: what, what came back, good or not."""
    found = []
    for label, env in (("Front-door broker", "FRONT_DOOR"), ("Outreach broker", "OUTREACH")):
        url = os.environ.get(f"{env}_BROKER_URL", "")
        got = _answers(url + ".well-known/agent-card.json", {"client_id": os.environ.get(f"{env}_CLIENT_ID", ""), "client_secret": os.environ.get(f"{env}_CLIENT_SECRET", "")}) if url else "not configured"
        found.append({"what": f"{label} answers its registered caller", "got": got, "ok": got == "200",
                      "fix": "401 means the contract is revoked: restore it on the nightly run page. Anything else: the gateway or the network deploy."})
    got = _answers(apilane.gateway_url() + "/fhir/Patient") if apilane.configured() else "not configured"
    found.append({"what": "FHIR API on the gateway refuses a caller with no credentials", "got": got, "ok": got == "401", "fix": "Anything but 401: the API instance or its policies. Run the gateway setup again."})
    probe = anypoint.latest("person_carried")
    found.append({"what": "Latest identity probe through the front-door broker", "got": probe.outcome if probe else "not run since the last reset", "ok": bool(probe and probe.outcome == "enforced"),
                  "fix": "Open Anypoint proof and press Test it now. It proves broker, gateway and tools server end to end."})
    conversations = Run.objects.filter(meta__load_test__isnull=False).count()
    found.append({"what": "Front-door conversations behind the latency percentiles", "got": str(conversations), "ok": conversations >= 20, "fix": "Reset below: it rebuilds the distribution."})
    return found


def prep(request):
    return render(request, "demo/session/prep.html", {"checks": _checks() if request.GET.get("check") else None, "reset": session.reset_status(),
                                                      "runs": Run.objects.count(), "sections": session.sections()})


@require_POST
def reset(request):
    if request.POST.get("confirm", "").strip() != "RESET":
        messages.error(request, "Nothing was reset. Type RESET in the box to confirm.")
    elif session.reset_status().get("state") in ("running", "building latency distribution"):
        messages.error(request, "A reset is already running.")
    else:
        session.start_reset()
        messages.success(request, "Reset started: run history cleared, then 30 front-door conversations to rebuild the latency percentiles. It takes a few minutes.")
    return redirect("session_prep")
