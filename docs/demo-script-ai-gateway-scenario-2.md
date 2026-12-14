# Demo script: AI Registry and Gateway, Scenario 2

**API gateway: a scheduled agent calling system-of-record APIs, enforced by Anypoint Flex Gateway.**
Source: `DemoScripts-AIRegistryAndGatewayv.02.pdf`, steps 14 to 18, the Scenario 2 checkpoints, the live change, and
the API lines of the cost close-out.

Deck: `http://127.0.0.1:8000/gateway/deck/`. Press **N** for presenter notes.

## What Penn Medicine will see, in one paragraph

`followup-agent` is a scheduled agent with no person behind it. In Anypoint it is a client application (owner
Owner One, risk tier Medium) with a contract on the FHIR API instance and an SLA tier that is its quota. Every
call it makes goes to Flex Gateway. Through the gateway it exchanges its workload identity for a 120-second token
for that one API, reads appointments and patient records for a 100-record cohort, is throttled by its tier and
backs off, is refused when it tries to write, and is stopped when Penn Medicine revokes its contract in API Manager.

## What runs where

| Piece | Where it runs |
|---|---|
| Registry: client application, contract, SLA tier | Anypoint Exchange and API Manager |
| Gateway and every allow, deny and throttle decision | Anypoint Flex Gateway (`agent-shared-network-gw`, the gateway that hosts the agent networks), API instance `pennmed-sor-fhir-api` |
| Policies | Client ID Enforcement, SLA-based rate limiting, JWT Validation (all FHIR calls, plus write methods), Header Injection, Message Logging |
| System of record (FHIR API) and token issuer | This laptop, behind the gateway through the ngrok tunnel. They refuse anything that does not carry the key the gateway adds. Stand-ins for Epic and for Penn Medicine's identity provider. |
| The agent | A Python process on this laptop. Its schedule is fired from the console. |
| Checkpoint list, audit page, cost page | This demo app. They are written from what Anypoint answered and from what arrived behind the gateway. Anypoint's own per-request log is the Message Log of the API instance in API Manager. |

Say the last three rows out loud at the end; they are on the last slide.

## One-time setup

```bash
. .venv/bin/activate
python manage.py migrate
python manage.py seed_demo --api-lane-only        # adds followup-agent and its visit history; keeps everything else
python mcp_server.py                              # tools server on :8765 (restart it if it was already running)
ngrok http 8765 --host-header=rewrite             # skip if the tunnel is already up
python scripts/anypoint_api_gateway.py setup      # signs in to Anypoint; publishes the API, policies, tier, application, contract
python manage.py runserver                        # http://127.0.0.1:8000
python manage.py gateway_check --cohort 20        # the agent's calls against the real gateway, printed
```

`setup` signs in with the workshop account in `env.txt`. It writes the agent's client id and secret to `.env` and
what it read back from Anypoint (no secrets) to `exports/anypoint-api-gateway.json`. It can be run again at any
time. Run it again when:

