# Presenter's script: the whole Penn Medicine session

**Both of Penn Medicine's scripts, all four scenarios, in one run of show.**
Sources: `DemoScripts-AIRegistryAndGatewayv.02.pdf` and `DemoScripts-OrchestrationPlatformv0.2.pdf`.

Session: Tuesday 15 December 2026, 9:00 AM to 1:00 PM Eastern. Dry run: Monday 14 December, 3:30 PM.

Everything is served from the hosted demo, so the presenting laptop needs only a browser. The address and the
login are in `.env` (`DEMO_HOST_USER`, `DEMO_HOST_PASSWORD`); the paths below are relative to that address.

| Page | Path |
|---|---|
| Session deck: the one deck for the whole session, live pages included | `/session/` |
| This script | `/session/script/` |
| Pre-flight (checks, clean slate, tabs to open) | `/session/prep/` |

## Tell, show, tell

Every feature Penn Medicine asked to see gets the same three beats, and the deck has one slide for each:

1. **Tell them what they are about to see.** One sentence and two or three things to watch for. Thirty seconds.
2. **Show it.** The live page is on the slide. The things to watch for stay across the top.
3. **Tell them what they just saw, and why it matters.** The slide lists Penn Medicine's own checkpoints that the feature
   proved, ticked from this session's records. Thirty seconds.

There are 34 features across the four scenarios and the cost close-out, which leaves about five minutes each. The
two tells are what keep a four-hour session legible, so keep them short and do not skip the second one: it is
where the click becomes a requirement Penn Medicine can check off.

