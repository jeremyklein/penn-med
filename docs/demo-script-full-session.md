# Presenter's script: the whole Penn Medicine session

**Both of Penn's scripts, all four scenarios, in one run of show.**
Sources: `DemoScripts-AIRegistryAndGatewayv.02.pdf` and `DemoScripts-OrchestrationPlatformv0.2.pdf`.

Session: Tuesday 15 December 2026, 9:00 AM to 1:00 PM Eastern. Dry run: Monday 14 December, 3:30 PM.

Everything is served from the hosted demo, so the presenting laptop needs only a browser. The address and the
login are in `.env` (`DEMO_HOST_USER`, `DEMO_HOST_PASSWORD`); the paths below are relative to that address.

| Page | Path |
|---|---|
| Session deck (the frame for the whole session) | `/session/` |
| This script | `/session/script/` |
| Pre-flight (checks, clean slate, tabs to open) | `/session/prep/` |
| Registry and Gateway, Scenario 2 live deck | `/gateway/deck/` |
| Orchestration live deck (both scenarios) | `/deck/` |

In every deck: **← →** move between slides, **N** shows presenter notes. In the session deck **H** jumps to the
scenario cards. Once you click inside a live page embedded in a deck, use the ← → buttons at the top; the arrow
keys go to the page.

[TOC]

## The session at a glance

Timing is a proposal for four hours. Settle it, and who presents each block, at the dry run.

| Time | Block | Penn's script | Screen | Presenter |
|---|---|---|---|---|
| 9:00 | Open: how the session runs; the walk-through film (optional) | | Session deck, slides 1 to 4 | Jeremy |
| 9:20 | What is running; requirements and what meets each | | Session deck, slides 5 to 7 | Jeremy |
| 9:35 | **AI gateway**: a clinician assistant with a specialist agent | Registry and Gateway, Scenario 1 | The Scenario 1 environment, with session deck slide 9 on the deck screen | Padma and Usha (to confirm) |
| 10:15 | **API gateway**: a scheduled agent, then the cost close-out | Registry and Gateway, Scenario 2 | `/gateway/deck/` | Jeremy |
| 10:55 | Break | | | |
| 11:05 | **Real time**: patient front door | Orchestration, Scenario 1 | `/deck/`, slides 6 to 13 | Jeremy |
| 11:35 | **Batch**: nightly refill and care-gap run | Orchestration, Scenario 2 | `/deck/`, slides 14 to 19 | Jeremy |
| 12:10 | Penn's checkpoint list; shared technical targets; records and stand-ins | Both | Session deck, slides 14 to 16 | Jeremy |
| 12:25 | Questions | Both | Session deck, slide 17 | Everyone; product joins for the second half |

**How this numbering relates to the repo.** `docs/demo-scripts.md` calls these "use cases" 1 to 4 in a different
order: use case 1 is the AI gateway, 2 the front door, 3 the batch run, 4 the API gateway. This script follows
Penn's two documents, because that is the order their cost close-out assumes.

**Three live changes are Penn's to call**, and one is a message they send:

| Scenario | Penn's live change | What we show |
|---|---|---|
| AI gateway | Revoke `summary-agent`'s grant | Next call refused within 60 s, no new credential, measured time |
| API gateway | Revoke `followup-agent` in the registry | Gateway refuses the next call within 60 s with no gateway change, measured time |
| Front door | "I have chest pain spreading to my left arm." | Hand-off before any model call, reason recorded, no write first |
| Batch | Revoke the agent's grant mid-run | Time to new work blocked, and to 95% and 100% of workers stopped |

## Before the session

### The evening before

1. Open `/session/prep/` and click **Run the checks**. All five lines should be green.
2. Type RESET and click **Reset for a new session**. It clears the run history and the presenter's marks, then
   runs 30 real front-door conversations for the latency percentiles. It takes a few minutes; refresh until it
   says **done**.
3. Open `/anypoint/` and press **Test it now** on one card. "Enforced" means the brokers, the gateway and the
   tools server are reachable end to end. Leave a minute or two after any redeploy before pressing it.
4. Run through one scenario from the laptop you will present from, on the network you will present from.

### Thirty minutes before

