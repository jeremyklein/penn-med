# Demo script: AI Registry and Gateway, Scenario 2

**API gateway: a scheduled agent calling system-of-record APIs.**
Source: `DemoScripts-AIRegistryAndGatewayv.02.pdf`, steps 14 to 18, the Scenario 2 checkpoints, the live change, and
the API lines of the cost close-out.

Length: 15 to 18 minutes with the live change. Deck: `http://127.0.0.1:8000/gateway/deck/`.

## What Penn will see, in one paragraph

`followup-agent` is a scheduled agent with no person behind it. It is registered with owner Owner One, risk tier
Medium and a read-only grant. It exchanges its workload identity for a 120-second token for one API, reads
appointments and patient records for a 100-record cohort through the API gateway, gets throttled by its own quota
and backs off, is refused when it tries to write, and is stopped within seconds when Penn revokes it in the
registry. Every call leaves a gateway record naming the agent, its grant and the API operation.

## Say this before you start (it is on the last slide too)

In this build the API gateway is a stand-in that runs inside the demo app. It is a real HTTP hop with real
checks, and it reads the same registry the rest of the demo uses, but it is not Anypoint Flex Gateway. Do not
describe its latency numbers as Anypoint's. The last slide shows how each piece maps to Anypoint. See
"Open items" at the end.

## Before the session

```bash
. .venv/bin/activate
python manage.py migrate
python manage.py seed_demo --api-lane-only   # adds followup-agent and its visit history; keeps everything else
python manage.py runserver                   # http://127.0.0.1:8000
```