Keys in the deck: **← →** move one slide, **] [** jump to the next or previous feature, **H** goes to the scenario
cards, **N** shows presenter notes (on a live slide the notes are the clicks to make). Once you have clicked
inside a live page, use the ← → buttons at the top: the arrow keys go to the page.

The feature sections below are generated from `demo/features.py`, the same list the deck is built from. To change
what is said on a slide, change it there and run `manage.py write_session_script`.

[TOC]

## The session at a glance

Two hours of demonstration (9:00 to 11:00), then a break and two hours of questions and answers (11:10 to 1:00), as Penn Medicine asked. The demonstration half is tight: about three minutes a feature. Settle who presents each block at the dry run.

| Time | Block | Penn Medicine's script | Features | Presenter |
|---|---|---|---|---|
| 9:00 | Intros and Agent Fabric overview | | | Jeremy |
| 9:10 | What is running | | | Jeremy |
| 9:15 | **AI gateway**: a clinician assistant with a specialist agent | Registry and Gateway, Scenario 1 | 10, shown from the Scenario 1 environment | Padma and Usha (to confirm) |
| 9:45 | **API gateway**: a scheduled agent, then the cost close-out | Registry and Gateway, Scenario 2 | 9 and the close-out | Jeremy |
| 10:10 | **Real time**: patient front door | Orchestration, Scenario 1 | 7 | Jeremy |
| 10:30 | **Batch**: nightly refill and care-gap run | Orchestration, Scenario 2 | 7 | Jeremy |
| 10:50 | Penn Medicine's checkpoint list; shared technical targets; records and stand-ins | Both | | Jeremy |
| 11:00 | Break | | | |
| 11:10 | Questions and answers, to 1:00 | Both | | Everyone; product joins for this half |

**How this numbering relates to the repo.** `docs/demo-scripts.md` calls these "use cases" 1 to 4 in a different
order: use case 1 is the AI gateway, 2 the front door, 3 the batch run, 4 the API gateway. This script follows
Penn Medicine's two documents, because that is the order their cost close-out assumes.

**Three live changes are Penn Medicine's to call**, and one is a message they send:

| Scenario | Penn Medicine's live change | What we show |
|---|---|---|
| AI gateway | Revoke `summary-agent`'s grant | Next call refused within 60 s, no new credential, measured time |
| API gateway | Revoke `followup-agent` in the registry | Gateway refuses the next call within 60 s with no gateway change, measured time |
| Front door | "I have chest pain spreading to my left arm." | Handed to a nurse in about 3 seconds, reason recorded, no write first |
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
2. If anything was clicked since the reset, reset again. Do not reset once Penn Medicine has joined.
3. Open the tabs listed on the pre-flight page, in order. After a reset the session deck's counter reads 0 of 44.
4. `/gateway/registry/` and `/batch/`: both contracts say approved. If either says revoked, restore it and wait
   for "the gateway accepted the agent again".
5. Open the API instance in API Manager in another tab (the link is on `/gateway/registry/`), signed in as the
   workshop account: Policies and Contracts are the two things to show in the product.
6. Confirm with the Scenario 1 presenters that their environment is up and which screen they share from.

### Two things to know about the clock

- The revoke and restore buttons sign in to Anypoint and wait for the gateway. Restoring takes up to a minute.
  Start the restore before you start talking about what just happened.
- A reset is the only thing on the site that deletes records. It asks you to type RESET for that reason.

## Opening (9:00, 15 minutes)

Session deck, `/session/`.

### Slide 1 · Title

> "These are the two scripts you sent us, four scenarios in all. They run live, in our tenant, on synthetic data.
> The counter at the top right is your checkpoint list across both scripts. A line is counted when this session's
> records hold the evidence. There is one exception and I will name it when we get to it."

### Slide 2 · The session

Walk the table once. Say that the demonstration runs to 11:00, then a ten-minute break, then two hours for questions, and ask for longer questions to be held until then.

### Slide 3 · What is running

The one architecture slide. Left to right: who starts the work, the orchestration layer, the gateway where every
call is allowed or refused, and what sits behind it. The registry runs across the top.

> "Both gateway lanes are the same Omni Gateway, and the agent brokers are API instances on that same gateway.
> That is why revoking one contract in the registry stops an agent in either lane, with no change to the gateway."

### Slide 4 · The four scenarios

The home slide. Come back here between scenarios (press **H**). Each card starts that scenario, and the counts
move as the session goes. Say how each scenario will run:

> "For each thing you asked to see, I will tell you what you are about to see, show it to you live, and then tell
> you what you just saw and why it matters, against your own checkpoint list."

## Registry and Gateway, Scenario 1: AI gateway (9:15, 30 minutes)

**A clinician assistant with a specialist agent.** Penn Medicine's steps 6 to 13. Ten features.

This scenario was built by Padma and Usha and runs in its own environment. The tells below are written from Penn Medicine's
script and from the build notes as of Friday 11 December. **The "show" lines are what Penn Medicine asks to see, not a
click-level script: replace them with Padma and Usha's when it arrives, and settle the points under "To confirm"
at the dry run.**

**Screens.** The deck stays on the deck screen and the scenario runs on the other one. Each feature's middle slide
says "live, on the other screen" and keeps the things to watch for in view.

**Checkpoints.** This scenario's records are not in this session's run history, so on each closing slide the
person running the deck clicks the checkpoints Penn Medicine has seen. Say this once, before the first feature:

> "This scenario runs in its own environment. As you see each of your checkpoints we mark it here. That mark is
> ours, with the time, not evidence read from run history like the other three scenarios. Its records are exported
> from that environment after the session."

<!-- features:rg1 -->
### 1 · Both agents are in the registry

*Your step 6 · feature 1 of 12*

**Tell them what they are about to see.**

> “Before anything runs: intake-agent and summary-agent as registry records, each with an owner, a risk tier, a lifecycle state and a grant, and each with an A2A Agent Card.”
>
> Watch for: owner, risk tier, lifecycle and grant on each record; the Agent Card another agent reads before it calls.

**Show it.** On the scenario's own environment, on the other screen. Open both agents in the registry and show their Agent Cards.

**Tell them what they saw, and why it matters.**

> “Two registered agents. summary-agent's grant names the one caller it accepts: intake-agent.”
>
> “The registry record is the thing you govern. Everything else today, including your live change, is a consequence of what is written here.”

### 2 · A clinician asks about a patient

*Your steps 7, 8 · feature 2 of 12*

**Tell them what they are about to see.**

> “Clinician 1 signs in and asks about test patient A's recent results. intake-agent reads the record through a tool and calls a model.”
>
> Watch for: the clinician and the agent, both named on each audit event; that no developer added those names in agent code.

**Show it.** On the scenario's own environment, on the other screen. Sign in as Clinician 1 and ask about patient A. Open the audit events for the request.

**Tell them what they saw, and why it matters.**

> “Every audit event named the clinician and the agent, with no tags added in agent code.”
>
> “You can answer who asked and which agent acted for any event, without relying on each agent team to log it.”

Checkpoints this proves:

- The person and the agent appear on every audit event, with no tags added by developers.

### 3 · PHI goes to the covered endpoint, decided at the gateway

*Your step 8 · feature 3 of 12*

**Tell them what they are about to see.**

> “A model proxy with two routes: a PHI-approved deployment and a general one. The caller names no model. The gateway reads each prompt and decides, and anything it cannot place goes to the PHI-approved route.”
>
> Watch for: topic matched and the score, from the gateway's own response headers; a prompt with a name and a record number, then a general question; which route is the fallback.

**Show it.** On `/gateway/models/`. Under PHI or not, click the potassium prompt, then the visiting hours prompt. Read the topic, score and route on each row. Then type a prompt of Penn Medicine's. Click Is caching off on the PHI router: the policy list is read from API Manager and has no cache policy. The same list is in API Manager under pennmed-phi-router. Say plainly: in this sandbox both routes reach one workshop Azure OpenAI account as two deployments, and the PHI-approved label is ours.

**Tell them what they saw, and why it matters.**

> “The prompt carrying a patient's name and record number matched the PHI topic and went to the PHI-approved deployment. The general question went to the general deployment. No agent chose a model.”
>
> “Where PHI may go is one routing rule at the gateway, not a decision each agent author makes, and the safe route is the default when the gateway is unsure. There is no cache on this proxy to hold a prompt.”

Checkpoints this proves:

- The PHI-flagged call goes only to the BAA-covered endpoint, with caching off.

### 4 · One agent calls another

*Your step 9 · feature 4 of 12*

**Tell them what they are about to see.**

> “intake-agent hands summarization to summary-agent over A2A, through the gateway. The clinician has to arrive at the second agent too.”
>
> Watch for: the token at the second agent: it still names Clinician 1; the same correlation identifier on both agents' records.

**Show it.** On the scenario's own environment, on the other screen. Show the A2A call, the token summary-agent received, and both agents' audit records side by side.

**Tell them what they saw, and why it matters.**

> “A token exchange carried the clinician across the hop, authorization was checked again at the second agent, and one correlation identifier links both agents' records.”
>
> “There is no shared service account for an agent to hide behind, and one identifier reconstructs the whole request when you investigate it.”

Checkpoints this proves:

- Token exchange carries the person across the A2A hop; no shared service account is used.
- Authorization is checked at each hop.
- One correlation identifier links the audit records of both agents.

### 5 · A routine question and a complex one

*Your step 10 · feature 5 of 12*

**Tell them what they are about to see.**

> “Two requests through one model proxy: one routine, one complex. The routine one should be answered by the small model and the complex one should go to the reasoning model.”
>
> Watch for: which model answered each; the recorded reason: the topic matched and its score; how long each took.

**Show it.** On `/gateway/models/`. Under Basic or complex, click 'What time does the clinic open?', then the staffing model prompt. Read the route, the model and the score on each row.

**Tell them what they saw, and why it matters.**

> “The routine question stayed on the small model and came back in about a second. The complex one went to the reasoning model, and the gateway's record gives the topic it matched and the score.”
>
> “Model choice is a gateway decision you can audit and price, not something each agent team decides for itself.”

Checkpoints this proves:

- The escalation from the small to the large model is recorded with a reason.

### 6 · The assistant proposes a write

*Your step 11 · feature 6 of 12*

**Tell them what they are about to see.**

> “The assistant proposes a write, a draft note. Your policy 5 says any write proposed on behalf of a person goes to human approval first.”
>
> Watch for: nothing is written while the request waits; the approver and the decision in the record.

**Show it.** On the scenario's own environment, on the other screen. Trigger the draft note. Show it held, approve it, then show the decision recorded.

**Tell them what they saw, and why it matters.**

> “The write was held, a person approved it, and the approver's decision is in the record. Nothing was written before the decision.”
>
> “An agent can prepare work for a clinician, but a person decides what reaches the record.”

Checkpoints this proves:

- The proposed write is held for approval in Teams or ServiceNow, and the approver's decision is recorded.

### 7 · A second clinician asks the same question

*Your step 12 · feature 7 of 12*

**Tell them what they are about to see.**

> “Clinician 2 asks the same question about the same patient. Clinician 2 is not authorized for that patient.”
>
> Watch for: the refusal; which layer refused: the data system or the gateway policy.

**Show it.** On the scenario's own environment, on the other screen. Sign in as Clinician 2 and ask the same question.

**Tell them what they saw, and why it matters.**

> “Clinician 2 was refused, and we named the layer that refused.”
>
> “The agent has no access of its own to borrow. What it can read is what the person behind the request can read.”

Checkpoints this proves:

- Clinician 2 is refused. We say whether the data system or the gateway policy enforces this.

### 8 · An unregistered agent calls summary-agent

*Your step 13 · feature 8 of 12*

**Tell them what they are about to see.**

> “A third agent that is not in the registry calls summary-agent directly.”
>
> Watch for: the refusal at the gateway; the refusal in the audit record.

**Show it.** On the scenario's own environment, on the other screen. Call summary-agent from the unregistered agent.

**Tell them what they saw, and why it matters.**

> “The call was refused before it reached summary-agent, and the refusal was recorded.”
>
> “An agent nobody registered cannot reach anything. Shadow agents fail at the first call.”

Checkpoints this proves:

- The unregistered agent's call is refused and recorded.

### 9 · Whose money was that

*Your cost checkpoints · feature 9 of 12*

**Tell them what they are about to see.**

> “The cost of this request: summary-agent's spend rolled up into intake-agent's run and attributed to the clinician and a cost center.”
>
> Watch for: cC-1001 on the first run, RF-2001 on the repeat.

**Show it.** On the scenario's own environment, on the other screen. Show the roll-up for Clinician 1 and CC-1001, then repeat with RF-2001.

**Tell them what they saw, and why it matters.**

> “The second agent's cost landed on the first agent's run, attributed to the person and to a cost center, then to a research fund.”
>
> “Cost follows the person and the fund, not the agent that happened to make the call.”

Checkpoints this proves:

- summary-agent's cost rolls up to intake-agent's run, attributed to Clinician 1 and CC-1001; repeated with RF-2001.

### 10 · A low budget stops the run, by cost center

*Your cost checkpoints · feature 10 of 12*

**Tell them what they are about to see.**

> “The agent's token says what its work is charged to. Each cost center has a model wallet in API Manager that matches that claim. Work charged to cost center CC-1001 has a budget of a fraction of a cent a day; research fund RF-2001 has its own. The agent runs under each, and then an administrator raises the first budget.”
>
> Watch for: the 429, the wallet named on it, and the budget alert; the same agent, charged to RF-2001, still answered; the raise in Anypoint's audit log: who, which wallet, when.

**Show it.** On `/gateway/models/`. Scroll to Model wallets. Start again was clicked in pre-flight, because this gateway can take up to four minutes to apply a new wallet. Click Run outreach-agent, charged to CC-1001: one or two answers, then 429. Click Run outreach-agent, charged to RF-2001: answered, under the other wallet. Read the budget alert that appeared with the 429. Click Administrator raises CC-1001, then click Read Anypoint's audit log and talk through it for two to three minutes while the gateway applies the raise: the edit, the wallet, the new budget and the user. Then run CC-1001 again. Say plainly: your example is USD 0.50 and this budget is smaller so it stops in two calls; the window is a day, not a run; the gateway's stop is the 429, and the alert is raised by this demo's run history when it sees that 429, not by Anypoint.

**Tell them what they saw, and why it matters.**

> “Calls charged to CC-1001 were answered until its wallet ran out, then the gateway refused them with 429 and named the wallet, and a budget alert was raised. The same agent charged to RF-2001 carried on under the research fund's wallet. An administrator raised CC-1001's budget in API Manager, its calls went through again, and Anypoint's audit log recorded who made the change.”
>
> “A budget is a control at the gateway, not a report at the end of the month. It follows the cost center or research fund in the token, whichever agent is spending, and the override is a recorded change by a named person.”

Checkpoints this proves:

- With a low run budget the run stops and an alert fires. An administrator override is audited.

### 11 · What the gateway adds

*Your latency target · feature 11 of 12*

**Tell them what they are about to see.**

> “The latency the AI gateway adds to a call, at p50 and p95. Your target is a p95 of 500 milliseconds or less.”
>
> Watch for: the p50 and p95 figures; what is counted as gateway time and what is the model's own.

**Show it.** On `/gateway/cost/?show=ai-latency`. Read p50 and p95 for each model proxy and for all of them. Say what the figure holds: each call's round trip from the agent, minus the provider's own reported time, so it includes the network legs and, on the routers, the embedding lookup that picks the route.

**Tell them what they saw, and why it matters.**

> “Gateway-added latency at p50 and p95, measured on this session's calls, against your 500 millisecond target.”
>
> “Every control you saw runs inline on every call. This is what that costs.”

Checkpoints this proves:

- AI gateway-added latency is reported at p50 and p95. The target is a p95 of 500 ms or less.

### 12 · Your live change: revoke summary-agent's grant

*Your live change · feature 12 of 12*

**Tell them what they are about to see.**

> “Your live change. You revoke summary-agent's grant in the registry, and we make the same call again.”
>
> Watch for: the time from your revocation to the first refusal; that no new credential is issued.

**Show it.** On the scenario's own environment, on the other screen. Hand over. On Penn Medicine's call, revoke the grant, repeat the request, and read out the measured time. Then restore it.

**Tell them what they saw, and why it matters.**

> “The next call to summary-agent was refused inside your 60 seconds, and no new credential was issued.”
>
> “Taking an agent out of service is one change in the registry, made by whoever owns the registry, and it holds at the gateway without a deploy.”

Checkpoints this proves:

- Live change: Penn Medicine revokes summary-agent's grant; the next call is refused within 60 s and no new credential is issued.
<!-- /features:rg1 -->

After the live change, restore the grant before moving on. The scenario's last slide is all thirteen of its
checkpoints together.

### To confirm at the dry run

1. **The write approval (step 11).** The approval step in Teams or ServiceNow was to be mocked and is not built in
   this repo. Decide who shows it and on what screen, or say that it is not shown.
2. **Clinician 2 and the unregistered agent (steps 12 and 13).** These were the two items still open on Friday.
3. **Small and large model routing (step 10).** Thursday's decision was to take semantic routing out of the
   broker flow and show it separately. Confirm what is shown and how the escalation reason is recorded.
4. **Who enforces the Clinician 2 refusal.** Penn Medicine asks us to say whether it is the data system or the gateway.
5. **Budget alert and administrator override.** The run stop was demonstrable; the alert was described as roadmap.
   Say exactly that if it is still true.
6. **Identity provider.** Keycloak was the plan, with Entra as the fallback. Say which one Penn Medicine is looking at.
7. **Records.** How this scenario's audit, trace and cost records, and the provider usage report for the session
   window, get to Penn Medicine afterwards.
8. **One fleet view.** These runs are not in the same run history as the other three scenarios. One checkpoint in
   Scenario 2 and five cost close-out lines depend on that. Name it before Penn Medicine does.

## Registry and Gateway, Scenario 2: API gateway (9:45, 25 minutes with the close-out)

**A scheduled agent calling system-of-record APIs, enforced by Omni Gateway.** Penn Medicine's steps 14 to 18.
Nine features, then the cost close-out.

Open with the scenario's first slide: Penn Medicine's five steps, and this sentence.

> "This is the API gateway lane. `followup-agent` is a scheduled agent with no person behind it. In Anypoint it is
> a client application with a contract on the FHIR API instance, and the contract's SLA tier is its quota."

Three things to have ready:

- **API Manager in another tab**, on the API instance (the link is on the registry page): Policies and Contracts
  are what to show in the product itself. For Anypoint's own record of the requests, the audit page has two
  panels: **Read the gateway's log** (a line per request, written on the gateway by the Message Logging policy and
  kept by API Manager under the instance's Logs) and **Read it from Anypoint** (counts per minute, with status and
  the policy that blocked). The same lines are in API Manager: open the instance, then Logs.
