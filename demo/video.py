"""The narrated walk-through video: the narration, and how each recorded clip is fitted to its voiceover.

scripts/record_video.py drives the demo and writes one screen recording plus the time each segment took.
scripts/build_video.py cuts that recording into segments, fits each to its voiceover and joins them.
Nothing here touches the browser, the network or ffmpeg, so it can be tested.
"""

import hashlib
import json
import re
from pathlib import Path

NARRATION_FILE = Path(__file__).resolve().parent.parent / "scripts" / "video_narration.json"
WORDS_PER_SECOND = 2.5      # used only until the real voiceover exists
LEAD_S, TAIL_S = 0.35, 0.6  # silence before and after the voice in every segment

# How the voice should say what the page shows. Applied to the text sent to the voice, never to the captions.
SAY = [(r"\bFHIR\b", "fire"), (r"\bSLA\b", "S L A"), (r"\b401\b", "four oh one"), (r"\b429\b", "four twenty-nine")]


def load_narration(path: Path = NARRATION_FILE) -> list[dict]:
    segments = json.loads(Path(path).read_text())
    seen = set()
    for segment in segments:
        if not segment.get("id") or not segment.get("text", "").strip():
            raise ValueError(f"narration segment needs an id and text: {segment}")
        if segment["id"] in seen:
            raise ValueError(f"narration segment id used twice: {segment['id']}")
        seen.add(segment["id"])
    return segments


def text_for(segment: dict, variants: list[str] | None = None) -> str:
    """The words for this recording: a segment can say something different when the recording was made differently."""
    for name in variants or []:
        if name in segment.get("variants", {}):
            return segment["variants"][name]
    return segment["text"]


def spoken(text: str) -> str:
    for pattern, said in SAY:
        text = re.sub(pattern, said, text)
    return text


def audio_name(segment_id: str, text: str) -> str:
    """Named for the words, so a changed line gets a new file and an unchanged one is not generated again."""
    return f"{segment_id}-{hashlib.sha1(spoken(text).encode()).hexdigest()[:8]}.mp3"


def estimate_seconds(text: str) -> float:
    return round(len(text.split()) / WORDS_PER_SECOND, 2)


def fit(clip_s: float, voice_s: float) -> dict:
    """Fit a recorded clip to its voiceover.

    A clip longer than the voice (waiting on a model, a batch run) is played faster; a shorter one holds its last
    frame. Either way the segment lasts exactly the voice plus the lead and tail.
    """
    duration = round(LEAD_S + voice_s + TAIL_S, 3)
    if clip_s <= 0:
        raise ValueError("a recorded clip has no length")
    if clip_s > duration:
        return {"duration": duration, "speed": round(clip_s / duration, 4), "hold_s": 0.0}
    return {"duration": duration, "speed": 1.0, "hold_s": round(duration - clip_s, 3)}


def plan(segments: list[dict], marks: dict, voice_seconds: dict[str, float]) -> list[dict]:
    """One entry per recorded segment, in narration order: where to cut, how to fit, and when it starts in the film."""
    recorded = {m["id"]: m for m in marks["marks"]}
    out, at = [], 0.0
    for segment in segments:
        mark = recorded.get(segment["id"])
        if mark is None:
            continue
        text = text_for(segment, marks.get("variants"))
        voice_s = voice_seconds.get(segment["id"], estimate_seconds(spoken(text)))
        fitted = fit(mark["t1"] - mark["t0"], voice_s)
        out.append({"id": segment["id"], "part": segment.get("part", ""), "text": text, "file": mark.get("file", ""), "t0": mark["t0"], "t1": mark["t1"],
                    "voice_s": voice_s, "starts_at": round(at, 3), **fitted})
        at += fitted["duration"]
    return out


def _clock(seconds: float) -> str:
    ms = round(seconds * 1000)
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def captions(planned: list[dict]) -> str:
    """SubRip captions, one per segment, shown while the voice speaks."""
    blocks = []
    for number, p in enumerate(planned, start=1):
        start = p["starts_at"] + LEAD_S
        blocks.append(f"{number}\n{_clock(start)} --> {_clock(start + p['voice_s'])}\n{p['text']}\n")
    return "\n".join(blocks)


def chapters(planned: list[dict]) -> list[tuple[float, str]]:
    """Where each part of the film starts."""
    out: list[tuple[float, str]] = []
    for p in planned:
        if not out or out[-1][1] != p["part"]:
            out.append((p["starts_at"], p["part"]))
    return out


