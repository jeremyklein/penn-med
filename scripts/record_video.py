"""Record the three built scenarios for the narrated walk-through video. The demo is driven for real.

    python manage.py seed_demo && python manage.py load_frontdoor --n 30     # clean start
    python scripts/record_video.py [orchestration] [placeholder] [gateway]   # no argument: all three parts

Each part is one screen recording in exports/video/ (raw-<part>.webm). exports/video/marks.json holds where each
narration segment (scripts/video_narration.json) starts and ends in it. Recording a part again replaces only
that part. Then: python scripts/build_video.py

Needs the web server on :8000, the tools server on :8765 behind its tunnel, both agent networks deployed and the
FHIR API instance set up (python scripts/anypoint_api_gateway.py setup). Uses Playwright's headless browser:
`playwright install chromium-headless-shell ffmpeg` once.

Revocations. Orchestration Scenario 2 uses the labelled stand-in unless RECORD_REVOKE=anypoint is set, which
revokes the agent's contract in API Manager from the page (signs in to Anypoint with env.txt); the narration says
which one was used. The API gateway scenario always revokes in API Manager, by running
`python scripts/anypoint_api_gateway.py revoke` and `restore`.
"""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from demo import video  # noqa: E402

BASE = "http://127.0.0.1:8000"
OUT = ROOT / "exports" / "video"
SIZE = {"width": 1440, "height": 810}
PARTS = ("orchestration", "placeholder", "gateway")
COUGH = "I've had a dry cough and a mild fever for three days. Can I see someone this week?"
RED = "I have chest pain spreading to my left arm."
HOLD_S = 2.0  # a slide that does not move is held on its last frame for the rest of its narration

PLACEHOLDER = """<html><body style="margin:0;background:#020617;color:#f8fafc;font-family:Inter,system-ui,sans-serif">
<div style="height:100vh;display:flex;flex-direction:column;justify-content:center;padding:0 96px">
<p style="letter-spacing:.25em;font-size:14px;font-weight:600;color:#5eead4">PENN MEDICINE · AI REGISTRY AND GATEWAY DEMONSTRATION</p>
<p style="font-size:22px;color:#94a3b8;margin:28px 0 0">SCENARIO 1</p>
<h1 style="font-size:56px;line-height:1.1;margin:8px 0 0;font-weight:600">AI gateway: a clinician assistant<br>with a specialist agent</h1>
<p style="font-size:26px;color:#fcd34d;margin:40px 0 0">Being built separately. This section will be added here.</p>
<p style="font-size:19px;color:#94a3b8;margin:18px 0 0;max-width:980px">Penn Medicine's steps 6 to 13: registry records and Agent Cards, a clinician's question,
a PHI-flagged model call, an agent-to-agent hop, model routing, a proposed write held for approval, a second clinician refused,
and an unregistered agent refused.</p></div></body></html>"""