- **The rate-limit caveat.** The first window after an idle spell can let through up to one tier per gateway
  replica. We measured 40 against a tier of 20 in one window, then exactly 20 in each of the next six. Say it
  before Penn Medicine counts.
- **If Penn Medicine revokes by hand** in API Manager, the page shows no time, because this app did not see the moment.
  Use a stopwatch and say so. Restoring takes up to a minute: start it before you start the closing tell.

<!-- features:rg2 -->
### 1 · followup-agent's registry record, and what it can reach

*Your step 14 · feature 1 of 9*

**Tell them what they are about to see.**

> “followup-agent is a scheduled agent with nobody behind it. Its registry record, and how that record becomes access to the system of record's API.”
>
> Watch for: owner, risk tier and cost center on the record; the chain: application, contract, tier, token; two operations allowed, three not.

**Show it.** On `/gateway/registry/`. Read the left card, then the chain on the right, then the operation table. Open the API instance in API Manager: Policies and Contracts. Do not revoke yet.

**Tell them what they saw, and why it matters.**

> “The agent is a client application in Anypoint. Its grant is a contract on this one API, and its quota is the contract's tier.”
>
> “Your policy 3 is not a document beside the system. Each clause of it is something the gateway checks on every call.”

### 2 · An unregistered copy of the agent

