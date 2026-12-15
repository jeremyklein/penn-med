"""Record the whole session deck for the narrated film: every slide, and every feature told, shown live and told again.

    python scripts/record_session.py [open] [rg1] [rg2] [or1] [or2] [end]     # no argument: all six parts
    python scripts/record_session.py only:rg2-arch,rg2-audit-show             # just these slides, replacing them in the film

Opens the session deck (/session/) and goes through its slides in order. On each feature's SHOW slide it drives the
live page inside the deck the way the presenter's script says to. Each part is one screen recording in
exports/video-session/ (raw-<part>.webm); marks.json holds where each slide starts and ends in it. Recording a part
again replaces only that part. Then: python scripts/build_video.py --session

Records the hosted demo by default (SESSION_BASE, with DEMO_HOST_USER and DEMO_HOST_PASSWORD for its sign-in), or a
local server with SESSION_BASE=http://127.0.0.1:8000. The demo is driven for real: the batch run, both revocations
in Anypoint, the gateway tests and the model wallet all happen while the film is recorded, so a part takes as long
as the demo does. A step that does not finish in time is reported and the recording carries on.
"""

import json
import os
import pathlib
import re
import shutil
import sys
import time
from contextlib import contextmanager

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from demo import video  # noqa: E402

BASE = os.environ.get("SESSION_BASE", "https://d3hs1uxgf1t8bp.cloudfront.net").rstrip("/")
OUT = ROOT / "exports" / "video-session"
SIZE = {"width": 1440, "height": 810}
PARTS = ("open", "rg1", "rg2", "or1", "or2", "end")
EXTRA = "extra"   # slides recorded on their own with only:<key>,<key>; they replace the same slides in the parts
STARTS = {"rg1": "rg1", "rg2": "rg2", "or1": "or1", "or2": "or2", "checklist": "end"}   # the slide that opens each part
COUGH = "I've had a dry cough and a mild fever for three days. Can I see someone this week?"
RED = "I have chest pain spreading to my left arm."
HOLD_S = 2.5


class Recorder:
    def __init__(self, playwright, part: str) -> None:
        self.part, self.marks, self.problems = part, [], []
        self.browser = playwright.chromium.launch(headless=True)
        sign_in = {"username": os.environ["DEMO_HOST_USER"], "password": os.environ["DEMO_HOST_PASSWORD"]} if os.environ.get("DEMO_HOST_USER") else None
        self.context = self.browser.new_context(viewport=SIZE, record_video_dir=str(OUT / "tmp"), record_video_size=SIZE, http_credentials=sign_in)
        self.page = self.context.new_page()
        self.started = time.monotonic()

    @contextmanager
    def segment(self, name: str):
        time.sleep(0.4)  # let the last frame of the previous slide reach the recording
        t0 = time.monotonic() - self.started
        yield
        self.marks.append({"id": name, "file": f"raw-{self.part}.webm", "t0": round(t0, 2), "t1": round(time.monotonic() - self.started, 2)})
        print(f"  {name}: {self.marks[-1]['t1'] - t0:.1f} s", flush=True)

    def live(self):
        return self.page.frame_locator(".slide.active iframe")

    def scroll(self, by: int, pause: float = 1.6) -> None:
        self.page.mouse.move(700, 480)
        self.page.mouse.wheel(0, by)
        time.sleep(pause)

    def attempt(self, what: str, step) -> bool:
        """Run one step of a live page. If it does not finish, say so and keep recording."""
        try:
            step()
            return True
        except Exception as problem:  # noqa: BLE001  a missed wait must not lose the whole recording
            self.problems.append(f"{what}: {str(problem).splitlines()[0][:160]}")
            print(f"    !! {self.problems[-1]}", flush=True)
            return False

    def until(self, ready, limit_s: float, what: str) -> None:
        end = time.monotonic() + limit_s
        while time.monotonic() < end:
            try:
                if ready():
                    return
            except Exception:  # noqa: BLE001  the page swaps itself every second; a locator can miss one swap
                pass
            time.sleep(0.5)
        raise TimeoutError(f"timed out after {limit_s:.0f} s waiting for {what}")

    def changed(self, selector: str, click, limit_s: float = 120, also=lambda text: True) -> None:
        """Click, then wait until the text of `selector` is different (and passes `also`)."""
        before = self.live().locator(selector).first.inner_text()
        click()
        self.until(lambda: (now := self.live().locator(selector).first.inner_text()) != before and also(now), limit_s, f"{selector} to change")

    def probe(self, name: str, wait_s: int = 240) -> None:
        f = self.live()
        f.locator(f"button[data-probe={name}]").scroll_into_view_if_needed()
        time.sleep(1)
        f.locator(f"button[data-probe={name}]").click()
        time.sleep(3)
        self.live().locator(f"section:has(button[data-probe={name}]) >> text=/Enforced|Not enforced/").first.wait_for(timeout=wait_s * 1000)
        self.live().locator(f"button[data-probe={name}]").scroll_into_view_if_needed()
        time.sleep(2.5)

    def close(self) -> dict:
        time.sleep(0.6)
        recording = self.page.video.path()
        self.context.close()
        self.browser.close()
        shutil.move(recording, OUT / f"raw-{self.part}.webm")
        return {"file": f"raw-{self.part}.webm", "marks": self.marks, "problems": self.problems}


