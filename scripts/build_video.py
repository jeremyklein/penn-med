"""Join the screen recordings and the voiceover into the narrated walk-through MP4.

    python scripts/record_video.py                 # exports/video/raw-*.webm and marks.json
    python scripts/build_video.py --lines          # the lines to voice: exports/video/voice-lines.json
    (put one audio file per line in exports/video/voice/, named as voice-lines.json says)
    python scripts/build_video.py [output.mp4]     # default exports/pennmed-demo-walkthrough.mp4
    python scripts/build_video.py --session ...    # the same for the whole-session film (scripts/record_session.py, exports/video-session/)

Each narration segment's clip is fitted to its voice: played faster if the demo took longer than the words,
held on its last frame if it took less. A segment with no audio file yet gets silence of the estimated
length, so the film can be checked before the voice exists; the script says how many are still silent.
Writes captions beside the film (.srt) and as a subtitle track, with a chapter per scenario. Needs ffmpeg.
"""

import json
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from demo import video  # noqa: E402

SESSION = "--session" in sys.argv   # the whole session deck (scripts/record_session.py) instead of the condensed cut
WORK = ROOT / "exports" / ("video-session" if SESSION else "video")
VOICE = WORK / "voice"
TITLE = "Penn Medicine session: every feature told, shown and told again" if SESSION else "Penn Medicine agent demonstrations: walk-through"
FRAME = "1920:1080"


def run(*args: str) -> str:
    done = subprocess.run(args, capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"FAILED: {' '.join(args[:6])} ...\n{done.stderr[-1500:]}")
    return done.stdout


def seconds(path: pathlib.Path) -> float:
    return float(run("ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)).strip())


def recorded() -> dict:
    marks_file = WORK / "marks.json"
    if not marks_file.exists():
        sys.exit(f"Nothing recorded yet. Run: python scripts/{'record_session' if SESSION else 'record_video'}.py")
    parts = json.loads(marks_file.read_text())["parts"].values()
    return {"marks": [m for part in parts for m in part["marks"]], "variants": sorted({v for part in parts for v in part["variants"]})}


def lines(segments: list[dict], marks: dict) -> list[dict]:
    """What the voice has to say for this recording, and the file each line is expected in."""
    done = {m["id"] for m in marks["marks"]}
    out = []
    for segment in segments:
        if segment["id"] in done:
            text = video.text_for(segment, marks["variants"])
            say = video.session_spoken(text) if SESSION else video.spoken(text)
            out.append({"id": segment["id"], "file": video.audio_name(segment["id"], say), "say": say, "caption": text})
    return out


def cut(p: dict, voice: pathlib.Path | None, out: pathlib.Path) -> None:
    """One segment: its clip at the fitted speed, held if short, with its voice after a short lead."""
    picture = f"[0:v]setpts=(PTS-STARTPTS)/{p['speed']},fps=30,scale={FRAME}:flags=lanczos,tpad=stop_mode=clone:stop_duration={p['hold_s'] + 1}[v]"
    if voice:
        sound_in = ["-i", str(voice)]
        sound = f"[1:a]aresample=48000,adelay={round(video.LEAD_S * 1000)}:all=1,apad[a]"
    else:
        sound_in = ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
        sound = "[1:a]anull[a]"
    run("ffmpeg", "-y", "-v", "error", "-ss", str(p["t0"]), "-t", str(round(p["t1"] - p["t0"], 3)), "-i", str(WORK / p["file"]), *sound_in,
        "-filter_complex", f"{picture};{sound}", "-map", "[v]", "-map", "[a]", "-t", str(p["duration"]),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", "30",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", str(out))


def main() -> None:
    segments, marks = (video.session_narration() if SESSION else video.load_narration()), recorded()
    wanted = lines(segments, marks)
    if "--lines" in sys.argv:
        (WORK / "voice-lines.json").write_text(json.dumps(wanted, indent=1))
        missing = [line["id"] for line in wanted if not (VOICE / line["file"]).exists()]
        print(f"{len(wanted)} lines, {sum(len(line['say']) for line in wanted)} characters -> {WORK / 'voice-lines.json'}; {len(missing)} not voiced yet")
        return
    out = pathlib.Path(next((a for a in sys.argv[1:] if not a.startswith("--")), ROOT / "exports" / ("pennmed-session-walkthrough.mp4" if SESSION else "pennmed-demo-walkthrough.mp4")))
    voices = {line["id"]: VOICE / line["file"] for line in wanted if (VOICE / line["file"]).exists()}
    planned = video.plan(segments, marks, {name: seconds(path) for name, path in voices.items()})

    pieces = WORK / "pieces"
    pieces.mkdir(parents=True, exist_ok=True)
    for p in planned:
        cut(p, voices.get(p["id"]), pieces / f"{p['id']}.mp4")
        print(f"  {p['id']}: {p['duration']:.1f} s" + (f", played {p['speed']:.1f}x" if p["speed"] > 1 else "") + ("" if p["id"] in voices else "  (no voice yet)"), flush=True)
    (WORK / "pieces.txt").write_text("".join(f"file 'pieces/{p['id']}.mp4'\n" for p in planned))
    out.with_suffix(".srt").write_text(video.captions(planned))
    total = planned[-1]["starts_at"] + planned[-1]["duration"]
    starts = video.chapters(planned)
    meta = f";FFMETADATA1\ntitle={TITLE}\n"
    for (start, title), end in zip(starts, [s for s, _ in starts[1:]] + [total], strict=True):
        meta += f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(start * 1000)}\nEND={round(end * 1000)}\ntitle={title}\n"
    (WORK / "chapters.txt").write_text(meta)
    run("ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(WORK / "pieces.txt"), "-i", str(out.with_suffix(".srt")),
        "-i", str(WORK / "chapters.txt"), "-map", "0:v", "-map", "0:a", "-map", "1:0", "-map_metadata", "2", "-map_chapters", "2",
        "-c:v", "copy", "-c:a", "copy", "-c:s", "mov_text", "-metadata:s:s:0", "language=eng", "-movflags", "+faststart", str(out))
    silent = len(planned) - len(voices)
    print(f"{len(planned)} segments, {seconds(out) / 60:.1f} min -> {out}" + (f"\n{silent} segments have no voice yet (silent, estimated length)." if silent else ""))


if __name__ == "__main__":
    main()
