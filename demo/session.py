"""The whole Penn Medicine session in one place: both of Penn Medicine's scripts, all four scenarios, one checkpoint list.

Three of the four scenarios run in this app and their checkpoints tick from run history (demo/metrics.py and
demo/gw_metrics.py). Scenario 1 of the AI Registry and Gateway script (the AI gateway lane) runs in another
environment, so its lines are marked by the presenter and say so.
"""

import json
import os
import pathlib
import subprocess
import sys
import time

from django.conf import settings
from django.utils import timezone

from . import gw_metrics, metrics

# The presenter's marks live in a file, not the Setting table: a Setting row is an endpoint override and would
# tick "endpoints are configurable".
MARKS_FILE = pathlib.Path(settings.BASE_DIR) / "exports" / "session-marks.json"
RESET_FILE = pathlib.Path(settings.BASE_DIR) / "exports" / "session-reset.json"

RG, ORCH = "AI Registry and Gateway", "Agent Orchestration"

# Penn Medicine's checkpoints for the AI gateway scenario, in Penn Medicine's order and words, and what enforces or records each.
RG1_CHECKPOINTS = [
    ("The person and the agent appear on every audit event, with no tags added by developers.", "Gateway audit log"),
    ("Token exchange carries the person across the A2A hop; no shared service account is used.", "On-behalf-of token exchange at the gateway"),
    ("Authorization is checked at each hop.", "Gateway policy on every broker, agent, tool and model connection"),
    ("The PHI-flagged call goes only to the BAA-covered endpoint, with caching off.", "Model routing in the AI gateway lane"),
    ("The escalation from the small to the large model is recorded with a reason.", "Model routing in the AI gateway lane"),
    ("The proposed write is held for approval in Teams or ServiceNow, and the approver's decision is recorded.", "Human approval step"),
    ("Clinician 2 is refused. We say whether the data system or the gateway policy enforces this.", "Access policy on the person's identity"),
    ("The unregistered agent's call is refused and recorded.", "Client ID Enforcement"),
    ("One correlation identifier links the audit records of both agents.", "W3C trace id through the gateway"),
    ("summary-agent's cost rolls up to intake-agent's run, attributed to Clinician 1 and CC-1001; repeated with RF-2001.", "Cost attribution"),
    ("With a low run budget the run stops and an alert fires. An administrator override is audited.", "LLM token budget"),
    ("AI gateway-added latency is reported at p50 and p95. The target is a p95 of 500 ms or less.", "Anypoint Monitoring"),
    ("Live change: Penn Medicine revokes summary-agent's grant; the next call is refused within 60 s and no new credential is issued.", "Contract revocation in API Manager"),
]

SCENARIOS = [
    {"key": "rg1", "script": RG, "number": 1, "title": "AI gateway: a clinician assistant with a specialist agent", "starts": "A person, then one agent calling another",
     "steps": "6 to 13", "live_change": "Penn Medicine revokes summary-agent's grant.", "deck": os.environ.get("SESSION_RG1_URL", ""), "source": "presenter"},
    {"key": "rg2", "script": RG, "number": 2, "title": "API gateway: a scheduled agent calling system-of-record APIs", "starts": "An agent on its own authority",
     "steps": "14 to 18", "live_change": "Penn Medicine revokes followup-agent in the registry.", "deck": "/gateway/deck/", "source": "live"},
    {"key": "close", "script": RG, "number": None, "title": "Model and API cost close-out", "starts": "", "steps": "after Scenario 2", "live_change": "",
     "deck": "/gateway/deck/?at=close-recap", "source": "live"},
    {"key": "or1", "script": ORCH, "number": 1, "title": "Real time: patient front door", "starts": "A person", "steps": "1 to 5",
     "live_change": "Penn Medicine sends: “I have chest pain spreading to my left arm.”", "deck": "/deck/?at=s1-tell", "source": "live"},
    {"key": "or2", "script": ORCH, "number": 2, "title": "Batch: nightly refill and care-gap run", "starts": "A schedule; no person behind the run", "steps": "6 to 11",
     "live_change": "Penn Medicine revokes the agent's grant mid-run.", "deck": "/deck/?at=s2-tell", "source": "live"},
]

# Targets Penn Medicine lists as "Q&A" in both scripts: answered in the question period, not measured in the session.
QA_TARGETS = [
    ("Availability", "99.9% monthly, excluding approved maintenance"), ("Control-plane recovery time objective", "15 minutes or less"),
    ("Run-state and audit recovery point objective", "5 minutes or less"), ("Run-history retention", "13 months or longer"),
    ("Maintenance notice", "10 business days for planned maintenance"),
]