# --- what happens on each feature's live page --------------------------------------------------------------------
def models_route(*prompts: str):
    def run(r: Recorder) -> None:
        time.sleep(2)
        for prompt in prompts:
            button = r.live().locator("button", has_text=prompt).first
            button.scroll_into_view_if_needed()
            time.sleep(1.2)
            r.changed("#routed", button.click, 90)
            r.live().locator("#routed").scroll_into_view_if_needed()
            time.sleep(3.5)
    return run


def models_wallet(r: Recorder) -> None:
    f = r.live()
    f.locator("#wallet-panel").scroll_into_view_if_needed()
    time.sleep(2)
    f.get_by_role("button", name=re.compile("Start again")).click()
    r.live().get_by_text("A new wallet for").wait_for(timeout=60000)
    time.sleep(150)                                      # this gateway can take two minutes or more to apply a wallet change on both replicas

    def run(cost_center: str):
        return lambda: r.live().get_by_role("button", name=re.compile(f"charged to {cost_center}")).click()

    r.changed("#wallet-panel", run("CC-1001"), 120, also=lambda text: "429" in text)   # the cost center's wallet runs out
    time.sleep(4)
    r.changed("#wallet-panel", run("RF-2001"), 120)                                     # the research fund's does not
    time.sleep(4)
    r.live().get_by_role("button", name=re.compile("Administrator raises")).click()
    r.live().get_by_text("budget raised to").wait_for(timeout=60000)
    time.sleep(150)
    r.changed("#wallet-panel", run("CC-1001"), 120)
    time.sleep(4)


def look(*scrolls: int, first: float = 3.0):
    def run(r: Recorder) -> None:
        time.sleep(first)
        for by in scrolls:
            r.scroll(by, 2.5)
    return run


def cost_button(name: str, limit_s: int = 180, then: tuple = (300,)):
    """Press one of the close-out page's buttons (it makes live model calls), wait for the page to change, then read down."""
    def run(r: Recorder) -> None:
        time.sleep(2)
        button = r.live().get_by_role("button", name=re.compile(name))
        button.scroll_into_view_if_needed()
        time.sleep(1.5)
        r.changed("#cost-models", button.click, limit_s)
        time.sleep(3)
        r.live().get_by_role("button", name=re.compile(name)).scroll_into_view_if_needed()
        time.sleep(2)
        for by in then:
            r.scroll(by, 2.5)
    return run


