# Demo scripts

**For the whole session, start with `demo-script-full-session.md`** (served at `/session/script/`): one run of show
for both of Penn Medicine's scripts and all four scenarios, with the session deck at `/session/` and the pre-flight page at
`/session/prep/`. The scripts below go deeper on each scenario; their setup sections describe running on a laptop
with a tunnel, which the hosted demo replaces.

Penn Medicine sent two scripts with two scenarios each. Three of the four are built in this repo.

| # | Use case | Penn Medicine's script | Status | Presenter's script | Deck |
|---|---|---|---|---|---|
| 1 | AI gateway: a clinician assistant with a specialist agent | AI Registry and Gateway, Scenario 1 | **Placeholder.** Being built by someone else. | `demo-script-ai-gateway-scenario-1.md` | none yet |
| 2 | Real time: patient front door | Orchestration Platform, Scenario 1 | Built | `demo-script-orchestration.md`, steps 5 to 12 | `/deck/` |
| 3 | Batch: nightly refill and care-gap run | Orchestration Platform, Scenario 2 | Built | `demo-script-orchestration.md`, steps 13 to 20 | `/deck/` |
| 4 | API gateway: a scheduled agent calling system-of-record APIs | AI Registry and Gateway, Scenario 2 | Built | `demo-script-ai-gateway-scenario-2.md` | `/gateway/deck/` |

Use cases 2 and 3 are one session and share a deck and a checkpoint list. Use case 4 is its own session. Use
case 4 has one checkpoint and five cost close-out lines that stay open until use case 1 exists; the placeholder
lists them.

## The narrated walk-through video

One MP4 covering use cases 2, 3 and 4, with a title card where use case 1 will go.

The current cut is `docs/pennmed-demo-walkthrough.mp4` (8.8 minutes, captions in `pennmed-demo-walkthrough.srt`), recorded
11 Dec 2026. It is a condensed walk-through: waits are played faster and some beats of the presenter scripts are left out.
A rebuilt film lands in `exports/`; copy it here to replace this one.

| File | What it is |
|---|---|
| `scripts/video_narration.json` | The voiceover, one segment per beat of the demo. Edit the words here. |
| `scripts/record_video.py` | Drives the live demo in a headless browser and records the screen, one recording per part (`orchestration`, `placeholder`, `gateway`). |
| `scripts/build_video.py` | Fits each recorded segment to its voice line and joins them. |
| `demo/video.py` | The fitting rules, captions and chapters. Covered by `demo/tests/test_video.py`. |
| `exports/video/` | Recordings, `marks.json`, `voice-lines.json`, and `voice/` for the audio. Git-ignored. |

```bash
playwright install chromium-headless-shell ffmpeg                         # once
python manage.py seed_demo && python manage.py load_frontdoor --n 30      # clean start; clears the run history
python scripts/record_video.py                                            # all three parts, about 25 minutes
python scripts/build_video.py --lines                                     # writes exports/video/voice-lines.json
#   one audio file per line goes in exports/video/voice/, named as voice-lines.json says
python scripts/build_video.py                                             # exports/pennmed-demo-walkthrough.mp4 and .srt
```

How the film is put together:

- The demo is driven for real. Where it takes longer than the words (a model answering, the batch run), the
  clip is played faster. Where it takes less, the last frame is held.
- A line with no audio file yet is silent for its estimated length, so the picture can be checked before the
  voice exists. `build_video.py` says how many lines are still silent.
- An audio file is named for its words. Change a line in the narration and only that line needs a new file.
- To record one part again: `python scripts/record_video.py gateway`. The other parts are kept.
- The voice hears `FHIR` as "fire" and `401` as "four oh one" (`SAY` in `demo/video.py`); captions keep the
  written form.

Revocations in the recording:

- **Use case 3** uses the labelled stand-in (the demo identity provider) by default, and the narration says so.
  `RECORD_REVOKE=anypoint python scripts/record_video.py orchestration` revokes the agent's contract in API
  Manager from the page instead; that signs in to Anypoint with the workshop account, and the narration then
  describes the Anypoint revocation.
- **Use case 4** always revokes and restores the contract in API Manager, through
  `python scripts/anypoint_api_gateway.py revoke` and `restore`.

When use case 1 is built: replace the `placeholder` segment in `scripts/video_narration.json` with its segments,
add a part to `scripts/record_video.py`, and record that part.