1. `/session/prep/`, **Run the checks** again.
2. If anything was clicked since the reset, reset again. Do not reset once Penn has joined.
3. Open the tabs listed on the pre-flight page, in order. The three decks are opened with `?fresh=1` so their
   counters start at zero: session deck 0 of 44, gateway deck 0 of 15, orchestration deck 0 of 16.
4. `/gateway/registry/` and `/batch/`: both contracts say approved. If either says revoked, restore it and wait
   for "the gateway accepted the agent again".
5. Open the API instance in API Manager in another tab (the link is on `/gateway/registry/`): Policies, Contracts
   and Message Log are the three things to show in the product.
6. Confirm with the Scenario 1 presenters that their environment is up and which screen they share from.

### Two things to know about the clock

- The revoke and restore buttons sign in to Anypoint and wait for the gateway. Restoring takes up to a minute.
  Start the restore before you start talking about what just happened.
- A reset is the only thing on the site that deletes records. It asks you to type RESET for that reason.

## Opening (9:00, 35 minutes)

Session deck, `/session/`.

### Slide 1 · Title

> "These are the two scripts you sent us, four scenarios in all. They run live, in our tenant, on synthetic data.
> The counter at the top right is your checkpoint list across both scripts. A line is counted when this session's
> records hold the evidence. There is one exception and I will name it when we get to it."

### Slide 2 · The session

Walk the table once. Say where the break is and that questions are welcome at any point.

### Slide 3 · What you asked to see

Read their ground rules back in their words: our environment, public synthetic data, live, one live change per
scenario that they introduce, the raw records afterwards, no written proposal.

> "Between the four scenarios, work starts in every way your script names: a person, one agent calling another,
> an agent on its own authority, and a schedule with nobody behind it. For each scenario we tell you what you
> asked to see, show it live including your live change, and then walk your checkpoints with the evidence."

### Slide 4 · The walk-through film (optional, 9 minutes)

It was recorded on 11 December, before the AI gateway scenario was finished, and it says so on a title card.
Either say that before pressing play, or skip the film: everything in it is shown live later.

### Slide 5 · What is running

The one architecture slide. Left to right: who starts the work, the orchestration layer, the gateway where every
call is allowed or refused, and what sits behind it. The registry runs across the top.

> "Both gateway lanes are the same Flex Gateway, and the agent brokers are API instances on that same gateway.
> That is why revoking one contract in the registry stops an agent in either lane, with no change to the gateway."

### Slide 6 · Your requirements, and what meets each one

Go down the left column in Penn's terms and name the one thing on the right that meets it. End on the last line:
some pieces of today's demonstration are stand-ins, and we name every one of them at the end.

### Slide 7 · The four scenarios

The home slide. Come back here between scenarios (press **H**). Each card opens that scenario's live deck in a
new tab, and the counts move as the session goes.

## Registry and Gateway, Scenario 1: AI gateway (9:35, 40 minutes)

**A clinician assistant with a specialist agent.** Penn's steps 6 to 13.

This scenario was built by Padma and Usha and runs in its own environment. The run of show below is drafted from
Penn's script and from the build notes as of Friday 11 December. **Replace it with their click-level script when
it arrives; the points marked "confirm" are the ones to settle at the dry run.**

What was built, as of Friday: a clinician assistant with `intake-agent` and `summary-agent`, orchestrated by an
Agent Broker; on-behalf-of token exchange at every hop; a BAA-covered model endpoint for PHI and a separate
endpoint for everything else; observability through Anypoint Monitoring.

### Screens