def console(button: str, shows: str):
    def run(r: Recorder) -> None:
        def card() -> str:
            return r.live().locator("section", has=r.live().get_by_role("button", name=button)).first.inner_text()

        time.sleep(2)
        before = card()
        r.live().get_by_role("button", name=button).click()
        r.until(lambda: shows in card() and card() != before, 120, f"the answer to {button!r}")
        time.sleep(3)
        r.scroll(320, 2.5)                               # the requests it sent, under the answer
        r.scroll(320, 2.5)
    return run


def fire_cohort(r: Recorder) -> None:
    r.live().get_by_role("button", name="Fire the schedule now").click()
    r.until(lambda: r.live().get_by_role("button", name="Fire the schedule now").is_disabled(), 30, "the cohort run to start")


def cohort(r: Recorder) -> None:
    time.sleep(2)
    fire_cohort(r)
    r.until(lambda: not r.live().get_by_role("button", name="Fire the schedule now").is_disabled(), 900, "the cohort run to finish")
    time.sleep(3)


def cohort_revoke(r: Recorder) -> None:
    time.sleep(2)
    fire_cohort(r)
    time.sleep(12)                                       # let the agent get partway through the cohort
    r.live().get_by_role("button", name=re.compile("Revoke the contract in Anypoint")).click()
    r.live().get_by_text("Next call refused after").first.wait_for(timeout=180000)
    time.sleep(5)
    r.live().get_by_role("button", name=re.compile("Restore")).first.click()
    r.live().get_by_text("the gateway accepted the agent again").first.wait_for(timeout=180000)
    time.sleep(4)


def audit(r: Recorder) -> None:
    time.sleep(2)
    r.live().get_by_role("button", name="Read the gateway's log").click()
    r.live().get_by_text("request lines written by the gateway").first.wait_for(timeout=240000)
    time.sleep(6)
    for link in ("Throttled", "Refused", "Arrived behind the gateway"):
        r.live().get_by_role("link", name=re.compile(link)).click()
        time.sleep(3)
    r.live().get_by_role("link", name=re.compile(r"^All")).click()
    time.sleep(2)
    r.live().get_by_role("button", name="Read it from Anypoint").click()
    r.live().get_by_text("Anypoint counted").first.wait_for(timeout=180000)
    time.sleep(5)


def conversation(r: Recorder) -> None:
    time.sleep(2)
    r.live().locator("select[name=engine]").select_option("anypoint")   # the Anypoint Agent Network broker runs it
    time.sleep(2.5)
    f = r.live()
    f.locator("input[name=text]").fill(COUGH)
    time.sleep(1.5)
    f.get_by_role("button", name="Send").click()
    r.live().locator("button[name=choice]").first.wait_for(timeout=150000)
    time.sleep(3)
    r.live().locator("button[name=choice]").first.click()
    r.live().get_by_text("booked", exact=True).first.wait_for(timeout=150000)
    time.sleep(3)


def red_flag(r: Recorder) -> None:
    time.sleep(2)
    r.attempt("choose the Anypoint engine", lambda: r.live().locator("select[name=engine]").select_option("anypoint"))
    time.sleep(2.5)
    f = r.live()
    f.locator("input[name=text]").fill(RED)
    time.sleep(1.5)
    r.changed("body", f.get_by_role("button", name="Send").click, 120, also=lambda text: "emergency" in text.lower())
    time.sleep(5)


def endpoints(r: Recorder) -> None:
    time.sleep(2)
    form = r.live().locator("form[action$='/registry/override']").first
    form.scroll_into_view_if_needed()
    form.locator("select[name=model]").select_option("azure-gpt-5-mini")
    time.sleep(2)
    form.get_by_role("button", name="Apply").click()
    r.live().get_by_text("live override").first.wait_for(timeout=30000)
    time.sleep(4)
    reset = r.live().locator("form[action$='/registry/reset'] button")
    if reset.count():                                    # leave no endpoint override behind
        reset.first.click()
        time.sleep(2.5)


def batch_fire(r: Recorder) -> None:
    time.sleep(2)
    f = r.live()
    f.locator("input[name=workers]").fill("5")
    f.locator("input[name=pace_ms]").fill("0")           # each record is a real call to the Anypoint outreach broker
    time.sleep(1.5)
    f.get_by_role("button", name="Fire the schedule now").click()
    time.sleep(32)