class Recorder:
    """One part of the film: a browser page being recorded, and the time each narration segment took."""

    def __init__(self, playwright, part: str, known: set[str]) -> None:
        self.part, self.known, self.marks = part, known, []
        self.browser = playwright.chromium.launch(headless=True)  # Playwright's own headless browser: installed Chrome leaves a grey band in recordings
        self.context = self.browser.new_context(viewport=SIZE, record_video_dir=str(OUT / "tmp"), record_video_size=SIZE)
        self.page = self.context.new_page()
        self.started = time.monotonic()

    @contextmanager
    def segment(self, name: str):
        if name not in self.known:
            raise SystemExit(f"no narration for segment {name!r} in {video.NARRATION_FILE.name}")
        time.sleep(0.4)  # let the last frame of the previous segment reach the recording
        t0 = time.monotonic() - self.started
        yield
        self.marks.append({"id": name, "file": f"raw-{self.part}.webm", "t0": round(t0, 2), "t1": round(time.monotonic() - self.started, 2)})
        print(f"  {name}: {self.marks[-1]['t1'] - t0:.1f} s", flush=True)

    def go(self, slide: str, hold: float = HOLD_S) -> None:
        self.page.evaluate(f"showKey('{slide}')")
        time.sleep(1.2 + hold)

    def live(self):
        return self.page.frame_locator(".slide.active iframe")

    def scroll(self, by: int) -> None:
        self.page.mouse.move(540, 460)
        self.page.mouse.wheel(0, by)
        time.sleep(1.2)

    def reveal(self) -> list[str]:
        """Check off every checkpoint that is ready: shown unchecked, then checked."""
        time.sleep(2.6)  # let the deck pick up the newest records
        done = []
        while True:
            state = self.page.evaluate("deckAdvance()")
            if not state.startswith("showing"):
                return done
            time.sleep(1.3)
            done.append(self.page.evaluate("deckAdvance()"))
            time.sleep(1.8)

    def probe(self, name: str, wait_s: int = 120) -> None:
        """Press "Test it now" for one Anypoint policy and wait for the gateway's answer to be shown."""
        f = self.live()
        f.locator(f"button[data-probe={name}]").scroll_into_view_if_needed()
        f.locator(f"button[data-probe={name}]").click()
        f.locator(f"section:has(button[data-probe={name}]) >> text=/Enforced|Not enforced/").first.wait_for(timeout=wait_s * 1000)
        f.locator(f"button[data-probe={name}]").scroll_into_view_if_needed()
        time.sleep(1.5)

    def close(self) -> dict:
        time.sleep(0.6)
        recording = self.page.video.path()
        self.context.close()
        self.browser.close()
        shutil.move(recording, OUT / f"raw-{self.part}.webm")
        return {"file": f"raw-{self.part}.webm", "marks": self.marks}


