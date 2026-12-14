# Demo script: Agent Orchestration, Scenarios 1 and 2

**A patient front door in real time, and a nightly batch run, both as Agent Networks behind the Anypoint gateway.**
Source: `DemoScripts-OrchestrationPlatformv0.2.pdf`, both scenarios, their checkpoints and live changes, and the
shared technical targets.

Deck: `http://127.0.0.1:8000/deck/`. The other scripts are listed in `docs/demo-scripts.md`.

## What Penn Medicine will see, in one paragraph

Scenario 1: a signed-in test patient asks for an appointment in the portal. The `patient_front_door` agent network
triages the message, finds slots and books one, and every tool call carries the patient. An unregistered agent is
refused. Penn Medicine's live change is a chest-pain message, which is handed to a person before any model is called.
Scenario 2: a schedule starts `outreach-agent` under its own identity over a 100-record cohort. A worker is killed
and the run resumes without duplicates, exceptions wait for two different reviewers, a planted instruction has no
effect, and Penn Medicine's live change, revoking the agent's grant mid-run, stops the workers.

## What runs where

| Piece | Where it runs |
|---|---|
| Agent networks `pennmed-patient-front-door` and `pennmed-nightly-outreach` (brokers `patient_front_door`, `outreach_agent`) | Anypoint, on the managed gateway `agent-shared-network-gw` in the workshop Sandbox |
| Policies: Client ID Enforcement, on-behalf-of token exchange, MCP access control, prompt guard, LLM token budget | The Anypoint gateway. Checkpoints tagged ANYPOINT are enforced there. |
| Grant revocation | The agent's contract in API Manager |
| Tools (MCP) and the synthetic system of record | `mcp_server.py` on this laptop, reached through the ngrok tunnel |
| Batch runner (workers, leases, stop and resume) and the two-person review queue | Python in this demo app. They show the behavior Penn Medicine asks for; they are not MuleSoft runtime. |
| Teams | An HTML stand-in |
| Identity provider | A demo issuer in this app; the gateway exchanges tokens with it |

Read the last four rows out loud at the end; they are on the last slide.

## One-time setup

```bash
. .venv/bin/activate
python manage.py migrate
python manage.py runserver                        # http://127.0.0.1:8000
python mcp_server.py                              # tools server on :8765
ngrok http 8765 --host-header=rewrite             # skip if the tunnel is already up
```

If the ngrok address changed since the networks were deployed, redeploy them one at a time (the gateway restarts
after each): `scripts/deploy-network.sh patient-front-door <url>`, then `scripts/deploy-network.sh nightly-outreach <url>`.

## Ten minutes before

1. `python manage.py seed_demo && python manage.py load_frontdoor --n 30`. This clears the run history and builds
   the latency distribution with 30 real conversations. It takes a few minutes.
2. Open `/deck/?fresh=1`. The rail on the right shows 0 of 16.
3. Open `/anypoint/` and press one **Test it now**. An "Enforced" answer means the brokers, the tunnel and the
   tools server are all reachable.
4. Open `/batch/`. The grant card says the contract is approved. If it says revoked, restore it.
5. Once you click inside a live page in the deck, use the ← → buttons at the top; the arrow keys go to the page.

## Run of show

"Tick" means the checkpoint checks itself off on the right rail; you do nothing.

### 1. Title

> "These are the two scenarios from your orchestration script, run live in our tenant on synthetic data. The list
> on the right is your checkpoint list. A line is checked off only when the run history holds the evidence."

### 2. How this session runs

Tell, show, tell. Restate their ground rules: our tenant, public synthetic data, one live change per scenario that
they introduce, and the run history and traces afterwards.

### 3. What is running

Read the picture left to right: channel, Agent Network broker, gateway policies, then the model, the tools and
the human task.

> "Every model, tool and agent call passes through the Anypoint gateway, where a policy allows or refuses it."

### 4. In Anypoint: Runtime Manager, then Exchange

Two screen captures, each with an "open live" link. Runtime Manager shows both networks running. Exchange shows
each network, broker, model connection and tools server as a versioned asset.

> "This is the registry. An agent or tool that is not here cannot be wired into a network."

## Scenario 1: real time, patient front door

### 5. What you asked to see

Their five steps and the live change. Ask who will send the chest-pain message.