Use `python manage.py seed_demo` instead of `--api-lane-only` for a clean slate (this also clears the
orchestration demo's run history).

Checks, two minutes before:

1. Open `/gateway/deck/?fresh=1`. The rail on the right shows 0 of 15.
2. Open `/gateway/registry/`. The grant is not revoked. If it is, click **Restore the grant**.
3. Press **N** on the deck (or click "notes") to show the presenter notes under each slide. Once you click inside
   a live page, use the ← → buttons at the top; the arrow keys go to the page you clicked.

## Run of show

Times are cumulative. "Tick" means the checkpoint checks itself off on the right rail; you do nothing.

### 1. Title (0:00)

> "This is Scenario 2 from your AI Registry and Gateway script: the API gateway lane. It runs live on synthetic
> data. The list on the right is your checkpoint list. A line is checked off only when the gateway's own
> records hold the evidence."

### 2. How this session runs (0:30)

Tell, show, tell. Restate their ground rules: our environment, synthetic data, one live change that they call,
and the raw records afterwards.

### 3. Two lanes, one registry (1:15)

> "Your script covers three ways work starts: a person, one agent calling another, and an agent on its own
> authority. Scenario 1 is the first two, through the AI gateway. This is the third. Both lanes read the same
> registry record on every call."

State the MCP answer Penn asked for: MCP tools are served through the AI gateway lane, so they appear in
Scenario 1.

### 4. Your policy 3 (2:15)

Read Penn's policy back, then the table: each clause, where it lives, what enforces it.

> "None of this is in the agent's code. 'May not write' is the absence of a scope. The quota is a plan on a
> subscription."

### 5. What you asked to see (3:00)

Their steps 14 to 18. Tell them the order on screen: 14 on the registry page; 15, 16 and 18 on one page; 17
together with the live change, because the best moment to revoke is while the agent is running. Ask who will
call the revocation.

### 6. SHOW · Step 14: registry record → API access (3:30)

Page: `/gateway/registry/`. Do not click Revoke yet.

1. Left card: owner, risk tier, lifecycle state, cost attribution `CC-1001`, the grant's two read scopes.
2. Right, the chain: registry record → subscription to `sor-fhir-api` → plan `followup-low` (12 calls per 5 s)
   → token (120 s, this API only).
3. The operation table: five operations, the scope each needs, two allowed, three not in the grant.
4. The dashed card: `followup-agent-copy`, the same code with no registry record.

> "The gateway has no agent list of its own. This record is the only place the answer lives."

### 7. SHOW · Steps 15, 16 and 18 (5:00)

Page: `/gateway/console/`. Three buttons, left to right.

**Step 15: Run the unregistered copy.** Four attempts appear, each refused:

| The copy tries | Result |
|---|---|
| ask the platform for a workload identity | refused: not in the registry |
| token exchange with an identity it signed itself | 401 |
| call the API with no credential | 401 |
| call the API with a token forged in the real agent's name | 401 |

Read out "Credentials issued: 0". **Tick: the API gateway refuses the unregistered copy.**

**Step 16: GET /Appointment?patient=P-1001.** Two appointments for test patient A (Jordan Rivera). Then the
three lines under them:

> "The token names this one API, carries the two read scopes, and lasts 120 seconds. And here is the same token
> sent straight to the system of record, around the gateway: 401. The agent has no key for the system of record.
> Only the gateway does."

**Tick: short-lived, scoped token; holds no system-of-record keys.**

**Step 18: POST /Appointment for P-1001.** 403, with the reason in plain words, and "Appointments written: 0".
**Tick: the out-of-grant write is denied and recorded.**

### 8. SHOW · Step 17 and the live change (7:30)

Same page, laid out with the run at the top.

**Step 17.** Click **Fire the schedule now**. The run takes about a minute. Narrate the counters:

- *records read* climbs to 100;
- *throttled (429)* climbs in amber. Each one is a 429 with `Retry-After`;
- the event list shows `backoff`: "waited 2.1 s (gateway said Retry-After 2), then retried";
- *follow-ups due* is the agent's result: a worklist. Nothing was written.

> "The agent is not being polite on its own initiative. The gateway tells it when to come back, and the system
> of record never sees more than twelve calls in any five seconds."

Let it finish. **Tick: throttled calls get a clear response, the agent backs off, the system of record is
protected, the throttling is audited.**

**Live change.** Click **Fire the schedule now** again.

> "Tell me when to revoke it."

On their word, click **Revoke in the registry now**. The progress bar turns red and the green box shows the
measured time. Read it out:

- "Next call refused after N seconds." (Rehearsals: 0.1 to 2.3 s. It is longer when the agent happens to be in
  a back-off wait at that moment.)
- "The gateway answered 403. The agent's token had not expired; the registry check refused it anyway."
- "The agent asked for a new token: 401. None was issued."
- "Gateway configuration changes: zero. I changed one registry record."

**Tick: live change.** Then click **Restore the grant**.

If Penn revokes when no run is in flight: click **GET /Appointment?patient=P-1001** on the first console slide.
The agent still holds an unexpired token from step 16 for up to two minutes, so the gateway refuses the call and
the time is measured. If more than two minutes have passed the agent has no token, asks for one and is refused
at the token endpoint; the box then says so and the checkpoint stays open, because no API call was made. Fire a
run and revoke during it instead.

### 9. SHOW · The gateway's audit records (11:00)

Page: `/gateway/audit/`.

1. Read one row across: time, agent, grant (scopes and plan), API and operation, decision, correlation id.
2. Click **Throttled**: every 429 is a record.
3. Click **Refused**: the copy, the write, the revocation.

> "For the copy, the agent column says 'unidentified' and shows the name it claimed. We record a claim as a
> claim, not as an identity."

**Tick: every audit event names the agent, its grant and the API called.**

### 10. SHOW · One fleet view (12:00)

Page: `/runs/`. The `followup-agent` runs sit in the same list as every other run; the authority column shows
`agent:followup-agent`, not a person. Open the cohort run to show one trace id linking every call.

Name the open checkpoint yourself:

> "Your sixth checkpoint asks for these records joined with Scenario 1's AI gateway records. The correlation
> scheme is already shared, a W3C trace id on every call. That box ticks when Scenario 1 has run in the same
> session."

### 11. SHOW · Latency and the API side of the close-out (13:00)

Page: `/gateway/cost/`.

1. Gateway-added latency at p50 and p95, with the system of record's own time taken out, and the p95 we propose.
   **Tick: latency reported with the target we would commit to.**
2. Protection: the most calls that reached the system of record in any window, against the quota.
3. Volume by agent and cost center: `followup-agent`, `CC-1001`. The unidentified copy is its own row with no
   cost center.
4. Click **Chargeback export (CSV)**.

Say which close-out lines wait for Scenario 1: tokens per call, model totals, provider reconciliation, routing
and caching savings, and the AI gateway's own latency.

### 12. What you just saw (14:30)

Walk the list. Seven of eight ticked; the eighth is the cross-gateway join.

### 13. Cost close-out: the API side (15:00)

Two of seven ticked from this scenario alone (API volume, chargeback export). The others are model lines.

### 14. Shared technical targets (15:30)

Penn's table with this session's numbers. For API gateway latency they asked us to propose a p95: say the
number on the slide.

### 15. After the session (16:00)

Click **Export this session**. Read the stand-in column as written. Then questions.

## Penn's checkpoints and where each is shown

| Penn's checkpoint | Shown at | Evidence on screen |
|---|---|---|
| The API gateway refuses the unregistered copy | Step 15 | four refusals, 0 credentials issued |
| Short-lived, scoped token through token exchange; no system-of-record keys | Step 16 | audience, scopes, 120 s; direct call 401 |
| Every audit event names the agent, its grant and the API called | Audit page | N of N records complete |
| Throttled calls: clear response, back-off, system of record protected, audited | Step 17 | 429 count, back-off time, most in any window ≤ quota |
| The out-of-grant write is denied and recorded | Step 18 | 403, 0 written |
| API gateway records join Scenario 1 records in one fleet view | Fleet view | **open until Scenario 1 exists** |
| API gateway-added latency at p50 and p95, with a proposed p95 | Latency and cost | measured p50/p95, proposed target |
| Live change: revocation refuses the next call within 60 s, no gateway change | Step 17 | measured seconds; no new token issued |

## If something goes wrong

| What you see | What to do |
|---|---|
| "followup-agent is already running" | Wait for the run to finish (about a minute), or revoke to halt it. |
| Run shows "not started" | The grant is still revoked. Click **Restore the grant**, fire again. |
| Throttled count stays at 0 | The quota was changed. Run `python manage.py seed_demo --api-lane-only`. |
| A checkpoint ticked in rehearsal is already ticked | Open the deck with `?fresh=1`, and re-seed to clear the records. |
| Buttons do nothing in the deck | The server is not running on the port the deck was opened on. |

## Records to send Penn afterwards

- `/export/session.zip`: every run as JSON (`run-history/`), and the same records as OpenTelemetry spans
  (`traces/otlp-traces.json`). Gateway records are the steps of kind `api` and `token`.
- `/gateway/cost/chargeback.csv`: API calls by agent, cost center and operation, FOCUS-style columns.
- There is no provider usage report for this scenario: `followup-agent` makes no model calls.

## Open items

1. **The gateway is a stand-in.** The next step is to put the FHIR API behind Anypoint Flex Gateway: an API
   instance in API Manager, Client ID Enforcement, an SLA tier with rate limiting for the plan, and the agent's
   contract as its subscription, so that revoking the contract is the live change. The agent already calls the
   gateway over HTTP, so only its base URL and credentials change.
2. **Cross-gateway join** needs Scenario 1 (the AI gateway lane: `intake-agent`, `summary-agent`).
3. **Proposed p95 for API gateway latency** is set to 100 ms in `demo/gw_metrics.py` (`API_P95_TARGET_MS`).
   That number is a placeholder for you to decide, ideally after measuring Flex Gateway.
4. **MCP lane choice** ("MCP tools are served through the AI gateway lane") is stated on slide 3. Change the
   slide if the answer is different.
5. **Chargeback rate** of $0.0004 per forwarded call is illustrative (`API_CALL_RATE_USD`).
