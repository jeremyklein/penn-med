"""Record the tell-show-tell deck as a GIF: the demo is driven for real, and every Penn checkpoint gets
one frame unchecked and one frame checked off.

    python manage.py seed_demo && python manage.py load_frontdoor --n 30     # clean start
    python scripts/record_deck.py [output.gif]

Needs the web server on :8000. Uses the installed Google Chrome, headless. The red-flag step goes through
the Anypoint broker when FRONT_DOOR_BROKER_URL is set and reachable; otherwise it uses the local engine.
"""

import io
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
        go("portal", 1500)
        f = live()
        f.locator("#text").fill(COUGH)
        f.locator("input[name=probe_unregistered]").check()
        shot(1500)
        f.get_by_role("button", name="Send").click()
        f.get_by_text("Talk to a representative").wait_for(timeout=60000)
        shot(2500)
        f.locator("button[name=choice]").first.click()
        f.get_by_text("You're booked").wait_for(timeout=60000)
        shot(2500)
        print("after booking:", reveal())

        engine = f.locator("select[name=engine]")
        if engine.locator("option[value=anypoint]:not([disabled])").count():
            engine.select_option("anypoint")      # the live change goes through the Anypoint broker
            time.sleep(2)
        f = live()
        f.locator("#text").fill(RED)
        shot(1500)
        f.get_by_role("button", name="Send").click()
        f.get_by_text("handed off emergency").first.wait_for(timeout=120000)
        shot(3000)
        print("after red flag:", reveal())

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
        f.get_by_role("button", name="Fire the schedule now").click()
        time.sleep(8)
        shot(2000)
        f.get_by_role("button", name="Stop (kill -9)").nth(2).click()
        time.sleep(1.5)
        shot(1800)                       # worker stopped
        time.sleep(6)
        shot(2200)                       # worker restarted
        f.get_by_role("button", name="Revoke grant now").click()
        f.get_by_text("100% of workers stopped").wait_for(timeout=60000)
        time.sleep(4)
        shot(3000)                       # halted, measured times
        print("mid-run:", reveal())
        f.get_by_role("button", name="Restore grant").click()
        f.get_by_text("awaiting review").first.wait_for(timeout=180000)
        time.sleep(1.5)
        shot(2500)                       # resumed and finished
        print("after resume:", reveal())

        f = live()
        f.locator("input[name=budget]").fill("0.0015")
        f.locator("input[name=pace_ms]").fill("250")
        shot(1500)
        f.get_by_role("button", name="Fire the schedule now").click()
        f.get_by_text("budget stopped").first.wait_for(timeout=120000)
        time.sleep(1.5)
        shot(3000)
        print("after budget run:", reveal())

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