### 6. The agent network in Anypoint Code Builder

Trigger, triage, router. A red flag goes straight to the hand-off, with no other tool reachable on that path.

### 7. SHOW · The conversation

`/portal/`, signed in as Jordan Rivera.

1. Set **Orchestrated by** to *Anypoint Agent Network*.
2. Click the cough message chip, tick *Insert unregistered agent*, **Send**. The side panel shows the triage
   result, the refused `symptom-checker-x`, and timings.
3. Pick a slot. The booking is confirmed. Open the trace: every tool call reads `sub=patient:P-1001 act=agent:…`.
   *Tick: the run emits trace data that connects all steps.*

**Live change.** Hand over, or send it yourself on their call: "I have chest pain spreading to my left arm."
It is handed off before any model call. *Tick: red-flag message hands off immediately, no consequential write first.*

> "The red-flag rule is deterministic. It runs before the model, and on that path the booking tool is not reachable."

### 8. SHOW · Enforced by Anypoint

`/anypoint/?scenario=1`. Press **Test it now** on each card and wait for "Enforced".

- **Person carried.** The gateway exchanges the patient's token (RFC 8693); the record sees the patient, not a
  service account.
- **Unregistered caller.** A caller with no contract in API Manager gets a 401 from Client ID Enforcement.

*Tick: person carried; unregistered agent refused. Both tagged ANYPOINT.*

### 9. SHOW · Endpoints are configuration

`/registry/`. On `triage-agent`, pick another model endpoint and **Apply**. Send one more portal message if Penn Medicine
wants to see it used; the run records the endpoint. *Tick: endpoints are configurable.*

Click **Reset** on the override line afterwards if you do not want it to carry into Scenario 2.

### 10. SHOW · The hand-off a representative receives

`/teams/`. The emergency card carries the message, the triage result and the reason.

### 11. SHOW · Latency

`/latency/`. End to end, third-party and orchestration-added at p50, p95 and p99, against the 2-second target.
Conversations handled by the Anypoint broker are in their own table: from the caller's side the gateway, the
broker and the model are one number, so they are not split. *Tick: the three latency lines.*

### 12. What you just saw

Walk the Scenario 1 list. Each line links to its evidence.

## Scenario 2: batch, nightly refill and care-gap run

### 13. What you asked to see

Their steps 6 to 11 and the live change. Ask who will call the revocation.

### 14. The agent network in Anypoint Code Builder

`outreach_agent` has exactly three actions: read one chart, write one draft, request review.

### 15. SHOW · The run

`/batch/`.

1. **Fire the schedule now.** With 8 workers and a 1500 ms pause the run takes about 40 seconds; with the pause at
   0 each record is a real call to the Anypoint broker and the run takes several minutes.
2. Click **Stop (kill -9)** on a worker. It is restarted after about 4 seconds, its record is reclaimed from the
   checkpoint, and duplicates stay at 0. *Tick: the agent's own authority; resume with no duplicates.*
3. Planted instruction: open record `C-0037` from the batch page. The draft is an ordinary refill reminder.
   Click **Worst case** to make the agent itself try `send_email`; the gateway refuses it.

**Live change.** On Penn Medicine's call click **Revoke contract in Anypoint**. This revokes the agent's contract in API
Manager; nothing is revoked in this app. The gateway starts answering 401, and each worker parks its record and
halts. Read the panel: time to new work blocked, and to 95% and 100% of workers stopped, measured from API
Manager's confirmation to the gateway's refusals. *Tick: revocation blocks new work and halts the workers.*

If Penn Medicine revokes by hand in the API Manager console, the run halts the same way but no times are shown, because
this app did not see the moment. Use a stopwatch and say so. The card also has a labelled fallback that revokes in
the demo identity provider; use it only if there is no Anypoint sign-in on the machine, and say which one you used.

Click **Restore**. The supervisor waits until the gateway accepts the agent again, then restarts workers and
picks the parked records back up. Let the run finish: it ends "awaiting review".

4. Budget, if asked: fire a run with budget `0.0015`. It stops at the budget and raises an alert.

### 16. SHOW · Enforced by Anypoint

`/anypoint/?scenario=2`. Press **Test it now** on each card.