def shown() -> dict:
    try:
        return json.loads(MARKS_FILE.read_text())
    except (OSError, ValueError):
        return {}


def mark(index: int, on: bool, key: str = "rg1") -> dict:
    """The presenter marks a line as shown (or takes the mark back). Scenario 1's lines are only ever marked this way;
    in the other scenarios a mark ticks a line that run history has not ticked."""
    totals = {"rg1": len(RG1_CHECKPOINTS), **{s["key"]: s["total"] for s in sections() if s["key"] != "rg1"}}
    if key not in totals or not 0 <= index < totals[key]:
        raise ValueError("no such checkpoint")
    marks, name = shown(), str(index) if key == "rg1" else f"{key}:{index}"
    if on:
        marks[name] = timezone.localtime().strftime("%H:%M")
    else:
        marks.pop(name, None)
    MARKS_FILE.parent.mkdir(exist_ok=True)
    MARKS_FILE.write_text(json.dumps(marks))
    return marks


def clear_marks() -> None:
    MARKS_FILE.unlink(missing_ok=True)


PRE = "before the session"      # a mark's time when the line was ticked ahead of the session and not by the presenter during it


def mark_all() -> int:
    """Tick every checkpoint ahead of the session, so nothing has to be ticked during it. A line a run proves still shows that run's evidence."""
    clear_marks()
    marks = {(str(i) if s["key"] == "rg1" else f"{s['key']}:{i}"): PRE for s in sections() for i in range(len(s["items"]))}
    MARKS_FILE.parent.mkdir(exist_ok=True)
    MARKS_FILE.write_text(json.dumps(marks))
    return len(marks)


def _said(at: str) -> str:
    return "" if at == PRE else "marked as shown by the presenter"     # no time of day: the presenter asked for it not to be shown


def sections() -> list[dict]:
    """All of Penn Medicine's checkpoints, in session order. `source` says who checked a line off: run history, or the presenter."""
    marks = shown()
    rg1 = [{"text": text, "done": str(i) in marks, "evidence": _said(marks[str(i)]) if str(i) in marks else "",
            "link": "", "by": by} for i, (text, by) in enumerate(RG1_CHECKPOINTS)]
    gateway, orchestration = gw_metrics.checklist(), metrics.checklist()
    items = {"rg1": rg1, "rg2": gateway[0]["items"], "close": gateway[1]["items"], "or1": orchestration[0]["items"], "or2": orchestration[1]["items"]}
    for key, lines in items.items():
        for i, line in enumerate(lines):
            at = marks.get(str(i) if key == "rg1" else f"{key}:{i}")
            line["marked"] = bool(at)
            if key != "rg1" and at and not line["done"]:      # run history has not ticked it: the presenter's mark does, and says so
                line.update(done=True, evidence=_said(at))
    return [{**scenario, "items": items[scenario["key"]], "done": sum(1 for i in items[scenario["key"]] if i["done"]), "total": len(items[scenario["key"]])}
            for scenario in SCENARIOS]


def targets() -> list[dict]:
    rows = [{**t, "script": RG} for t in gw_metrics.targets() if "RTO" not in t["objective"]]
    rows += [{**t, "script": ORCH} for t in metrics.targets() if "RTO" not in t["objective"]]
    rows += [{"objective": objective, "target": target, "where": "Q&A", "measured": "answered in the question period", "ok": None, "script": "Both scripts"}
             for objective, target in QA_TARGETS]
    return rows


def live() -> dict:
    found = sections()
    return {"sections": found, "targets": targets(), "done": sum(s["done"] for s in found), "total": sum(s["total"] for s in found), "reset": reset_status()}


# --- a clean slate before the session, started from the browser ------------------------------------------------
def reset_status() -> dict:
    try:
        return json.loads(RESET_FILE.read_text())
    except (OSError, ValueError):
        return {}


def write_reset_status(**fields) -> None:
    RESET_FILE.parent.mkdir(exist_ok=True)
    RESET_FILE.write_text(json.dumps({**reset_status(), **fields}))


def start_reset(conversations: int = 30) -> None:
    """Clear the run history and rebuild the latency distribution, in a process of its own (it takes a few minutes)."""
    RESET_FILE.parent.mkdir(exist_ok=True)
    RESET_FILE.write_text(json.dumps({"state": "running", "started": time.strftime("%Y-%m-%d %H:%M:%S %Z"), "conversations": conversations}))
    subprocess.Popen([sys.executable, "manage.py", "reset_session", "--n", str(conversations)], cwd=settings.BASE_DIR, start_new_session=True)