def orchestration(r: Recorder) -> list[str]:
    where = "anypoint" if os.environ.get("RECORD_REVOKE") == "anypoint" else "local"
    page, seg = r.page, r.segment
    page.goto(f"{BASE}/deck/?manual=1&fresh=1#1")
    time.sleep(1.5)
    with seg("o-title"):
        time.sleep(HOLD_S)
    for name, slide in (("o-running", "running"), ("o-anypoint", "anypoint"), ("o-exchange", "exchange"),
                        ("s1-tell", "s1-tell"), ("s1-canvas", "acb-front-door")):
        with seg(name):
            r.go(slide)

    # --- Scenario 1 ---------------------------------------------------------------
    with seg("s1-cough"):
        r.go("portal", 0.5)
        r.live().locator("select[name=engine]").select_option("anypoint")   # the Anypoint Agent Network broker runs it
        time.sleep(2)
        f = r.live()
        f.locator("#text").fill(COUGH)
        time.sleep(1.5)
        f.get_by_role("button", name="Send").click()
        f.locator("button[name=choice][value=representative]").wait_for(timeout=150000)
        time.sleep(2)
    with seg("s1-book"):
        f = r.live()
        f.locator("button[name=choice]").first.click()
        f.get_by_text("booked", exact=True).first.wait_for(timeout=150000)
        time.sleep(1.5)
        print("after booking:", r.reveal())
    with seg("s1-redflag"):
        f = r.live()
        f.locator("#text").fill(RED)
        time.sleep(1.5)
        f.get_by_role("button", name="Send").click()
        f.get_by_text("handed off emergency").first.wait_for(timeout=120000)
        time.sleep(2)
        print("after red flag:", r.reveal())
    with seg("s1-anypoint"):
        r.go("s1-anypoint", 1.0)
        r.probe("person_carried")
        r.probe("unregistered_caller")
        print("anypoint, scenario 1:", r.reveal())
    with seg("s1-registry"):
        r.go("registry", 1.0)
        form = r.live().locator("form[action$='/registry/override']").first
        form.locator("select[name=model]").select_option("azure-gpt-5-mini")
        time.sleep(1.5)
        form.get_by_role("button", name="Apply").click()
        r.live().get_by_text("live override").wait_for(timeout=30000)
        time.sleep(1.5)
        print("after endpoint switch:", r.reveal())
    with seg("s1-handoff"):
        r.go("handoff")
    with seg("s1-latency"):
        r.go("latency")
        print("latency:", r.reveal())
    with seg("s1-recap"):
        r.go("s1-recap")

    # --- Scenario 2 ---------------------------------------------------------------
    with seg("s2-tell"):
        r.go("s2-tell")
    with seg("s2-canvas"):
        r.go("acb-outreach")
    with seg("s2-fire"):
        r.go("batch", 0.5)
        f = r.live()
        f.locator("input[name=pace_ms]").fill("0")       # each record is a real call to the Anypoint outreach broker
        time.sleep(1.2)
        f.get_by_role("button", name="Fire the schedule now").click()
        f.locator("span", has_text="Anypoint Agent Network").first.wait_for(timeout=30000)
        time.sleep(30)
    with seg("s2-kill"):
        r.live().get_by_role("button", name="Stop (kill -9)").nth(2).click()
        time.sleep(10)                                    # stopped, then restarted by the supervisor
    with seg("s2-revoke"):
        f = r.live()
        f.locator(f"[data-revoke={where}]").click()
        f.get_by_text("100% of workers stopped").wait_for(timeout=120000)
        f.get_by_text("halted").first.wait_for(timeout=180000)
        time.sleep(4)
        print("mid-run:", r.reveal())
    with seg("s2-restore"):
        f = r.live()
        f.locator(f"[data-restore={where}]").click()
        f.get_by_text("awaiting review").first.wait_for(timeout=900000)
        time.sleep(1.5)
        print("after resume:", r.reveal())
    with seg("s2-anypoint"):
        r.go("s2-anypoint", 1.0)
        r.probe("prompt_guard")
        r.probe("tool_outside_grant")
        r.probe("token_budget", 240)
        print("anypoint, scenario 2:", r.reveal())
    with seg("s2-review"):
        r.go("review", 1.0)
        f = r.live()
        f.get_by_role("button", name="Approve").first.click()
        f.get_by_text("awaiting confirmation").first.wait_for(timeout=30000)
        time.sleep(2)                                     # first approval; needs a second person
        f.get_by_role("button", name="Confirm").first.click()
        f.get_by_text("different person").wait_for(timeout=30000)
        time.sleep(2.5)                                   # same person refused
        f.locator("select[name=staff]").select_option(index=1)
        time.sleep(1.5)
        r.live().get_by_role("button", name="Confirm").first.click()
        time.sleep(2.5)                                   # confirmed by a second reviewer
        print("after review:", r.reveal())
    with seg("s2-recap"):
        r.go("s2-recap")
    with seg("o-targets"):
        r.go("targets")
    with seg("o-after"):
        r.go("after")
    print("checked:", page.evaluate("checked.size"), "of", page.evaluate("flat().length"))

    r.go("registry", 0)                                   # leave no endpoint override behind
    reset = r.live().locator("form[action$='/registry/reset'] button")
    if reset.count():
        reset.first.click()
        time.sleep(1)
    return [] if where == "anypoint" else ["local-revoke"]


def placeholder(r: Recorder) -> list[str]:
    r.page.set_content(PLACEHOLDER)
    time.sleep(1)
    with r.segment("placeholder"):
        time.sleep(HOLD_S)
    return []


def contract(action: str) -> None:
    """Penn Medicine's live change, made in Anypoint API Manager by the script that owns it."""
    done = subprocess.run([sys.executable, "scripts/anypoint_api_gateway.py", action], cwd=ROOT, capture_output=True, text=True)
    print(f"  {action}:", (done.stdout or done.stderr).strip().splitlines()[-1] if (done.stdout or done.stderr).strip() else done.returncode, flush=True)
    if done.returncode:
        raise SystemExit(f"could not {action} the contract in Anypoint: {done.stderr.strip()[-300:]}")