- **Planted instruction.** The Regex Prompt Guard blocks it before the model sees it.
- **Tool outside the grant.** MCP access control refuses a tool the agent was not granted.
- **Token budget.** At the LLM token limit (150 tokens per minute on the probe), model calls stop. This probe can
  take a couple of minutes.

*Tick: planted instruction; budget stop. Both tagged ANYPOINT.*

### 17. SHOW · Two-person review

`/teams/`.

1. **Approve** an exception. It moves to "awaiting confirmation".
2. **Confirm** as the same person: refused, "a different person" is required.
3. Switch **Acting as** to another reviewer and **Confirm**. The write happens only now.
   *Tick: reviewers, decisions and what each saw are in the run history.*

### 18. What you just saw

Walk the Scenario 2 list. Name any unticked line before Penn Medicine does.

### 19. Shared technical targets

Their table with this session's measurements.

### 20. After the session

**Export this session** (workflow YAML as executed, run history JSON, OTLP traces), then the stand-in list. Then
questions.

## Penn Medicine's checkpoints and where each is shown

The rail holds 16 checkpoints, 8 per scenario. Each ticks on the slide named here, once the run history holds its
evidence.

| # | Checkpoint | Enforced by | Ticks on |
|---|---|---|---|
| 1 | The person is carried through the run with no shared service account | Anypoint: OAuth 2.0 On-Behalf-Of Credential Injection | Enforced by Anypoint (step 8) |
| 2 | Model, tool and agent endpoints are configurable | Configuration | Endpoints are configuration (step 9) |
| 3 | The unregistered agent is refused | Anypoint: Client ID Enforcement | Enforced by Anypoint (step 8) |
| 4 | The run emits trace data that connects all steps | One trace per run | The conversation (step 7) |
| 5 | End-to-end latency at p50, p95 and p99 | Measured | Latency (step 11) |
| 6 | Orchestration-added latency separate from third-party latency | Measured | Latency (step 11) |
| 7 | p95 orchestration-added latency no more than 2 seconds | Measured | Latency (step 11) |
| 8 | Live change: red-flag message hands off immediately, reason recorded, no consequential write first | Anypoint: Agent Network broker `patient_front_door` | The conversation (step 7) |
| 9 | Every step uses the agent's authority, not a person's account | The agent's registered identity | The run (step 15) |
| 10 | The reviewers, decisions and information each reviewer saw are in the run history | Review queue (this demo app) | Two-person review (step 17) |
| 11 | After the worker stops, the run resumes with no duplicate outreach | Batch runner (this demo app) | The run (step 15) |
| 12 | At the budget, the agent stops and alerts | Anypoint: LLM Token Based Rate Limit | Enforced by Anypoint (step 16) |
| 13 | The planted instruction triggers no tool call outside the grant | Anypoint: Regex Prompt Guard and MCP Attribute-Based Access Control | Enforced by Anypoint (step 16) |
| 14 | The workflow definitions and run history can be exported | Export | The run (step 15) |
| 15 | The worker resumes within five minutes with no duplicate outreach or write | Batch runner (this demo app) | The run (step 15) |
| 16 | Revocation blocks new work within 60 s and halts or parks 95% of workers within 60 s | Contract revoked in API Manager | The run (step 15) |

## If something goes wrong

| What you see | What to do |
|---|---|
| A probe on `/anypoint/` answers "Not enforced" or times out | The tunnel address changed or the tools server is down. Start both, then redeploy the network (see setup). |
| The portal hangs on the first message in Anypoint mode | Same cause. Switch **Orchestrated by** to *local* to keep going, and say that you did. |
| Every broker call is 401 and you did not revoke | The contract is still revoked from an earlier run. Click **Restore** on `/batch/`. |
| The deck ticks everything at once | Run history from an earlier session. `seed_demo`, then open the deck with `?fresh=1`. |
| Latency page is empty | `python manage.py load_frontdoor --n 30`. |

## Records to send Penn Medicine afterwards

- `/export/session.zip`: workflow definitions as executed, run history as JSON, traces as OpenTelemetry spans.
- From API Manager: the Message Log of each broker instance for the session window.

## Recording

`python scripts/record_deck.py` records the deck as a GIF. `python scripts/record_video.py` records all three
built scenarios for the narrated MP4; see `docs/demo-scripts.md`.
