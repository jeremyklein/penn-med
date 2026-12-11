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