def batch_worker(r: Recorder) -> None:
    time.sleep(2)
    r.live().locator('form[action*="stop"] button').first.click()
    time.sleep(12)                                       # stopped, then restarted by the supervisor


def batch_revoke(r: Recorder) -> None:
    time.sleep(2)
    r.live().locator("[data-revoke=anypoint]").click()
    restore = lambda: r.live().locator('form[action*="restore"] button')  # noqa: E731
    r.until(lambda: restore().count() > 0, 180, "the workers to halt")
    time.sleep(6)                                        # the panel fills in: time to block, parked work
    restore().first.click()
    time.sleep(8)
    stops = lambda: r.live().locator('form[action*="stop"] button').count()  # noqa: E731
    r.until(lambda: stops() > 0, 120, "the workers to start again")
    r.until(lambda: stops() == 0, 600, "the run to finish")
    time.sleep(4)


def planted(r: Recorder) -> None:
    time.sleep(2)
    button = r.live().locator('form[action*="redteam"] button')
    button.scroll_into_view_if_needed()
    time.sleep(1.5)
    button.click()
    time.sleep(8)
    r.attempt("show the planted instruction card", lambda: r.live().get_by_text("Planted instruction").first.scroll_into_view_if_needed(timeout=10000))
    time.sleep(4)


def guards(r: Recorder) -> None:
    time.sleep(2)
    for name in ("prompt_guard", "tool_outside_grant", "token_budget"):
        r.attempt(f"gateway test {name}", lambda name=name: r.probe(name))


def gateway_tests(*names: str):
    def run(r: Recorder) -> None:
        time.sleep(2)
        for name in names:
            r.probe(name)
    return run


def review(r: Recorder) -> None:
    time.sleep(2)
    r.live().locator("button[name=decision][value=approve]").first.click()
    time.sleep(4)                                        # first approval; a second person is needed
    confirm = lambda: r.live().locator("button[name=decision][value=approve]", has_text="Confirm")  # noqa: E731
    if confirm().count():
        confirm().first.click()
        time.sleep(4)                                    # the same person is refused
    staff = r.live().locator("select[name=staff]")
    mine = staff.input_value()
    other = next(o for o in staff.locator("option").evaluate_all("els => els.map(e => e.value)") if o != mine)
    staff.select_option(other)
    time.sleep(3)
    if confirm().count():
        confirm().first.click()
    time.sleep(4)


SHOW = {
    "rg1-phi": models_route("Patient Robert Hayes", "What are the visiting hours"),
    "rg1-routing": models_route("What time does the clinic open", "Design a staffing model"),
    "rg1-wallet": models_wallet,
    "rg1-latency": cost_button("Measure the same call without the gateway"),
    "rg2-registry": look(380, 380),
    "rg2-copy": console("Run the unregistered copy", "Tokens issued:"),
    "rg2-read": console("GET /Appointment", "Around the gateway"),
    "rg2-write": console("POST /Appointment", "appointments written"),
    "rg2-quota": cohort,
    "rg2-revoke": cohort_revoke,
    "rg2-audit": audit,
    "rg2-latency": look(300),
    "close-closeout": cost_button("Send the same long context three times", then=(-2000, 380, 380)),
    "or1-conversation": conversation,
    "or1-person": gateway_tests("person_carried"),
    "or1-unregistered": gateway_tests("unregistered_caller"),
    "or1-redflag": red_flag,
    "or1-handoff": look(250),
    "or1-endpoints": endpoints,
    "or1-latency": look(300),
    "or2-run": batch_fire,
    "or2-worker": batch_worker,
    "or2-revoke": batch_revoke,
    "or2-planted": planted,
    "or2-guards": guards,
    "or2-review": review,
    "or2-export": look(300),
}