def gateway(r: Recorder) -> list[str]:
    page, seg = r.page, r.segment
    page.goto(f"{BASE}/gateway/deck/?manual=1&fresh=1#1")
    time.sleep(1.5)
    with seg("g-title"):
        time.sleep(HOLD_S)
    for name, slide in (("g-lanes", "lanes"), ("g-policy", "policy")):
        with seg(name):
            r.go(slide)
    with seg("g-registry"):
        r.go("registry", 3.0)
        r.scroll(420)
        time.sleep(2.5)
        r.scroll(420)
        time.sleep(2.5)

    def wait(ready, limit_s: float, what: str) -> None:
        until = time.monotonic() + limit_s
        while time.monotonic() < until:
            try:
                if ready():
                    return
            except Exception:  # noqa: BLE001  the page is swapped every second; a locator can miss one swap
                pass
            time.sleep(0.5)
        raise SystemExit(f"timed out waiting for {what}")

    def act(button: str, shows: str) -> None:
        """Press one console button and wait for a new answer in its card (an earlier answer may already be there)."""
        def card() -> str:
            return r.live().locator("section", has=r.live().get_by_role("button", name=button)).first.inner_text()

        before = card()
        r.live().get_by_role("button", name=button).click()
        wait(lambda: shows in card() and card() != before, 120, f"the answer to {button!r}")
        time.sleep(2)

    with seg("g-15"):
        r.go("console", 1.0)
        act("Run the unregistered copy", "Tokens issued:")
        print("step 15:", r.reveal())
    with seg("g-16"):
        act("GET /Appointment", "Around the gateway")
        print("step 16:", r.reveal())
    with seg("g-18"):
        act("POST /Appointment", "appointments written")
        print("step 18:", r.reveal())

    def fire():
        button = r.live().get_by_role("button", name="Fire the schedule now")
        button.click()
        return wait(lambda: r.live().get_by_role("button", name="Fire the schedule now").is_disabled(), 30, "the cohort run to start")

    with seg("g-run"):
        r.go("run", 1.0)
        fire()
        wait(lambda: not r.live().get_by_role("button", name="Fire the schedule now").is_disabled(), 900, "the cohort run to finish")
        time.sleep(2)
        print("step 17:", r.reveal())
    with seg("g-revoke"):
        fire()
        time.sleep(12)                                    # let the agent get partway through the cohort
        contract("revoke")
        r.live().get_by_text("Next call refused after").first.wait_for(timeout=180000)
        time.sleep(3)
        print("live change:", r.reveal())
    with seg("g-restore"):
        contract("restore")                               # returns once the gateway accepts the agent again
        r.live().get_by_text("the gateway accepted the agent again").first.wait_for(timeout=60000)
        time.sleep(2)
    with seg("g-audit"):
        r.go("audit", 2.0)
        for link in ("Throttled", "Refused", "Arrived behind the gateway"):
            r.live().get_by_role("link", name=link).click()
            time.sleep(3)
        print("audit:", r.reveal())
    with seg("g-fleet"):
        r.go("fleet", 3.0)
        print("fleet:", r.reveal())
    with seg("g-cost"):
        r.go("cost", 3.0)
        r.scroll(380)
        time.sleep(2)
        print("cost:", r.reveal())
    with seg("g-recap"):
        r.go("s2-recap")
    with seg("g-after"):
        r.go("after")
    print("checked:", page.evaluate("checked.size"), "of", page.evaluate("flat().length"))
    return []


def main() -> None:
    wanted = [a for a in sys.argv[1:] if a in PARTS] or list(PARTS)
    if unknown := [a for a in sys.argv[1:] if a not in PARTS]:
        sys.exit(f"unknown part {unknown}; choose from {', '.join(PARTS)}")
    OUT.mkdir(parents=True, exist_ok=True)
    marks_file = OUT / "marks.json"
    saved = json.loads(marks_file.read_text()) if marks_file.exists() else {"parts": {}}
    known = {s["id"] for s in video.load_narration()}
    with sync_playwright() as p:
        for part in wanted:
            print(f"recording {part}", flush=True)
            recorder = Recorder(p, part, known)
            try:
                variants = {"orchestration": orchestration, "placeholder": placeholder, "gateway": gateway}[part](recorder)
            finally:
                result = recorder.close()
            saved["parts"][part] = {**result, "variants": variants, "recorded_at": time.strftime("%Y-%m-%d %H:%M:%S")}
            marks_file.write_text(json.dumps(saved, indent=1))   # a part that finished is kept if a later one fails
    shutil.rmtree(OUT / "tmp", ignore_errors=True)
    print(f"recorded {', '.join(wanted)} -> {marks_file}")


if __name__ == "__main__":
    main()