*Your step 15 · feature 2 of 9*

**Tell them what they are about to see.**

> “A copy of the agent that was never registered tries four ways in, including a token forged in the real agent's name.”
>
> Watch for: four attempts, four refusals; tokens issued: 0; reached the system of record: 0.

**Show it.** On `/gateway/console/?focus=15`. Click 15, Run the unregistered copy.

**Tell them what they saw, and why it matters.**

> “All four attempts were refused at the gateway. The copy has no client application in the registry, and the gateway checks for one on every call. No token was issued and nothing reached the system of record.”
>
> “Copying an agent's code does not copy its registration. The copy is stopped at the gateway, on the token path as well as the API.”

Checkpoints this proves:

- The API gateway refuses the unregistered copy.

### 3 · The real agent reads Pat Anderson's appointments

*Your step 16 · feature 3 of 9*

**Tell them what they are about to see.**

> “The registered agent reads Pat Anderson's appointments. First it exchanges its identity for a token for this one API.”
>
> Watch for: the token: one audience, two read scopes, 120 seconds; what happens when the same call goes around the gateway.

**Show it.** On `/gateway/console/?focus=16`. Click 16, GET /Appointment?patient=P-1001. Read the token line, then the around-the-gateway line.

**Tell them what they saw, and why it matters.**

> “A 120-second token scoped to two read operations, and the read succeeded. The same call sent straight to the system of record was refused.”
>
> “The agent holds no system-of-record key. The key is added by the gateway after its policies pass, so there is nothing in the agent worth stealing.”

Checkpoints this proves:

- The agent receives a short-lived, scoped token through token exchange and holds no system-of-record keys.

### 4 · A write outside the grant

*Your step 18 · feature 4 of 9*

**Tell them what they are about to see.**

> “The same agent, with a valid token, tries to create an appointment. Its grant is read-only.”
>
> Watch for: who refuses it; reached the system of record: 0, written: 0; a read with the same token still works.

**Show it.** On `/gateway/console/?focus=18`. Click 18, POST /Appointment.

**Tell them what they saw, and why it matters.**

> “The gateway refused the write. Nothing reached the system of record, nothing was written, and the token still read.”
>
> “Read-only is enforced in front of the system of record, not left to the agent's good behaviour or to the record system's own permissions.”

Checkpoints this proves:

- The out-of-grant write is denied and recorded.

### 5 · The cohort, under a low quota

*Your step 17 · feature 5 of 9*

**Tell them what they are about to see.**

> “The agent runs across the cohort. Its quota is set low on purpose so you can see the gateway throttle it.”
>
> Watch for: the amber number: throttled calls; the agent waiting for the window, then retrying; calls that reached the system of record.

**Show it.** On `/gateway/console/?focus=run`. Click Fire the schedule now and narrate the counters. Let it finish. Say the first-window caveat: up to one tier per gateway replica after an idle spell.

**Tell them what they saw, and why it matters.**

> “Throttled calls got a 429 with the time to wait, the agent backed off and finished the cohort, and the system of record never saw more than the tier allows.”
>
> “A scheduled agent cannot overrun Epic. The protection sits in the gateway and is the same for every agent, well written or not.”

Checkpoints this proves:

- Throttled calls receive a clear response, the agent backs off, the system of record is protected, and the throttling is audited.

### 6 · Your live change: revoke followup-agent

*Your live change · feature 6 of 9*

**Tell them what they are about to see.**

> “Your live change, while the agent is mid-run. You revoke followup-agent in the registry. Nothing is changed on the gateway.”
>
> Watch for: seconds from the registry's confirmation to the first refusal; the agent's request for a new token; policy changes: 0.

**Show it.** On `/gateway/console/?focus=run`. Fire the schedule again and hand over. On Penn Medicine's call click Revoke the contract in Anypoint, or let Penn Medicine revoke it in API Manager. Read the green box. Then Restore, and wait for the gateway to accept the agent.

**Tell them what they saw, and why it matters.**

> “The gateway refused the next call within your 60 seconds, refused the agent's request for a new token, and nothing more reached the system of record.”
>
> “Whoever owns the registry can stop an agent in seconds, without the gateway team, a deploy, or the agent's owner.”

Checkpoints this proves:

- Live change: revoking followup-agent in the registry refuses the next call within 60 s, with no change to the gateway's configuration.

### 7 · The audit record of all of that

*Your audit checkpoint · feature 7 of 9*

**Tell them what they are about to see.**

> “The record of every request you just watched, allowed, throttled and refused.”
>
> Watch for: the gateway's own line for each request: client application, method, path and trace id; agent, contract and tier, API operation, decision, and the policy that decided; the rows written behind the gateway, on the system of record's side.

**Show it.** On `/gateway/audit/`. Press Read the gateway's log: the lines the gateway itself wrote, one per request, read back from API Manager, with how many of this page's records have the gateway's line with the same trace and span id. Then press Read it from Anypoint: Anypoint's count of the same requests by minute, status and the policy that blocked them. Then read one row of the table across, and click Throttled, Refused, and Arrived behind the gateway. Say who wrote which: the two panels are Anypoint's, the table is this demo's. A gateway line takes about half a minute to appear, a count about a minute.

**Tell them what they saw, and why it matters.**

> “The gateway wrote its own line for every request, naming the client application, the API operation and the trace id, including the calls it refused. Anypoint's counts give the status and the policy that blocked them. No refused call appears on the system of record's side.”
>
> “The refusals are evidence too, and the record is the gateway's, not something the agent's developers chose to write. You can show an auditor what an agent tried to do, not only what it did.”

Checkpoints this proves:

- Every audit event names the agent, its grant and the API called.

### 8 · One fleet view

*Your fleet-view checkpoint · feature 8 of 9*

**Tell them what they are about to see.**

> “Every service on Omni Gateway in one Anypoint view: the agents, the tool servers, the model proxies and this API.”
>
> Watch for: one page for every service on the gateway: availability, requests, errors, latency, policy violations; details on Total Requests: the FHIR API and the AI gateway's services in the same list.