# --- the whole session deck as a film: every slide, every feature told, shown and told again ---------------------
SESSION_SLIDES = {
    "title": "This is the whole Penn Medicine session, recorded from the live build. Penn Medicine sent two demonstration scripts: A I Registry and Gateway, and Agent Orchestration. Between them there are four scenarios. They run in our tenant, on synthetic data, and Penn Medicine's own checkpoint list is kept as we go.",
    "agenda": "The session runs for four hours. A short introduction, then the two registry and gateway scenarios, a break, the two orchestration scenarios, the checkpoint list and the shared technical targets, and questions. Inside each scenario every feature runs the same way: we tell you what you are about to see, we show it live, and we tell you what you just saw and why it matters.",
    "asked": "Penn Medicine's ground rules. Our environment, with public synthetic data only. Live, not slides. One live change in each scenario, introduced by Penn Medicine. The raw records afterwards. And no written proposal: the demonstration and the records are the evidence. The four scenarios cover every way work starts: a clinician, an agent on its own authority, a patient, and a schedule.",
    "fabric": "What is running. One registry: agents, tools, models and APIs are published assets in Anypoint Exchange, and access is a contract in API Manager. Work starts with a person, a schedule or another agent. Agent Network brokers orchestrate it. Every call then passes one gateway with two lanes, an A I gateway lane and an API gateway lane, before it reaches a model, a tool, an agent or a system of record.",
    "platform": "Penn Medicine's requirements, and what meets each one. Each line names the Anypoint capability that enforces it and the scenario that shows it.",
    "scenarios": "The four scenarios, each with Penn Medicine's steps, the live change, and how many of its checkpoints have been shown so far in this session.",
    "rg1": "A I Registry and Gateway, scenario one: the A I gateway. A clinician's request moves through models, an A I tool and a second agent. In the session most of this scenario is shown from its own environment, on a second screen. Three of its features run here: P H I routing, routine and complex routing, and the budget that stops an agent.",
    "rg1-check": "Scenario one against Penn Medicine's checkpoint list. These lines are marked by the presenter as Penn Medicine sees each one. The other three scenarios check themselves from the session's run history.",
    "rg2": "A I Registry and Gateway, scenario two: the API gateway. A scheduled agent with no person behind it reaches the system of record's fire API through the gateway, under the same registry and identity controls.",
    "rg2-recap": "Scenario two against Penn Medicine's checkpoint list. Each line is ticked from this session's records, and the evidence is written under it.",
    "or1": "Agent Orchestration, scenario one: the patient front door, in real time. A patient writes in, a triage step classifies urgency, and the workflow books an appointment or hands off to a person.",
    "or1-recap": "The front door scenario against Penn Medicine's checkpoint list, with the evidence for each line from this session's runs.",
    "or2": "Agent Orchestration, scenario two: the nightly batch run. A schedule starts the outreach agent under its own identity. Nobody is behind the run.",
    "or2-recap": "The batch scenario against Penn Medicine's checkpoint list, with the evidence for each line from this session's runs.",
    "checklist": "Penn Medicine's whole checkpoint list, both scripts, as it stands at the end of this recording. A line that is not ticked was not shown in this recording.",
    "targets": "The shared technical targets from both scripts, with what this session measured against each.",
    "records": "The records Penn Medicine takes away: workflow definitions, run history, traces, audit records and the chargeback export. And, stated plainly, what was a stand-in today.",
    "questions": "That is the session. The remaining time is for Penn Medicine's questions, by the topics on the last page of each script.",
}
SESSION_PARTS = {"rg1": "AI Registry and Gateway, Scenario 1", "rg2": "AI Registry and Gateway, Scenario 2", "close": "AI Registry and Gateway, Scenario 2",
                 "or1": "Orchestration, Scenario 1", "or2": "Orchestration, Scenario 2"}
SESSION_SAY = [(r"\bPHI\b", "P H I"), (r"\bA2A\b", "A to A"), (r"\bAPI\b", "A P I"), (r"\bMCP\b", "M C P"), (r"\bBAA\b", "B A A"), (r"\bp50\b", "P fifty"), (r"\bp95\b", "P ninety-five"),
               (r"\bp99\b", "P ninety-nine"), (r"\bCSV\b", "C S V"), (r"\bMRN\b", "M R N"), (r"kill -9", "kill"), (r"\bCC-1001\b", "C C 1001"), (r"\bRF-2001\b", "R F 2001"),
               (r"\bC-0037\b", "C 37"), (r"\bGPT\b", "G P T"), (r"\bms\b", "milliseconds")]


def _watch(items: list[str]) -> str:
    listed = [w[0].lower() + w[1:] for w in items]
    return listed[0] if len(listed) == 1 else "; ".join(listed[:-1]) + "; and " + listed[-1]


def session_narration(features: dict | None = None) -> list[dict]:
    """One line per slide of the session deck, in deck order. Features speak their own tell, watch-for, saw and why."""
    from . import architecture
    from .features import FEATURES

    features = features or FEATURES
    out = [{"id": key, "part": "The session", "text": SESSION_SLIDES[key]} for key in ("title", "agenda", "asked", "fabric", "platform", "scenarios")]
    for scenario in ("rg1", "rg2", "close", "or1", "or2"):
        part = SESSION_PARTS[scenario]
        if scenario in SESSION_SLIDES:
            out.append({"id": scenario, "part": part, "text": SESSION_SLIDES[scenario]})
            out.append({"id": f"{scenario}-arch", "part": part, "text": architecture.narration(scenario)})
        for f in features[scenario]:
            name = f"{scenario}-{f['key']}"
            live = f"Watch for {_watch(f['watch'])}." if f.get("src") else f"In the session this is shown live from the A I gateway scenario's own environment, on the other screen. Watch for {_watch(f['watch'])}."
            out += [{"id": f"{name}-tell", "part": part, "text": f["tell"]}, {"id": f"{name}-show", "part": part, "text": live},
                    {"id": f"{name}-saw", "part": part, "text": f"{f['saw']} {f['why']}"}]
        closing = {"rg1": "rg1-check", "close": "rg2-recap", "or1": "or1-recap", "or2": "or2-recap"}.get(scenario)
        if closing:
            out.append({"id": closing, "part": part, "text": SESSION_SLIDES[closing]})
    return out + [{"id": key, "part": "Checkpoints, targets and records", "text": SESSION_SLIDES[key]} for key in ("checklist", "targets", "records", "questions")]


def session_spoken(text: str) -> str:
    for pattern, said in SESSION_SAY:
        text = re.sub(pattern, said, text)
    return spoken(text)