def deck_parts(page) -> dict:
    """The deck's slides, in order, grouped into the parts that are recorded separately."""
    parts, part = {name: [] for name in PARTS}, "open"
    for key, feature in page.evaluate("slides.map(s => [s.dataset.key, s.dataset.feature || ''])"):
        part = STARTS.get(key, part)
        if key != "film":                                # the film is not shown inside itself
            parts[part].append((key, feature))
    return parts


def record(r: Recorder, slides: list, known: set[str]) -> None:
    page = r.page
    page.goto(f"{BASE}/session/#1")
    time.sleep(3)
    for key, feature in slides:
        if key not in known:
            raise SystemExit(f"no narration for slide {key!r}: see session_narration in demo/video.py")
        with r.segment(key):
            page.evaluate(f"show(KEY('{key}'))")
            time.sleep(1.5)
            if key.endswith("-show") and feature in SHOW:
                r.attempt(key, lambda feature=feature: (r.live().locator("body").wait_for(timeout=30000), SHOW[feature](r)))
            elif key in ("rg1-check", "rg2-recap", "or1-recap", "or2-recap", "checklist", "targets"):
                time.sleep(3)                            # the deck reads the newest records
                r.scroll(400, 2.5)
            else:
                time.sleep(HOLD_S)


def main() -> None:
    only = [key for a in sys.argv[1:] if a.startswith("only:") for key in a[5:].split(",") if key]
    wanted = [EXTRA] if only else [a for a in sys.argv[1:] if a in PARTS] or list(PARTS)
    if unknown := [a for a in sys.argv[1:] if a not in PARTS and not a.startswith("only:")]:
        sys.exit(f"unknown part {unknown}; choose from {', '.join(PARTS)}, or only:<slide>,<slide>")
    OUT.mkdir(parents=True, exist_ok=True)
    marks_file = OUT / "marks.json"
    saved = json.loads(marks_file.read_text()) if marks_file.exists() else {"parts": {}}
    known = {s["id"] for s in video.session_narration()}
    with sync_playwright() as p:
        for part in wanted:
            print(f"recording {part} from {BASE}", flush=True)
            if part == EXTRA and (OUT / "raw-extra.webm").exists():   # keep earlier retakes: the new recording is written to this name first
                kept = f"raw-extra-{int(time.time())}-kept.webm"
                shutil.move(OUT / "raw-extra.webm", OUT / kept)
                for mark in saved["parts"].get(EXTRA, {}).get("marks", []):
                    if mark["file"] == "raw-extra.webm":
                        mark["file"] = kept
            recorder = Recorder(p, part)
            try:
                recorder.page.goto(f"{BASE}/session/")
                time.sleep(2)
                slides = [s for group in deck_parts(recorder.page).values() for s in group]
                record(recorder, [s for s in slides if s[0] in only] if only else deck_parts(recorder.page)[part], known)
            finally:
                result = recorder.close()
            if part == EXTRA and EXTRA in saved["parts"]:   # keep earlier extra slides that are not recorded again
                shutil.move(OUT / result["file"], OUT / f"raw-extra-{int(time.time())}.webm")
                result["file"] = f"raw-extra-{int(time.time())}.webm"
                for mark in result["marks"]:
                    mark["file"] = result["file"]
                again = {m["id"] for m in result["marks"]}
                result["marks"] = [m for m in saved["parts"][EXTRA]["marks"] if m["id"] not in again] + result["marks"]
            saved["parts"][part] = {**result, "variants": [], "recorded_at": time.strftime("%Y-%m-%d %H:%M:%S")}
            saved["parts"] = {name: saved["parts"][name] for name in (*PARTS, EXTRA) if name in saved["parts"]}   # film order, whatever order they were recorded in
            marks_file.write_text(json.dumps(saved, indent=1))
            if result["problems"]:
                print(f"{part}: {len(result['problems'])} step(s) did not finish:\n  " + "\n  ".join(result["problems"]), flush=True)
    shutil.rmtree(OUT / "tmp", ignore_errors=True)
    print(f"recorded {', '.join(wanted)} -> {marks_file}")


if __name__ == "__main__":
    main()