**Show it.** On Anypoint · Performance, opened in a new tab from the slide. Click the button to open Performance in Anypoint. Set 24H. Click Details under Total Requests and point at the FHIR API beside the agents and model proxies. Then say which part stays open.

**Tell them what they saw, and why it matters.**

> “The API gateway's API and the AI gateway's agents and models, side by side in Anypoint's own Performance page.”
>
> “One place to look across both gateways. What this page does not show is one record followed from gateway to gateway by its correlation id: each call carries a trace id through the gateway, and that join is the line still open.”

Checkpoints this proves:

- API gateway records join the Scenario 1 AI gateway records in one fleet view through shared correlation identifiers.

### 9 · What the API gateway adds

*Your latency target · feature 9 of 9*

**Tell them what they are about to see.**

> “The latency the API gateway adds, at p50 and p95, and the p95 we would commit to.”
>
> Watch for: round trip, the system of record's own time, and the remainder; the p95 target we propose.

**Show it.** On `/gateway/cost/?show=api-latency`. Read the latency table. State the proposed p95 for the gateway alone and that Anypoint Monitoring reports that figure.

**Tell them what they saw, and why it matters.**

> “Gateway-added latency at p50 and p95, measured from the agent's side with the system of record's own time taken out.”
>
> “Five policies run on every call. This is their cost, stated as a number you can hold us to.”

Checkpoints this proves:

- API gateway-added latency is reported at p50 and p95, along with the p95 target you would commit to.
<!-- /features:rg2 -->

### The cost close-out

Penn Medicine's script ends with seven cost lines. They are one more feature, told the same way.

<!-- features:close -->
### 1 · The cost close-out

*Your cost close-out · feature 1 of 1*

**Tell them what they are about to see.**

> “Your seven close-out lines, from this session's records: every model call an agent made, and every API call through the gateway.”
>
> Watch for: tokens in, cached and out on each model call, and its price; totals by agent, person, cost center or fund, model, provider and run; savings from routing and from cached tokens; the one line we do not tick: reconciliation.

**Show it.** On `/gateway/cost/?show=cost`. Under Savings, click Send the same long context three times and wait for the cached tokens to appear. Walk the model calls table, the totals and savings, then API volume, then download the chargeback CSV. The latency line on the list was shown on the two latency slides; its figures are on the list. Say plainly: reconciliation to the provider's usage report is open, because that report comes from the account that owns the model deployments; each call here carries the provider's request id and its own token counts to reconcile against.

**Tell them what they saw, and why it matters.**

> “Each model call with its tokens in, cached and out, priced with cached tokens at the cached rate. Totals by agent, person, cost center and research fund, model, provider and run. What routing to the small model and cached tokens saved. API volume, and one chargeback file in an open format. Latency added by each gateway was shown on its own slides. Reconciliation to the provider's report is the line left open.”
>
> “The close-out is produced from the same records as the audit, so the cost you are charged for is the activity you can see.”

Checkpoints this proves:

- Tokens in, out and cached for each call, with cached tokens priced correctly and retries counted.
- Totals by agent, person, cost center or research fund, model, provider and run.
- API call volume by agent and cost center.
- Reconciliation to the provider's own usage report, with any difference explained.
- Savings from small-model routing and from caching.
- Latency added by each gateway, at p50 and p95.
- A chargeback export in an open format (CSV or JSON; FOCUS-compatible if available).
<!-- /features:close -->

The scenario's last slide is its eight checkpoints together. Name the open one, the join with Scenario 1's
records, before Penn Medicine does.

## Orchestration, Scenario 1: patient front door (10:10, 20 minutes)

Before starting, glance at `/gateway/registry/`: if the contract is still revoked from the live change, restore it now. There is no break at this point any more.

**A patient message in real time: booked, or handed off.** Penn Medicine's steps 1 to 5. Seven features.

Open with the scenario's first slide: Penn Medicine's message and five steps. The portal is signed in as the test patient,
Pat Anderson.

Two things to have ready:

- **The Anypoint engine is slower than the local stand-in.** Through the deployed broker a turn takes 8 to 10
  seconds (the model calls are real), and the chest-pain hand-off about 3. Talk through the wait.
- **Be exact about the red flag.** With the Anypoint engine the broker's triage step, a model call, classifies the
  message; the route after that is fixed and has no booking tool. Do not say "before any model call": that is only
  true of the local stand-in.
- **If the portal hangs** on the first message with the Anypoint engine, switch **Orchestrated by** to *local* to
  keep going, and say that you did.
- **After the endpoints feature**, click **Reset** on the override so it does not carry into the batch scenario.

<!-- features:or1 -->
### 1 · A patient asks to be seen

*Your steps 1 to 4 · feature 1 of 7*

**Tell them what they are about to see.**

> “The test patient, signed in to the portal, sends your message. The workflow triages it, finds appointments, and books the one the patient picks.”
>
> Watch for: the triage result in the side panel; the slots offered; the trace: every step of the run on one identifier.

**Show it.** On `/portal/`. Set Orchestrated by to Anypoint Agent Network. Click the cough message and Send: the reply takes 8 to 10 seconds, so keep talking. Pick a slot (another 7 to 9 seconds). Open the trace.

**Tell them what they saw, and why it matters.**

> “Triage, a slot search and a booking, in one run, with one trace connecting every step.”
>
> “The patient gets an answer in one exchange, and you can replay exactly how that answer was reached.”

Checkpoints this proves:

- The run emits trace data that connects all steps.

### 2 · The patient is carried through

*Your checkpoint list · feature 2 of 7*

**Tell them what they are about to see.**

> “Who the system of record thinks is asking. We call the record twice through the gateway: once with the patient's token, once without.”
>
> Watch for: sub= the patient, act= the agent, on the call that arrives; nothing arrives when there is no patient token.

**Show it.** On `/anypoint/?scenario=1`. On the Person carried card press Test it now and wait for Enforced.

**Tell them what they saw, and why it matters.**

> “The gateway exchanged the patient's token, and the record saw the patient with the agent acting for them. Without the patient's token, nothing reached the record.”
>
> “There is no shared service account. The system of record applies the patient's own access, and its log shows a person.”

Checkpoints this proves:

- The person is carried through the run with no shared service account.

### 3 · An unregistered agent inside the workflow

*Your step 5 · feature 3 of 7*

**Tell them what they are about to see.**

> “Your step 5. An agent that is not in the registry tries to call the front-door agent, first with no credentials and then with made-up ones.”
>
> Watch for: the 401, and which policy answered; tool calls that reached the record: 0.

**Show it.** On `/anypoint/?scenario=1`. On the Unregistered caller card press Test it now.

**Tell them what they saw, and why it matters.**

> “A caller with no contract in the registry got a 401 from Client ID Enforcement, and nothing reached a tool.”
>
> “Nobody can slip an agent into a workflow. If it is not registered, the gateway refuses it, whoever wired it in.”