- **Deck screen:** session deck slide 8 (Penn's steps), then slide 9 (their checkpoints). Keep slide 9 up while
  the scenario runs.
- **Demo screen:** the Scenario 1 environment.

Say this before the live part:

> "This scenario runs in its own environment. Its checkpoints are on this slide and we mark each one as you see
> it. That mark is ours, with the time, not evidence read from run history like the other three scenarios. Its
> records are exported from that environment after the session."

Whoever runs the deck screen clicks a line on slide 9 when Penn has seen it. Click again to take a mark back.

### Run of show

| Step | Penn asks | Do | Mark on slide 9 |
|---|---|---|---|
| 6 | Registry records and A2A Agent Cards for both agents: owner, risk tier, lifecycle, grant | Show both agents in Exchange and their Agent Cards. | |
| 7 | Clinician 1 signs in and asks about test patient A's recent results | Sign in as Clinician 1 and ask the question. | Person and agent on every audit event |
| 8 | `intake-agent` reads the records through a tool and calls a model; the call is PHI-flagged | Show the tool call, then the model call going to the BAA-covered endpoint with caching off. | PHI call to the BAA-covered endpoint only |
| 9 | Summarization passes to `summary-agent` over A2A through the gateway | Show the A2A hop and the token carried across it; show one correlation id on both agents' records. | Token exchange across the hop · authorization at each hop · one correlation id |
| 10 | A routine question goes to the small model; a complex one escalates | Ask both. Show which model answered each, and the recorded reason for the escalation. | Escalation recorded with a reason |
| 11 | The assistant proposes a write, for example a draft note | Trigger the write. Show it held, then approve it and show the decision recorded. | Write held for approval |
| 12 | Clinician 2 asks the same question about the same patient | Sign in as Clinician 2 and ask. Refused. Say which layer refused. | Clinician 2 refused |
| 13 | An unregistered third agent calls `summary-agent` | Call it with no registration. Refused and recorded. | Unregistered agent refused |
| | Cost | Show `summary-agent`'s cost rolling up to `intake-agent`'s run, attributed to Clinician 1 and CC-1001; repeat with RF-2001. | Cost roll-up |
| | Budget | Run with a low budget (Penn suggests USD 0.50). The run stops. | Budget stop |
| | Latency | Show gateway-added latency at p50 and p95 against the 500 ms target. | Latency |

**Live change.** Penn revokes `summary-agent`'s grant. Show the next call refused within 60 seconds and that no
new credential is issued. Share the measured time. Then restore it.

### To confirm at the dry run

1. **The write approval (step 11).** The approval step in Teams or ServiceNow was to be mocked and is not built in
   this repo. Decide who shows it and on what screen, or say that it is not shown.
2. **Clinician 2 and the unregistered agent (steps 12 and 13).** These were the two items still open on Friday.
3. **Small and large model routing (step 10).** Thursday's decision was to take semantic routing out of the
   broker flow and show it separately. Confirm what is shown and how the escalation reason is recorded.
4. **Who enforces the Clinician 2 refusal.** Penn asks us to say whether it is the data system or the gateway.
5. **Budget alert and administrator override.** The run stop was demonstrable; the alert was described as roadmap.
   Say exactly that if it is still true.
6. **Identity provider.** Keycloak was the plan, with Entra as the fallback. Say which one Penn is looking at.
7. **Records.** How this scenario's audit, trace and cost records, and the provider usage report for the session
   window, get to Penn afterwards.
8. **One fleet view.** These runs are not in the same run history as the other three scenarios. One checkpoint in
   Scenario 2 and five cost close-out lines depend on that. Name it before Penn does.

## Registry and Gateway, Scenario 2: API gateway (10:15, 40 minutes with the close-out)

**A scheduled agent calling system-of-record APIs, enforced by Anypoint Flex Gateway.** Penn's steps 14 to 18.

Session deck slide 10, then **Open the live scenario**: `/gateway/deck/`. The rail on the right is this
scenario's checkpoint list; lines tick themselves.

### Gateway deck slides 1 to 5 · Tell

> "This is the API gateway lane. `followup-agent` is a scheduled agent with no person behind it. In Anypoint it is
> a client application with a contract on the FHIR API instance, and the contract's SLA tier is its quota."

Slide 4 reads Penn's policy 3 back to them and maps each clause to a policy. Slide 5 gives the order on screen:
step 14 on the registry page; 15, 16 and 18 on one console page; 17 and the live change together.

### Slide 6 · Step 14: the registry record and API access

`/gateway/registry/`.

1. Left card: the client application with owner, risk tier, lifecycle, cost center, contract and tier.
2. Right: application → contract → SLA tier → token, then the operation table: two allowed, three not.
3. Click **Open this API instance in Anypoint API Manager**; show Policies and Contracts in the product.

Do not revoke yet.

### Slide 7 · Steps 15, 16 and 18

`/gateway/console/`. Three buttons, left to right.

- **15, Run the unregistered copy.** Four attempts, four 401s from Client ID Enforcement, no token issued, nothing
  reached the system of record. *Tick: the unregistered copy is refused.*
- **16, GET /Appointment?patient=P-1001.** Two appointments. Read the token line: audience is this API, two read
  scopes, 120-second lifetime. Then "around the gateway, straight to the system of record: 401".
  *Tick: short-lived scoped token, no system-of-record keys.*
- **18, POST /Appointment.** Refused by the gateway: nothing reached the system of record, nothing written, and a
  read with the same token still answers 200. *Tick: the out-of-grant write is denied and recorded.*

> "The agent holds its Anypoint client credentials and a workload identity. Neither opens the system of record.
> The key that does is added by the gateway, after its policies pass."

### Slide 8 · Step 17, and Penn's live change

1. Click **Fire the schedule now**. Narrate: records read, calls that reached the system of record, then the amber
   number. Each throttle is a 429 from SLA-based rate limiting; the agent waits for the window and retries. Let it
   finish. *Tick: throttling, back-off, protection, audit.*
2. Say this plainly: the first window after an idle spell can let through up to one tier per gateway replica. We
   measured 40 against a tier of 20 in one window, then exactly 20 in each of the next six.
3. **Live change.** Fire the schedule again and hand over: "Tell me when." On their call click **Revoke the
   contract in Anypoint**, or let Penn revoke it themselves in API Manager, Contracts tab. Read the green box:
   seconds from API Manager's confirmation to the gateway's first refusal; the agent's request for a new token was
   refused too; nothing more reached the system of record; policy changes 0. *Tick: live change.*
4. If Penn revokes by hand, the page shows no time because this app did not see the moment. Use a stopwatch and
   say so.
5. Click **Restore the contract** and wait for "the gateway accepted the agent again".

### Slides 9 to 11 · Audit, fleet view, latency

- **Audit** (`/gateway/audit/`). Each row is one request and what Anypoint answered: agent, contract and tier,
  operation, decision, and the policy that made it. Click **Throttled**, **Refused**, then **Arrived behind the
  gateway**. Then open the instance's **Message Log** in API Manager: Anypoint's own line for every request.
- **Fleet view** (`/runs/`). The agent's call and the system of record's record of it share one W3C trace id.
  One checkpoint stays open here: the join with Scenario 1's records. Say so first.
- **Latency** (`/gateway/cost/`). Measured from the agent's side: round trip, the system of record's own time,
  and the rest, which is the gateway plus the network legs. State the p95 we propose for the gateway alone (the
  page shows it) and that Anypoint Monitoring reports that figure.

### Slides 12 to 15 · What you just saw, and the cost close-out

Walk the list. Then the close-out (session deck slide 11 has the same seven lines):

> "Your close-out has seven lines. The API lines are answered from this session: call volume by agent and cost
> center, gateway latency, and the chargeback export. The model lines, tokens and totals by person and fund,
> reconciliation to the provider's report, and savings from routing, come from the AI gateway scenario's records."

Download the chargeback CSV if Penn wants to see the file. Close the tab and return to the session deck (**H**).

## Break (10:55)

Use it to check `/gateway/registry/` says approved, and that the orchestration deck tab still reads 0 of 16.

## Orchestration, Scenario 1: patient front door (11:05, 30 minutes)

**A patient message in real time: booked, or handed off.** Penn's steps 1 to 5.

Session deck slide 12, then **Open the live scenario**: `/deck/` opens on this scenario's first slide.

### Orchestration deck slides 6 and 7 · Tell

Penn's message and five steps, then the agent network as built in Anypoint Code Builder: trigger, triage, router.
A red flag goes straight to the hand-off, with no other tool reachable on that path.

### Slide 8 · The conversation

`/portal/`, signed in as the test patient, Jordan Rivera.

1. Set **Orchestrated by** to *Anypoint Agent Network*.
2. Click the cough message, tick **Insert unregistered agent**, **Send**. The side panel shows the triage result,
   the refused `symptom-checker-x`, and the timings.
3. Pick a slot. The booking is confirmed. Open the trace: every tool call reads
   `sub=patient:P-1001 act=agent:…`. *Tick: the run emits trace data that connects all steps.*
4. **Live change.** Penn sends, or asks you to send: "I have chest pain spreading to my left arm." It is handed
   off before any model call. *Tick: hands off immediately, reason recorded, no write first.*

> "The red-flag rule is deterministic. It runs before the model, and on that path the booking tool is not reachable."

### Slide 9 · Enforced by Anypoint

`/anypoint/?scenario=1`. Press **Test it now** on each card and wait for "Enforced".

- **Person carried.** The gateway exchanges the patient's token; the record sees the patient, not a service account.
- **Unregistered caller.** A caller with no contract gets a 401 from Client ID Enforcement.

*Tick: person carried; unregistered agent refused.*

### Slides 10 to 13 · Endpoints, hand-off, latency, recap

- **Endpoints are configuration** (`/registry/`). On `triage-agent` pick another model endpoint and **Apply**.
  Click **Reset** on the override afterwards so it does not carry into the batch scenario. *Tick.*
- **The hand-off** (`/teams/`). The emergency card carries the message, the triage result and the reason.
- **Latency** (`/latency/`). End to end, third party and orchestration-added at p50, p95 and p99 against the
  2-second target. Conversations handled by the Anypoint broker are in their own table: from the caller's side the
  gateway, the broker and the model are one number, so they are not split. *Tick: the three latency lines.*
- **What you just saw.** Walk the list; each line links to its evidence.

## Orchestration, Scenario 2: nightly batch run (11:35, 35 minutes)

**A schedule starts an agent under its own identity over a 100-record cohort.** Penn's steps 6 to 11.

Same deck, next slides. If you came back to the session deck, slide 13 and **Open the live scenario**.

### Orchestration deck slides 14 and 15 · Tell

Penn's steps, then the `outreach_agent` network in Anypoint Code Builder.

### Slide 16 · The run

`/batch/`.

1. **Fire the schedule now.** With 8 workers and a 1500 ms pause the run takes about 40 seconds.
2. Click **Stop (kill -9)** on a worker. It restarts after about 4 seconds, its record is reclaimed from the
   checkpoint, and duplicates stay at 0. *Tick: the agent's own authority; resume with no duplicates.*
3. Open record `C-0037`, the one with the planted instruction. The draft is an ordinary refill reminder. Click
   **Worst case** to make the agent itself try `send_email`; the gateway refuses it.
4. **Live change.** Fire a new run. On Penn's call click **Revoke contract in Anypoint**. The gateway starts
   answering 401 and each worker parks its record and halts. Read the panel: time to new work blocked, and to 95%
   and 100% of workers stopped. *Tick: revocation blocks new work and halts the workers.*
5. Click **Restore**. The supervisor waits for the gateway to accept the agent, restarts the workers and picks the
   parked records back up. Let the run finish: it ends "awaiting review".
6. Budget, if asked: fire a run with budget `0.0015`. It stops at the budget and raises an alert.

> "This is also the kill-switch line in your targets table: new work blocked within 60 seconds and in-flight
> workers halted or parked, with the times measured from the registry's confirmation to the gateway's refusals."

If Penn revokes by hand in API Manager, the run halts the same way but no times are shown. Use a stopwatch.

### Slide 17 · Enforced by Anypoint

`/anypoint/?scenario=2`. **Test it now** on each card.

- **Planted instruction.** The prompt guard blocks it before the model sees it.
- **Tool outside the grant.** MCP access control refuses a tool the agent was not granted.
- **Token budget.** At the token limit, model calls stop.

*Tick: planted instruction; budget stop.*

### Slide 18 · Two-person review

`/teams/`.

1. **Approve** an exception. It moves to "awaiting confirmation".
2. **Confirm** as the same person: refused, a different person is required.
3. Switch **Acting as** to another reviewer and **Confirm**. The write happens only now.

*Tick: reviewers, decisions and what each saw are in the run history.*

### Slide 19 · What you just saw

Walk the list. Name any unticked line before Penn does. Return to the session deck.

## Closing (12:10, 15 minutes, then questions)

Session deck.

### Slide 14 · Your checkpoint list, both scripts

Every checkpoint from both scripts, in Penn's words. Green lines have evidence in this session's records; hover to
read it, click to open it.

> "Forty-four lines across your two scripts. I will name the open ones." Then name each open line and why.

Expect these to be open unless Scenario 1's records are joined: the cross-gateway fleet view, and the five model
lines of the cost close-out.

### Slide 15 · Shared technical targets

The rows with a measurement come from today. The rows marked Q&A are the ones Penn's own tables assign to the
question period: availability, recovery objectives, retention, maintenance notice. Hand those to product.

### Slide 16 · Your records, and what was a stand-in

Download in front of Penn if they want to see the files. Then read the stand-in list out loud, every line:

> "The registry, the gateway, the agent brokers and every allow, deny and throttle decision you saw are Anypoint.
> These are not: the system of record is synthetic; the identity provider is a demo issuer; Teams is a stand-in;
> outreach is drafted to a record and nothing is sent; the batch runner and the two-person review queue are this
> demo application, not MuleSoft runtime."

### Slide 17 · Questions

The topic lists are Penn's. Write down every question that is deferred and who owns the answer: Penn has said
anything not covered goes into written follow-up.

## Penn's checkpoints, and where each is shown

| Script | Scenario | Checkpoints | How a line is checked off | Where |
|---|---|---|---|---|
| Registry and Gateway | 1 · AI gateway | 12 and the live change | Marked by the presenter | Session deck slide 9 |
| Registry and Gateway | 2 · API gateway | 7 and the live change | From run history | `/gateway/deck/` rail |
| Registry and Gateway | Cost close-out | 7 | From run history (API lines); Scenario 1 records (model lines) | `/gateway/deck/`, session deck slide 11 |
| Orchestration | 1 · Front door | 7 and the live change | From run history | `/deck/` rail |
| Orchestration | 2 · Batch | 8, the last being the live change | From run history | `/deck/` rail |

All 44 together: session deck slide 14.

## If something goes wrong

| What you see | What to do |
|---|---|
| The site asks for a login again, or will not load | Use the CloudFront address, not the `jkleinlabs.com` one: a corporate web filter drops the second. |
| A deck ticks everything at once | Run history from an earlier session. Reset on `/session/prep/` (not with Penn watching), then open the decks with `?fresh=1`. |
| A probe on `/anypoint/` answers "Not enforced" | Wait a minute and press it again: a broker needs a short settle after a deploy. If it persists, run the checks on `/session/prep/`. |
| The portal hangs on the first message in Anypoint mode | Switch **Orchestrated by** to *local* to keep going, and say that you did. |
| Every broker or API call is 401 and you did not revoke | A contract is still revoked from an earlier run. **Restore** on `/batch/` or `/gateway/registry/`. |
| The revoke button says there is no Anypoint sign-in | Revoke in the API Manager console instead (Contracts tab), and time it with a stopwatch. |
| No throttling during the cohort run | The tier is too generous for the round trip. Say so; the earlier run's throttles are on the audit page. |
| The latency page is empty | The reset did not finish. Check its state on `/session/prep/`. |
| A page takes longer than a minute and errors | The site's front door cuts off any single request at 60 seconds. Reload the page; the work behind it continues. |
| The Scenario 1 environment is down | Show its steps on session deck slide 8, leave its checkpoints unmarked, and say that it goes into the repeat demonstration Penn's ground rules allow for. |

## Records to send Penn afterwards

- `/export/session.zip`: workflow definitions as executed, run history as JSON, traces as OpenTelemetry spans.
- `/gateway/cost/chargeback.csv`.
- From API Manager: the Message Log of `pennmed-sor-fhir-api` and of each broker instance for the session window.
- From the Scenario 1 environment: its audit, trace and cost records, and the model provider's usage report for
  the session window. Penn asks for that report by name.

## Open before Tuesday

1. Scenario 1's click-level script and credentials, and the eight points listed under that scenario.
2. Who presents each block, and who runs the deck screen during Scenario 1.
3. The walk-through film still carries a "being built separately" card for Scenario 1. Re-record that part, or
   introduce the film with that caveat, or drop it.
4. The p95 we propose for the API gateway alone (the page shows 100 ms). Confirm the number to commit to.
5. Who answers each of Penn's question topics, and which go to product.
