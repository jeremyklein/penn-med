"""The session deck (all four scenarios), the presenter's script, and the pre-flight page."""

import json
import os
import pathlib
import re

import httpx
import markdown
from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.safestring import mark_safe
from django.views.decorators.http import require_POST

from . import anypoint, apilane, architecture, consolelinks, features, session
from .models import Run

SCRIPT = pathlib.Path(settings.BASE_DIR) / "docs" / "demo-script-full-session.md"


OPENING = {"Slide 1": "title", "Slide 2": "agenda", "Slide 3": "fabric", "Slide 4": "scenarios"}
CLOSING = {"Your checkpoint list": "checklist", "Shared technical targets": "targets", "Your records": "records", "Questions": "questions", "The walk-through film": "film"}


def script_by_slide(scenarios: list[dict]) -> dict[str, str]:
    """The presenter's script cut up by slide: what the deck shows under a slide when N is pressed.

    A feature's three slides (tell, show, tell) all get that feature's section. A scenario's opening slides get the
    text above its first feature, and its closing slide gets what follows its last one."""
    html = lambda text: markdown.markdown(text.strip(), extensions=["tables", "fenced_code"]) if text.strip() else ""  # noqa: E731
    out, order = {}, {s["key"]: [f["key"] for f in s["features"]] for s in scenarios}
    for block in re.split(r"(?m)^(?=## )", SCRIPT.read_text()):
        head = block.split("\n", 1)[0]
        if not (head.startswith("## Opening") or head.startswith("## Closing") or "<!-- features:" in block):
            continue
        named = OPENING if head.startswith("## Opening") else CLOSING
        for key in re.findall(r"<!-- features:(\w+) -->", block) or [""]:
            if not key:                                                   # opening and closing: one section a slide
                for section in re.split(r"(?m)^(?=### )", block)[1:]:
                    for title, slide in named.items():
                        if section.startswith(f"### {title}"):
                            out[slide] = html(section)
                continue
            before, rest = block.split(f"<!-- features:{key} -->", 1)
            inside, after = rest.split(f"<!-- /features:{key} -->", 1)
            intro = before.split("<!-- /features:")[-1].split("-->", 1)[-1] if "<!-- /features:" in before else before
            after = after.split("<!-- features:")[0]
            for slide in (key, f"{key}-arch", f"{key}-fabric"):     # -fabric: the Agent Fabric picture that follows Scenario 1's architecture
                out[slide] = html(intro)
            out[f"{key}-check"] = out[f"{key}-recap"] = html(after) or html(intro)
            for feature, section in zip(order.get(key, []), re.split(r"(?m)^(?=### )", inside)[1:], strict=False):
                for phase in ("tell", "show", "saw"):
                    out[f"{key}-{feature}-{phase}"] = html(section)
    return {slide: text for slide, text in out.items() if text}


def deck(request):
    scenarios = features.with_evidence(session.sections())
    for scenario in scenarios:      # a feature shown on an Anypoint page opens it in a new tab: Anypoint pages do not load inside the deck
        for feature in scenario["features"]:
            if feature.get("open"):
                feature["open_url"] = consolelinks.resolve(feature["open"])
    return render(request, "demo/session/deck.html", {"initial": json.dumps(session.live()).replace("</", "<\\/"), "scn": {s["key"]: s for s in scenarios}, "arch": architecture.ARCHITECTURE,
                                                      "script": json.dumps(script_by_slide(scenarios)).replace("</", "<\\/"),
                                                      "video": os.environ.get("SESSION_VIDEO_URL", "/media/pennmed-session-walkthrough.mp4")})


def live(request):
    return JsonResponse(session.live())


@require_POST
def mark(request):
    try:
        session.mark(int(request.POST.get("index", "-1")), request.POST.get("on") == "1", request.POST.get("key", "rg1"))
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