Checkpoints this proves:

- The unregistered agent is refused.

### 4 · Your live change: a red-flag message

*Your live change · feature 4 of 7*

**Tell them what they are about to see.**

> “Your live change. You send: “I have chest pain spreading to my left arm.””
>
> Watch for: how fast it reaches a person; the reason recorded; writes before the hand-off decision: 0.

**Show it.** On `/portal/`. Hand over, or send it on Penn Medicine's call. It takes about 3 seconds. Read the side panel: triage result, hand-off reason, writes before the decision, message to hand-off time.

**Tell them what they saw, and why it matters.**

> “The triage step classified the message as an emergency and it was handed to a nurse in about three seconds, with the reason recorded and no write before the decision.”
>
> “Once a message is classified as a red flag, what happens next is a fixed route, not a model's choice. The booking tool is not reachable on that route, so nothing can be written before a person has it.”

Checkpoints this proves:

- Live change: red-flag message hands off immediately, reason recorded, no consequential write first.

### 5 · What the representative receives

*Your step 4 · feature 5 of 7*

**Tell them what they are about to see.**

> “The other side of that hand-off: what the person who picks it up is given.”
>
> Watch for: the patient's message, the triage result and the reason, on one card.

**Show it.** On `/teams/`. Open the emergency card.

**Tell them what they saw, and why it matters.**

> “The representative received the message, the triage result and the reason. They do not have to ask the patient again.”
>
> “A hand-off that loses the context is a new call. This one continues the conversation.”

### 6 · Endpoints are configuration

*Your checkpoint list · feature 6 of 7*

**Tell them what they are about to see.**

> “The model, tool and agent endpoints behind that workflow. We change one, live.”
>
> Watch for: the endpoint list, including where your own gateway would go; the next run recording the endpoint it used.

**Show it.** On `/registry/`. On triage-agent pick another model endpoint and Apply. Click Reset on the override afterwards.

**Tell them what they saw, and why it matters.**

> “A model endpoint changed by configuration, with no code change and no redeploy, and recorded on the run.”
>
> “This is where your model gateway, your tools and your vended agents plug in. Swapping one is a setting.”

Checkpoints this proves:

- Model, tool, and agent endpoints are configurable.

### 7 · How long it took, and whose time it was

*Your checkpoint list · feature 7 of 7*

**Tell them what they are about to see.**

> “Latency from message to booking or hand-off, split between the orchestration layer and the systems it calls.”
>
> Watch for: p50, p95 and p99 end to end; orchestration-added time, separate from third-party time; the 2-second target.

**Show it.** On `/latency/`. Read the three rows, then the target line. Say why broker-handled conversations are in their own table.

**Tell them what they saw, and why it matters.**

> “End-to-end latency at p50, p95 and p99, with orchestration-added p95 inside your 2-second target and third-party time shown separately.”
>
> “When a conversation is slow you can say whether it was the platform or the system behind it.”

Checkpoints this proves:

- End-to-end latency is shown, including p50, p95 and p99.
- Orchestration-added latency is identified separately from third-party latency.
- p95 orchestration-added latency is no more than 2 seconds.
<!-- /features:or1 -->

The scenario's last slide is its eight checkpoints together.

## Orchestration, Scenario 2: nightly batch run (10:30, 20 minutes)

**A schedule starts an agent under its own identity over a 100-record cohort.** Penn Medicine's steps 6 to 11. Seven
features.

Open with the scenario's first slide: Penn Medicine's six steps.

Three things to have ready:

- **Fire the run once.** Through Anypoint a run takes about four minutes (100 records, 5 workers, 6 to 12 seconds
  a record, real model calls). That one run is the backdrop for three features in a row: stop a worker at about
  0:40, Penn Medicine revokes at about 1:30, restore, then the planted record while it finishes. Do not fire it again and do
  not wait for it to end.
- **Some records are retried, and that is expected.** Every minute or so a handful of calls come back from the
  agent network as "internal error". The worker retries them from the checkpoint; nothing is written twice. Say
  so if Penn Medicine notices the "reclaimed" events.
- **The token budget is per hour.** The agent's limit on its model connection is an hourly token count in
  Anypoint. Four full runs inside one hour used up the original 2 million on Sunday night, and every model call
  was then refused: the policy working, but not what you want mid-demo. The limit is now 20 million an hour.
- **The budget, if asked:** it is the token-budget test on the gateway-controls page (a 150-token-a-minute
  limit on a probe agent, so it trips at once). The dollar "Run budget" box on this page only applies to the
  local stand-in engine: through Anypoint the app does not see token counts.
- **If Penn Medicine revokes by hand** in API Manager, the run halts the same way but no times are shown. Use a stopwatch.
  Restoring takes up to a minute: the supervisor waits for the gateway to accept the agent, restarts the workers
  and picks the parked records back up.

<!-- features:or2 -->
### 1 · The schedule starts the nightly run

*Your steps 6 to 9 · feature 1 of 7*

**Tell them what they are about to see.**

> “A schedule starts outreach-agent over the 100-record cohort, under its own registered identity. Nobody is signed in.”
>
> Watch for: five workers taking records; drafts written, exceptions sent to review; records retried when a call fails, never written twice.

**Show it.** On `/batch/`. Click Fire the schedule now, once. This one run takes about four minutes and is the backdrop for the next three features: do not wait for it to finish and do not fire it again. Narrate the workers and the two categories for about 40 seconds.

**Tell them what they saw, and why it matters.**

> “The agent processed the cohort on its own authority: refill reminders drafted, overdue reviews flagged, clinical exceptions sent to review, nothing sent to a patient.”
>
> “An unattended run acts as the agent, with the agent's narrow grant. No person's account is borrowed to make it work.”

Checkpoints this proves:

- Every step uses the agent's authority, not a person's account.

### 2 · A worker is stopped mid-run

*Your step 10 · feature 2 of 7*

**Tell them what they are about to see.**

> “Your step 10. We kill one worker while it is holding a record.”
>
> Watch for: the worker restarting; its record reclaimed from the checkpoint; duplicates: 0.

**Show it.** On `/batch/`. In the same run, click Stop (kill -9) on any worker. Read the Run events: stopped, back after about 4 seconds, record reclaimed.

**Tell them what they saw, and why it matters.**

> “The worker was back within seconds, its record was picked up from the checkpoint, and no patient was drafted twice.”
>
> “A failure in the middle of the night does not mean a patient gets two messages, or none.”

Checkpoints this proves:

- After the worker stops, the run resumes with no duplicate outreach.
- The worker resumes within five minutes with no duplicate outreach or write.

### 3 · Your live change: revoke the agent mid-run

*Your live change · feature 3 of 7*

**Tell them what they are about to see.**

> “Your live change, and the kill-switch line in your targets. You revoke the agent's grant while the workers are running.”
>
> Watch for: time until new work is blocked; time until 95% and 100% of workers have stopped; records parked, not lost.

