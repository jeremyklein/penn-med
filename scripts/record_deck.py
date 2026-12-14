"""Record the tell-show-tell deck as a GIF: the demo is driven for real, and every Penn Medicine checkpoint gets
one frame unchecked and one frame checked off.

    python manage.py seed_demo && python manage.py load_frontdoor --n 30     # clean start
    python scripts/record_deck.py [output.gif]

Needs the web server on :8000, the tools server on :8765 behind its tunnel, and both agent networks deployed.
Uses the installed Google Chrome, headless. Scenario 1 runs through the Anypoint Agent Network broker, and the
"Enforced by Anypoint" slides call the deployed gateway for each policy.
"""

import io
import os
import sys
import time

from PIL import Image
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8000"
OUT = sys.argv[1] if len(sys.argv) > 1 else "exports/pennmed-deck-checkoffs.gif"
COUGH = "I've had a dry cough and a mild fever for three days. Can I see someone this week?"
RED = "I have chest pain spreading to my left arm."
frames: list[tuple[Image.Image, int]] = []


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 810})

        def shot(ms: int = 1800) -> None:
            frames.append((Image.open(io.BytesIO(page.screenshot())).convert("RGB"), ms))

        def go(slide: str, ms: int | None = 1800) -> None:
            page.evaluate(f"showKey('{slide}')")
            time.sleep(1.2)
            if ms:
                shot(ms)

        def live():
            return page.frame_locator(".slide.active iframe")

        def reveal() -> list[str]:
            """Check off every checkpoint that is ready: one frame unchecked, one frame checked."""
            time.sleep(2.6)  # let the deck pick up the newest run history
            done = []
            while True:
                state = page.evaluate("deckAdvance()")
                if not state.startswith("showing"):
                    return done
                time.sleep(0.4)
                shot(1300)
                done.append(page.evaluate("deckAdvance()"))
                time.sleep(1.0)
                shot(2300)

        page.goto(f"{BASE}/deck/?manual=1&fresh=1#1")
        time.sleep(1.5)
        shot(2500)                       # title
        go("how", 2500)
        go("running", 3000)
        go("anypoint", 4500)              # Runtime Manager: both agent networks running
        go("exchange", 4000)              # Exchange: the governed assets
        go("s1-tell", 3000)
        go("acb-front-door", 5000)        # the agent network in Anypoint Code Builder

        # --- Scenario 1: show ---------------------------------------------------
        def probe(name: str, wait_s: int = 120) -> None:
            """Press "Test it now" for one Anypoint policy and wait for the gateway's answer to be shown."""
            f = live()
            f.locator(f"button[data-probe={name}]").click()
            f.locator(f"section:has(button[data-probe={name}]) >> text=/Enforced|Not enforced/").first.wait_for(timeout=wait_s * 1000)
            f.locator(f"button[data-probe={name}]").scroll_into_view_if_needed()
            time.sleep(0.8)
            shot(3000)

        go("portal", 1500)
        f = live()
        f.locator("select[name=engine]").select_option("anypoint")   # the Anypoint Agent Network broker runs the conversation
        time.sleep(2)
        f = live()
        f.locator("#text").fill(COUGH)
        shot(1500)
        f.get_by_role("button", name="Send").click()
        f.locator("button[name=choice][value=representative]").wait_for(timeout=150000)
        shot(2500)
        f.locator("button[name=choice]").first.click()
        f.get_by_text("booked", exact=True).first.wait_for(timeout=150000)
        shot(2500)
        print("after booking:", reveal())
        f = live()
        f.locator("#text").fill(RED)
        shot(1500)
        f.get_by_role("button", name="Send").click()
        f.get_by_text("handed off emergency").first.wait_for(timeout=120000)
        shot(3000)
        print("after red flag:", reveal())

        go("s1-anypoint", 2500)                   # the gateway policies, tested live
        probe("person_carried")
        probe("unregistered_caller")
        print("anypoint, scenario 1:", reveal())

        go("registry", 2000)                      # endpoints are configuration
        f = live()
        form = f.locator("form[action$='/registry/override']").first
        form.locator("select[name=model]").select_option("azure-gpt-5-mini")
        shot(1500)
        form.get_by_role("button", name="Apply").click()
        f.get_by_text("live override").wait_for(timeout=30000)
        shot(2000)
        print("after endpoint switch:", reveal())

        go("handoff", 2500)                      # the hand-off in Teams
        go("latency", 2500)                      # latency
        print("latency:", reveal())
        go("s1-recap", 3500)                      # Scenario 1 recap

        # --- Scenario 2 ---------------------------------------------------------
        go("s2-tell", 3000)
        go("acb-outreach", 5000)          # the agent network in Anypoint Code Builder
        go("batch", 1500)
        f = live()
        f.locator("input[name=pace_ms]").fill("0")       # each record is a real call to the Anypoint outreach broker
        shot(1500)
        f.get_by_role("button", name="Fire the schedule now").click()
        f.locator("span", has_text="Anypoint Agent Network").first.wait_for(timeout=30000)
        time.sleep(30)
        shot(2500)
        f.get_by_role("button", name="Stop (kill -9)").nth(2).click()
        time.sleep(1.5)
        shot(1800)                       # worker stopped
        time.sleep(8)
        shot(2200)                       # worker restarted
        # RECORD_REVOKE=anypoint revokes the agent's contract in API Manager (signs in to Anypoint with env.txt);
        # the default uses the labelled stand-in so a recording never changes the Anypoint org by surprise.
        where = "anypoint" if os.environ.get("RECORD_REVOKE") == "anypoint" else "local"
        f.locator(f"[data-revoke={where}]").click()
        f.get_by_text("100% of workers stopped").wait_for(timeout=120000)
        f.get_by_text("halted").first.wait_for(timeout=180000)
        time.sleep(4)
        shot(3000)                       # halted, measured times
        print("mid-run:", reveal())
        f.locator(f"[data-restore={where}]").click()
        f.get_by_text("awaiting review").first.wait_for(timeout=600000)
        time.sleep(1.5)
        shot(2500)                       # resumed and finished
        print("after resume:", reveal())

        go("s2-anypoint", 2500)                  # the gateway policies, tested live
        probe("prompt_guard")
        probe("tool_outside_grant")
        probe("token_budget", 240)
        print("anypoint, scenario 2:", reveal())

        go("review", 2000)                     # two-person review
        f = live()
        f.get_by_role("button", name="Approve").first.click()
        f.get_by_text("awaiting confirmation").first.wait_for(timeout=30000)
        shot(2200)                       # first approval; needs a second person
        f.get_by_role("button", name="Confirm").first.click()
        f.get_by_text("different person").wait_for(timeout=30000)
        shot(2500)                       # same person refused
        f.locator("select[name=staff]").select_option(index=1)
        time.sleep(1.5)
        f = live()
        f.get_by_role("button", name="Confirm").first.click()
        time.sleep(2.5)
        shot(2500)                       # confirmed by a second reviewer
        print("after review:", reveal())

        go("s2-recap", 4000)                     # Scenario 2 recap
        go("targets", 4500)                     # technical targets
        go("after", 3500)                     # after the session
        print("checked:", page.evaluate("checked.size"), "of 16")
        browser.close()

    images = [im.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for im, _ in frames]
    images[0].save(OUT, save_all=True, append_images=images[1:], duration=[ms for _, ms in frames], loop=0, optimize=True)
    print(f"{len(frames)} frames, {sum(ms for _, ms in frames) / 1000:.0f} s -> {OUT}")


if __name__ == "__main__":
    main()