- **the ngrok address changed** (the instance's upstream must follow it);
- **you want a different quota**: `FOLLOWUP_TIER_LIMIT=30 FOLLOWUP_TIER_WINDOW_S=10 python scripts/anypoint_api_gateway.py setup`.

`python scripts/anypoint_api_gateway.py teardown` removes the application and the API instance.

## Two minutes before

1. `python manage.py gateway_check` prints 401s for the copy, `read` for patient A and `denied` for the write.
2. Open `/gateway/registry/`. The contract is approved. If it says revoked, click **Restore the contract in Anypoint**
   and wait for "the gateway accepted the agent again".
3. Open `/gateway/deck/?fresh=1`. The rail on the right shows 0 of 15.
4. Open the API instance in API Manager in another tab (link on the registry page): Policies, Contracts and
   Message Log are the three things to show in the product.
5. Once you click inside a live page in the deck, use the ← → buttons at the top; the arrow keys go to the page.

## Run of show

"Tick" means the checkpoint checks itself off on the right rail; you do nothing.

### 1. Title

> "This is Scenario 2 from your AI Registry and Gateway script: the API gateway lane. It runs live on Anypoint
> Flex Gateway, on synthetic data. The list on the right is your checkpoint list. A line is checked off only when
> the records hold the evidence: what the gateway answered, and what did or did not reach the system of record."

### 2. How this session runs

Tell, show, tell. Restate their ground rules: our environment, synthetic data, one live change that they call,
and the raw records afterwards.

### 3. Two lanes, one registry

> "Your script covers three ways work starts: a person, one agent calling another, and an agent on its own
> authority. This is the third. There is one registry, Anypoint, and one gateway. The agent brokers you saw in
> the orchestration session are API instances on this same Flex Gateway."

Penn Medicine asked which lane serves MCP tools: the AI gateway lane (Scenario 1).

### 4. Your policy 3

Read their policy back, then the table: each clause, where it lives in Anypoint, and which policy enforces it.

### 5. What you asked to see

Their steps 14 to 18 and the live change. Ask who will call the revocation.

### 6. SHOW · Step 14: registry record → API access

`/gateway/registry/`, then the same thing in API Manager.

1. Left card: the client application, owner, risk tier, lifecycle, cost center, contract number and tier.
2. Right: application → contract → SLA tier → token. Then the operation table: two allowed, three not.
3. The policy list on the instance. Click **Open this API instance in Anypoint API Manager** and show Policies
   and Contracts there.

> "The registry record is a client application. Its grant is a contract on this API instance. Its quota is the
> contract's tier. The gateway checks the contract on every call."

Do not revoke yet.

### 7. SHOW · Steps 15, 16 and 18

`/gateway/console/`. Three buttons, left to right.

**15, Run the unregistered copy.** Four attempts, four 401s from Client ID Enforcement, tokens issued 0, reached
the system of record 0. *Tick: the API gateway refuses the unregistered copy.*

**16, GET /Appointment?patient=P-1001.** Two appointments. Read the token line: audience is this API, two read
scopes, lifetime 120 s. Then: "around the gateway, straight to the system of record: 401".
*Tick: short-lived, scoped token; no system-of-record keys.*

> "The agent holds its Anypoint client credentials and a workload identity. Neither opens the system of record.
> The key that does is added by the gateway, after its policies pass."

**18, POST /Appointment.** Refused by the gateway. Read: reached the system of record 0, appointments written 0,
a read with the same token 200. *Tick: the out-of-grant write is denied and recorded.*

### 8. SHOW · Step 17 and the live change

`/gateway/console/?focus=run`.

**17.** Click **Fire the schedule now**. Narrate: records read, calls that reached the system of record, then the
amber number. Each throttle is a 429 from SLA-based rate limiting; the event list shows the agent waiting until
the window resets, then retrying. Let it finish. *Tick: throttled calls, back-off, protection, audit.*

Say this plainly, it is in the evidence line: the tier holds exactly once the gateway's replicas share a count.
The first window after an idle spell can let through up to one tier per replica (we measured 40 against a tier of
20 in one window, then exactly 20 in each of the next six). Size the tier with that in mind.

**Live change.** Fire the schedule again. Hand over: "Tell me when." On their call click **Revoke the contract in
Anypoint** (or let Penn Medicine revoke it themselves in the API Manager console, Contracts tab). The bar turns red. Read
the green box: seconds from API Manager's confirmation to the gateway's first refusal; the agent's request for a
new token was refused too; nothing more reached the system of record; policy changes 0.
*Tick: live change.*

If Penn Medicine revokes by hand in API Manager, the run halts the same way but the page shows no time, because this app
did not see the moment of the change. Use a stopwatch and say so.

Click **Restore the contract**. Wait for "the gateway accepted the agent again" before moving on.

### 9. SHOW · Audit records

`/gateway/audit/`. Be exact about who wrote what.

> "Each row is one request sent to the gateway and what Anypoint answered: the agent, its contract and tier, the
> API operation, the decision and the policy that made it."

Click **Throttled**, then **Refused**, then **Arrived behind the gateway**: those rows are written on the system
of record's side under the same trace id, and no refused call is among them. Then open the **Message Log** of the
API instance in API Manager: that is Anypoint's own line for every request, including the refused ones.
*Tick: every audit event names the agent, its grant and the API called.*

### 10. SHOW · One fleet view

`/runs/`. The followup-agent runs sit beside the others; the authority is the agent. Open the cohort run: the
agent's call and the system of record's record of it share one W3C trace id carried through Flex Gateway.

This checkpoint stays open: the join with Scenario 1 records needs Scenario 1, which is not built yet. Say so.

### 11. SHOW · Latency and the API side of the close-out

`/gateway/cost/`.

Latency is measured from the agent's side: round trip, the system of record's own time, and the rest. The rest is
Flex Gateway plus the network legs from this laptop to CloudHub and back through the tunnel. State the p95 you
propose for the gateway alone and that Anypoint Monitoring reports that figure. Then protection (most calls that
arrived in any window against the tier), volume by agent and cost center, and the chargeback CSV.

### 12. What you just saw

Walk the list. Name the unticked line (the cross-gateway join) before Penn Medicine does.

### 13. Cost close-out: the API side

Two of seven lines tick from Scenario 2 (API volume, chargeback export). The model lines belong to Scenario 1.

### 14. Shared technical targets

Their table with this session's measurements.

### 15. After the session

Export, then the two lists: what ran on Anypoint, and what was a stand-in. Then questions.

## Penn Medicine's checkpoints and where each is shown

| Checkpoint | Enforced by | Shown on |
|---|---|---|
| The API gateway refuses the unregistered copy | Client ID Enforcement | Console, step 15 |
| Short-lived, scoped token through token exchange; no system-of-record keys | Token exchange through the gateway; JWT Validation; Header Injection | Console, step 16 |
| Every audit event names the agent, its grant and the API called | Records of the gateway's answers; Message Log in API Manager | Audit |
| Throttled calls: clear response, back-off, protection, audit | SLA-based rate limiting on the contract's tier | Console, step 17 |
| The out-of-grant write is denied and recorded | JWT Validation on write methods | Console, step 18 |
| Records join Scenario 1 records in one fleet view | W3C trace id through the gateway | Fleet view (open until Scenario 1 exists) |
| Latency p50 and p95, with a proposed p95 | Measured by the caller; Anypoint Monitoring | Cost |
| Live change: revoke in the registry, next call refused within 60 s, no gateway change | Contract revoked in API Manager; Client ID Enforcement | Console, step 17 |

## If something goes wrong

| What you see | What to do |
|---|---|
| "The API is not on Anypoint yet" | Run `python scripts/anypoint_api_gateway.py setup`. |
| Every call is 401 "Authentication Attempt Failed" and you did not revoke | The contract is revoked in API Manager from an earlier run: `python scripts/anypoint_api_gateway.py restore`. |
| Calls answer 502, 503 or 404 with no `x-sor-received` | The tunnel address changed or the tools server is down. Start both, then run `setup` again. |
| Calls are refused right after `setup` | The gateway has not picked up the contract or policy yet (about a minute for a new contract). Wait and run `gateway_check`. |
| No throttling during the cohort run | The tier is too generous for the round-trip time on this network. Lower it: `FOLLOWUP_TIER_LIMIT=10 ... setup`. |
| Revoke button says no Anypoint sign-in | `env.txt` is missing the workshop account. Revoke in the API Manager console instead. |

## Records to send Penn Medicine afterwards

- `/export/session.zip`: every record as JSON and as OpenTelemetry spans.
- `/gateway/cost/chargeback.csv`.
- From API Manager: the Message Log download for `pennmed-sor-fhir-api` for the session window.

## Open items

0. **Rate limiting is approximate in the first window after idle** (see step 17). The policy uses one shared counter
   (`clusterizable: true`); the gateway is sized "large" and shared with the agent networks, so its replica count was not changed.

1. **Scenario 1 is not built.** One Scenario 2 checkpoint (the cross-gateway join) and five close-out lines wait on it.
2. **Proposed p95 for the gateway alone** is set to 100 ms in `demo/gw_metrics.py` (`API_P95_TARGET_MS`). Confirm the number you want to commit to.
3. **Owner, risk tier and lifecycle** are in the client application's description in Anypoint. If Penn Medicine wants them as first-class registry fields, that is a question for the Agent Registry part of the discussion.
4. **The audit page is this demo's**, built from Anypoint's answers. Anypoint's own record is the Message Log and Anypoint Monitoring.
5. **The chargeback rate** ($0.0004 per call) is illustrative.