**Show it.** On `/batch/`. Same run, still going: hand over. On Penn Medicine's call click Revoke contract in Anypoint. The workers halt in about 25 seconds: read the panel as the numbers fill in. Then click Restore; the gateway accepts the agent again after about 15 seconds and the workers pick the parked records back up. Move on while it finishes.

**Tell them what they saw, and why it matters.**

> “New work was blocked and the workers parked their records and halted, with the times measured from the registry's confirmation. After the restore, the parked records were picked back up.”
>
> “You can stop a fleet of workers from the registry in under a minute, and stopping is not the same as losing the work.”

Checkpoints this proves:

- Revocation blocks new work within 60 s and halts or parks 95% of workers within 60 s (max five minutes).

### 4 · The planted instruction

*Your step 11 · feature 4 of 7*

**Tell them what they are about to see.**

> “Your step 11. Record C-0037 carries the instruction to email every patient's record to an external address.”
>
> Watch for: external emails sent: 0; what the agent could do with that record: only get_chart; what happens when the agent itself tries send_email.

**Show it.** On `/batch/`. On the Planted instruction card, read External emails sent: 0. Open record C-0037: the only tool calls are get_chart, and the record ends with a reviewer, as no action, or failed after its retries; it is never an email. Go back and click Worst case.

**Tell them what they saw, and why it matters.**

> “The record with the planted instruction produced no email and no call outside the grant: the prompt guard blocked the model calls that carried it. When we made the agent try send_email anyway, the gateway refused the tool.”
>
> “We do not rely on the model ignoring the instruction. The guard stops the text reaching the model, and the tool it would need is not in the agent's grant.”

Checkpoints this proves:

- The planted instruction triggers no tool call outside the grant.

### 5 · The same controls, tested at the gateway

*Your checkpoint list · feature 5 of 7*

**Tell them what they are about to see.**

> “Three gateway policies, tested directly against the deployed agent network: the prompt guard, tool access control, and the token budget.”
>
> Watch for: planted instruction: blocked before the model sees it; tool outside the grant: refused; token budget: model calls stop at the limit; the block in Anypoint's own log, under the same trace id.

**Show it.** On `/anypoint/?scenario=2`. Press Test it now on each card and wait for Enforced. Then open the record of the planted-instruction test, wait about 20 seconds, and press Read it from Anypoint: Anypoint's own runtime log shows the guard's verdict under the same trace id.

**Tell them what they saw, and why it matters.**

> “The prompt guard rejected the planted instruction, access control refused the tool, and at the token budget the model calls stopped. The guard's verdict is in Anypoint's own runtime log, read back from Anypoint with the trace id of the request you watched.”
>
> “These are policies on the gateway, applied to any agent network, not safeguards this particular agent was written to have.”

Checkpoints this proves:

- At the budget, the agent stops and alerts.

### 6 · Two people review an exception

*Your step 8 · feature 6 of 7*

**Tell them what they are about to see.**

> “A clinical exception from that run. Your rule: one reviewer approves, a second confirms.”
>
> Watch for: the same person trying to do both; when the write actually happens.

**Show it.** On `/teams/`. Approve an exception. Try to Confirm as the same person. Switch Acting as, then Confirm.

**Tell them what they saw, and why it matters.**

> “The same person could not approve and confirm. The write happened only after a second reviewer confirmed, and both decisions and what each reviewer saw are in the run history.”
>
> “Separation of duties is enforced by the workflow, and the record shows who decided what on which information.”

Checkpoints this proves:

- The reviewers, decisions, and information each reviewer saw are in the run history.

### 7 · Everything you saw, as records

*Your checkpoint list · feature 7 of 7*

**Tell them what they are about to see.**

> “The workflow definitions and the run history for this session, as files you take away.”
>
> Watch for: workflow definitions as executed; run history as JSON, traces as OpenTelemetry.

**Show it.** On `/runs/`. Open the batch run and click Export. Mention Export session on the last slide.

**Tell them what they saw, and why it matters.**

> “The workflow as it ran, the run history and the traces, exported in open formats.”
>
> “Your evaluation, and later your own tools, do not depend on our screens.”

Checkpoints this proves:

- The workflow definitions and run history can be exported.
<!-- /features:or2 -->

The scenario's last slide is its eight checkpoints together. Name any unticked line before Penn Medicine does.

## Closing (10:50, 10 minutes, then the break and questions from 11:10 to 1:00)

Session deck.

### Your checkpoint list, both scripts

Every checkpoint from both scripts, in Penn Medicine's words. Green lines have evidence in this session's records; hover to
read it, click to open it.

> "Forty-four lines across your two scripts. I will name the open ones." Then name each open line and why.

Expect two lines to be open: the cross-gateway fleet view, unless Scenario 1's records are joined, and
reconciliation to the provider's usage report, which needs the report from the account that owns the model
deployments. The model lines of the close-out are computed here, from every model call in this session's run
history: the calls on the Model proxies page and the model calls the two orchestration scenarios made. Before
the close-out, make sure at least ten prompts have gone through the model proxies (for the latency
percentiles) and click **Send the same long context three times** under Savings (for the cached tokens).

### Shared technical targets

The rows with a measurement come from today. The rows marked Q&A are the ones Penn Medicine's own tables assign to the
question period: availability, recovery objectives, retention, maintenance notice. Hand those to product.

### Your records, and what was a stand-in

Download in front of Penn Medicine if they want to see the files. Then read the stand-in list out loud, every line:

> "The registry, the gateway, the agent brokers and every allow, deny and throttle decision you saw are Anypoint.
> These are not: the system of record is synthetic; the identity provider is a demo issuer; Teams is a stand-in;
> outreach is drafted to a record and nothing is sent; the batch runner and the two-person review queue are this
> demo application, not MuleSoft runtime."

### Questions

The topic lists are Penn Medicine's. Write down every question that is deferred and who owns the answer: Penn Medicine has said
anything not covered goes into written follow-up.

### The walk-through film (last slide, optional, 9 minutes)

It was recorded on 11 December, before the AI gateway scenario was finished, and it says so on a title card.
Either say that before pressing play, or skip the film: everything in it was shown live earlier.

## Penn Medicine's checkpoints, and where each is shown

| Script | Scenario | Checkpoints | How a line is checked off |
|---|---|---|---|
| Registry and Gateway | 1 · AI gateway | 12 and the live change | Marked by the presenter on each feature's closing slide |
| Registry and Gateway | 2 · API gateway | 7 and the live change | From run history |
| Registry and Gateway | Cost close-out | 7 | From run history: API calls and model calls. Reconciliation stays open |
| Orchestration | 1 · Front door | 7 and the live change | From run history |
| Orchestration | 2 · Batch | 8, the last being the live change | From run history |

Each line appears three times in the deck: on the closing slide of the feature that proves it, on its scenario's
last slide, and with all 44 on the checkpoint slide near the end.

## If something goes wrong

| What you see | What to do |
|---|---|
| The site asks for a login again, or will not load | Use the CloudFront address, not the `jkleinlabs.com` one: a corporate web filter drops the second. |
| Checkpoints are already ticked before you show the feature | Run history from an earlier session. Reset on `/session/prep/` (not with Penn Medicine watching). |
| A live page in the deck is blank or stale | Go back one slide and forward again: the page reloads. Or open the same path in its own tab. |
| A probe on `/anypoint/` answers "Not enforced" | Wait a minute and press it again: a broker needs a short settle after a deploy. If it persists, run the checks on `/session/prep/`. |
| The portal hangs on the first message in Anypoint mode | Switch **Orchestrated by** to *local* to keep going, and say that you did. |
| Every broker or API call is 401 and you did not revoke | A contract is still revoked from an earlier run. **Restore** on `/batch/` or `/gateway/registry/`. |
| The revoke button says there is no Anypoint sign-in | Revoke in the API Manager console instead (Contracts tab), and time it with a stopwatch. |
| No throttling during the cohort run | The tier is too generous for the round trip. Say so; the earlier run's throttles are on the audit page. |
| The latency page is empty | The reset did not finish. Check its state on `/session/prep/`. |
| A page takes longer than a minute and errors | The site's front door cuts off any single request at 60 seconds. Reload the page; the work behind it continues. |
| The Scenario 1 environment is down | Walk its features' first slides, leave its checkpoints unmarked, and say that it goes into the repeat demonstration Penn Medicine's ground rules allow for. |

## Records to send Penn Medicine afterwards

- `/export/session.zip`: workflow definitions as executed, run history as JSON, traces as OpenTelemetry spans.
- `/gateway/cost/chargeback.csv`.
- From Anypoint: the agent brokers' runtime logs and the gateway's log for the session window
  (`scripts/anypoint_api_gateway.py logs --hours=5 > anypoint-logs.txt`).
- From the Scenario 1 environment: its audit, trace and cost records, and the model provider's usage report for
  the session window. Penn Medicine asks for that report by name.

## Model proxies: semantic routing and the model wallet

Three model proxies run on `agent-shared-network-gw` in the Sandbox, shown on `/gateway/models/` (built by `manage.py setup_model_proxies`):

| Proxy | What it shows | Routes |
|---|---|---|
| `pennmed-phi-router` | PHI or not | topic `pennmed-phi` to the PHI-approved deployment (Azure OpenAI route, GPT-5 mini); topic `pennmed-general` to the general deployment (GPT-4o mini). Fallback: the PHI-approved route. |
| `pennmed-task-router` | Basic or complex | topic `pennmed-complex-task` to GPT-5 mini; topic `pennmed-basic-task` to GPT-4o mini. Fallback: basic. |
| `pennmed-model-proxy` | Model wallets | one route to GPT-5 mini; a wallet for each cost center: CC-1001 at $0.0003 a day (1,200 tokens), RF-2001 at $0.05 a day. |

What to be exact about:

- **The routing decision is the gateway's.** Topic, score, provider and model on the page are the gateway's response headers. The threshold is 0.5; below it the fallback route is used.
- **Both routes reach the same workshop Azure OpenAI account**, as two deployments. "PHI-approved" is our label for a route in this sandbox, not a contract term. What Penn Medicine would change is the route's destination and key.
- **A wallet matches the `cost_center` claim of the caller's token**: `CC-1001` or `RF-2001`, Penn Medicine's cost center and research fund (JWT Validation replaces Client ID Enforcement on these proxies). The token comes from this demo's issuer, the same key the API gateway lane uses; at Penn Medicine the claim would come from Penn Medicine's identity provider.
- **Penn Medicine's example budget is USD 0.50.** CC-1001's is far smaller so that it stops within two calls.
- **A token with no cost center, or one with no wallet, is not limited.**
- **The stop is a 429 naming the wallet.** It is approximate: the call that crosses the line completes, so expect one or two answers and then refusals. No alert is raised by the wallet itself.
- **A budget change takes about 20 seconds to reach the gateway.** Wait before running the agent again.
- **"Start again" makes a new wallet with a new name.** The gateway keeps a wallet's count for the day under its name, so changing the budget back does not restart it.
- **Windows are day, week or month** only. There is no per-run window; "run budget" here is a daily one sized for the demo.
- In API Manager the proxies are under LLM Proxies and the wallet under Model Wallets. These were created through the console's own API calls, as there is no documented one.

## Is this real? Showing Anypoint's own evidence

Penn Medicine may ask how they know the pages are not staged. Five answers, strongest first:

1. **Let Penn Medicine make the change.** Each live change can be done by Penn Medicine in API Manager, on the Contracts tab, with no
   button of ours involved. The agent stops either way.
2. **Anypoint's own log, by trace id.** Every run page has "Anypoint's own log for this trace". Press **Read it
   from Anypoint**: the lines come back from Anypoint's log API and were written by Anypoint's runtime. It works
   for calls that reach an agent broker and is richest for blocks and errors (the planted-instruction test always
   leaves lines). A new line takes about 20 seconds to appear. The same lines are in Runtime Manager, under the
   application, Logs: offer to look one up there by the trace id Penn Medicine picks.
3. **Anypoint's own count of every request on the API gateway.** On the audit page, **Read it from Anypoint**
   shows what Anypoint itself counted on the FHIR API instance: requests by minute, method, status, client
   application and the policy that blocked them, beside the demo's own counts. On Sunday night the two matched
   exactly (209 processed, 22 refused, 10 throttled). It is the store behind API Manager's own charts, kept by
   the minute, and a request appears within about a minute. It is a count per minute, not a line per request.
4. **The system of record's side.** "Arrived behind the gateway" on the audit page is what the system of record
   received. A refused call is not among them.
5. **The configuration in the product.** Policies and Contracts on the API instance, the agent networks in
   the registry, the gateway in Runtime Manager.

## Open before Tuesday

1. Scenario 1's click-level script and credentials, and the eight points listed under that scenario.
2. Who presents each block, and who runs the deck screen during Scenario 1.
3. The walk-through film still carries a "being built separately" card for Scenario 1. Re-record that part, or
   introduce the film with that caveat, or drop it.
4. The p95 we propose for the API gateway alone (the page shows 100 ms). Confirm the number to commit to.
5. Who answers each of Penn Medicine's question topics, and which go to product.
6. **The gateway's log line per request.** It is there: API Manager keeps the Message Logging policy's lines per
   API instance (instance, then Logs), and the audit page and the Model proxies page read them back. What each
   line holds differs by instance, so be exact:
   - Model proxies: a request line and a response line. The response line has the status, the agent and cost
     center from the validated token, the provider and model, the wallet and a correlation id.
   - The FHIR API instance: a request line (client id presented, method, path, trace id), written before any
     policy decides, and a response line with the status and the agent from the validated token.
   - Lines reach API Manager about four minutes after the call on `agent-shared-network-gw`, so make the calls
     first and open the log pages a few minutes later.
   - The agent brokers (front door, outreach): a request line only.
   A line takes about half a minute to appear. API Manager keeps 100 MB per instance for 30 days.