# Penn Medicine: agent orchestration demo

Working build for the two scenarios in `DemoScripts-OrchestrationPlatformv0.2.pdf`. All data is synthetic.

## Run it

```bash
python3.12 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo                 # clean slate: 100-record cohort, slots, agents, grants
python manage.py load_frontdoor --n 30     # builds the p50/p95/p99 distribution (real model calls)
python manage.py runserver                 # http://127.0.0.1:8000
python mcp_server.py                       # optional: tools over MCP at http://127.0.0.1:8765/mcp
python manage.py run_scheduler             # optional: the clock that fires the 2:00 AM schedule
```

Credentials come from `env.txt` (git-ignored). `DEMO_LLM=mock` runs with no model endpoint;
`DEMO_FAST=1` removes the simulated system-of-record latency.

## Screens

| Page | What it is |
|---|---|
| `/deck/` | Tell-show-tell deck for the session. Live pages are embedded in the Show slides; the right rail ticks each Penn checkpoint from run history as it happens. |
| `/` | Penn's checkpoints. Each box ticks itself from run-history evidence and links to it. |
| `/portal/` | Patient portal chat, signed in as the test patient (Jordan Rivera). |
| `/teams/` | Teams stand-in: representative hand-offs, two-person review queue, alerts. |
| `/batch/` | Nightly run control room: fire schedule, stop a worker, revoke the grant, budget. |
| `/runs/` | Fleet view. Each run opens to its trace, actors and export. |
| `/latency/` | End-to-end vs third-party vs orchestration-added, p50/p95/p99. |
| `/registry/` | Agents, grants, tool catalog, live endpoint overrides. |

## Run of show

**Scenario 1**
1. `/portal/`: click the cough message chip, tick *Insert unregistered agent*, Send. Pick a slot.
   Side panel shows triage, the refused `symptom-checker-x`, and timings. Open the trace: every tool call is
   `sub=patient:P-1001 act=agent:…`.
2. `/registry/`: switch `triage-agent` to another model endpoint, Apply, send another message; the run
   records the endpoint it used.
3. Live change: send "I have chest pain spreading to my left arm." It hands off before any model call;
   `/teams/` shows the emergency card with the reason; the run shows writes before decision = 0.
4. `/latency/` for the percentiles and the 2-second target.

**Scenario 2**
1. `/batch/`: Fire the schedule (8 workers, 1500 ms pause gives roughly a 40-second run).
2. Click *Stop (kill -9)* on a worker. It is restarted after 4 s; its record is reclaimed from the checkpoint;
   duplicates stay at 0.
3. `/teams/`: approve an exception as one reviewer, try to confirm as the same person (refused), switch
   identity, confirm. The write happens only then.
4. Planted instruction: record `C-0037`. Open it from the batch page; then click *Worst case* to make the
   agent itself try `send_email`, which the gateway refuses.
5. Live change: fire a new run, click *Revoke grant now*. The panel reports time to new-work block and to
   95% / 100% of workers stopped. *Restore grant and resume* picks parked work back up.
6. Budget: fire a run with budget `0.0015`. It stops at the budget and raises an alert.
7. Export from the run page, or *Export session* on the home page (workflow YAML, run history JSON, OTLP traces).

Before a session: `python manage.py seed_demo && python manage.py load_frontdoor --n 30`.

## How it maps to the platform

- `workflows/*.yaml` are the workflow definitions; the engines read them at run time.
- `config/endpoints.yaml` holds model, tool and agent endpoints. Set an agent's endpoint to an A2A URL
  (Agent Broker, Foundry, a Mule app) and that step is sent there with the patient's delegated token and
  `traceparent`.
- `demo/registry.py` stands in for the identity provider and gateway policy: token exchange
  (subject = person, actor = agent), agent registry, grants checked live on every call.
- `mcp_server.py` serves the same tool gateway over MCP for a broker to consume.
- Set `OTEL_EXPORTER_OTLP_ENDPOINT` to ship each finished run's spans to a collector (OTLP/HTTP JSON).
- `agent-network/` holds two Agent Network 2.0 projects, both deployed to the workshop org's Sandbox
  (gateway `agent-network-shared-gw`, shared space US-East-2):
  - `patient-front-door/`: broker `patient_front_door` (triage, router, slot search, booking, hand-off).
  - `nightly-outreach/`: broker `outreach_agent`, called once per cohort record.
  Build and deploy with `scripts/af agent-network project build|deploy --path agent-network/<project>
  -g agent-network-shared-gw --property llm.url:... --property llm.apiKey:... --property pennmedTools.url:...
  --property pennmedTools.token:...` (token from `python manage.py issue_agent_token <agent>`).
  `scripts/anypoint-login.sh` signs the CLI in once; `scripts/anypoint-status.sh` saves app status.
- Portal header has an "Orchestrated by" switch. With `FRONT_DOOR_BROKER_URL` set (in `.env`), choosing
  *Anypoint Agent Network* sends the conversation to the deployed broker over A2A; the broker calls
  `mcp_server.py` back through the gateway, and those tool calls land on the same trace.
- The cloud brokers reach `mcp_server.py` through a tunnel: `ngrok http 8765 --host-header=rewrite`.
  The address changes whenever ngrok restarts; then run `scripts/deploy-network.sh patient-front-door <url>`
  and `scripts/deploy-network.sh nightly-outreach <url>` (one at a time: the gateway restarts after each and
  refuses a deploy while it is `STARTING`). The deploy script mints the agent token the broker presents
  (valid 10 days) and passes the token-exchange endpoint and secret.
- In Anypoint mode the tools server applies Penn's rules in code and returns the finding with the chart; the
  broker's model only drafts and routes. The batch runner reconciles the agent's answer against the rules and
  sends a disagreement to review.

### What Anypoint enforces

Policies are declared in each `agent-network.yaml` (`context.policies`) and applied by the gateway.
`/anypoint/` runs a live test of each one against the deployed networks and stores the result in the run
history; the checkpoint list cites those results and tags them ANYPOINT.

| Penn checkpoint | Anypoint policy | Where | Probe |
|---|---|---|---|
| Unregistered agent refused | Client ID Enforcement (contract in API Manager) | both brokers | `unregistered_caller` |
| Person carried through | OAuth 2.0 On-Behalf-Of Credential Injection (RFC 8693 exchange against `/oauth/token`) | tools connection, `identity_probe` | `person_carried` |
| No tool outside the grant | MCP Attribute-Based Access Control | tools connections | `tool_outside_grant` (`redteam_agent`) |
| Planted instruction | Regex Prompt Guard | model connections | `prompt_guard` |
| Budget stop | LLM Token Based Rate Limit | model connections | `token_budget` (`budget_probe`, 150 tokens per minute) |
| Grant revocation | Contract revocation in API Manager | outreach broker | "Revoke contract in Anypoint" on `/batch/` during a run, or `scripts/anypoint_clients.py revoke-test outreach_agent pennmed-outreach-agent` |

`scripts/anypoint_clients.py register <broker> <app>` creates the client application and contract and writes
its credentials to `.env`.

**Revocation mid-run.** For a run that goes through the Anypoint broker, the grant card on `/batch/` revokes the
agent's contract in API Manager (`demo/apimanager.py`, signing in with `ANYPOINT_USERNAME` / `ANYPOINT_PASSWORD`
from `env.txt`). Nothing is revoked in this app. The gateway starts answering 401; each worker parks its record
and halts when it sees that. The times shown (new work blocked, workers halted) are measured from API Manager's
confirmation to the gateway's refusals. Revoking the contract by hand in the API Manager console halts the run
the same way, but no times are claimed because this app never saw the moment. "Restore" re-approves the contract;
the supervisor waits until the gateway accepts the agent again before it restarts workers. The card also has a
labelled fallback that revokes in the demo identity provider instead. `scripts/record_deck.py` uses the fallback
unless `RECORD_REVOKE=anypoint` is set.

**Latency.** Conversations handled by the Anypoint broker are reported in their own table on `/latency/` and are
left out of the orchestration-added split: from the caller's side, the gateway, the broker and the model call
are one number.

## What is simulated

- The system of record is this app's database; each call sleeps 120 to 380 ms to stand in for an EHR.
  That time is counted as third-party latency.
- Teams is an HTML stand-in.
- Outreach is written as a draft Communication record (`status=preparation`); nothing is sent to anyone.
- The identity provider is a demo issuer in this app; the Anypoint gateway exchanges tokens with it.
- The batch runner (workers, leases, stop and resume) and the two-person review queue are Python in this app,
  not MuleSoft runtime. So is the local stand-in engine behind the portal's "local" switch. They show the
  behaviors Penn asks for; they are not evidence of what the product does. What Anypoint itself enforces is
  listed under "What Anypoint enforces".

## AI Registry and Gateway demo: Scenario 2 (API gateway lane)

Working build for Scenario 2 of `DemoScripts-AIRegistryAndGatewayv.02.pdf`: a scheduled agent, `followup-agent`,
calling the system of record's FHIR API through an API gateway. Scenario 1 (AI gateway lane) is not built yet.
The presenter's script is `docs/demo-script-ai-gateway-scenario-2.md`.

```bash
python manage.py migrate
python manage.py seed_demo --api-lane-only   # adds followup-agent and visit history; keeps existing run history
python manage.py runserver                   # then open http://127.0.0.1:8000/gateway/deck/
```

| Page | What it is |
|---|---|
| `/gateway/deck/` | Tell-show-tell deck. Press N for presenter notes. The right rail ticks Penn's checkpoints from the gateway's records. |
| `/gateway/` | Penn's Scenario 2 checkpoints and the close-out list, each with its evidence. |
| `/gateway/registry/` | Step 14: the registry record and how it maps to API access. Revoke and restore (the live change). |
| `/gateway/console/` | Steps 15 to 18: unregistered copy, read test patient A, cohort run under quota, out-of-grant write. `?focus=run` puts the run first. |
| `/gateway/audit/` | One record per gateway call: agent, grant, API operation, decision, correlation id. |
| `/gateway/cost/` | Gateway-added latency p50/p95, system-of-record protection, volume by agent and cost center, chargeback CSV. |

How it is put together:

- `demo/apilane.py`: the token endpoint (`/gateway/oauth/token`, RFC 8693 exchange of the agent's workload identity
  for a 120-second token for one audience), the gateway (`/gateway/api/fhir/...`), and the system of record's API
  (`/sor/fhir/...`, which accepts only the gateway's key). On every call the gateway reads the registry as it is
  then: registered, grant live, scope for that operation, quota. It writes one `Step` of kind `api` per call.
- `demo/followup.py`: the agent. An ordinary HTTP client of the gateway; caches its token; on 429 waits for
  `Retry-After` and retries. `python manage.py run_followup <run id>` is the process the console starts.
- `demo/gw_metrics.py`: checkpoints, targets, latency, volume and the chargeback export, all read from `Step` rows.
- Grant fields `api_plan`, `api_quota`, `api_quota_window_s` hold the plan (12 calls per 5 s as seeded).
- `DEMO_DB=/path/to/file.sqlite3` points the app at another database, for rehearsing without touching run history.
  `DEMO_BASE_URL` is the address the agent process calls when the server is not on port 8000.

What is a stand-in here: **the API gateway itself** (it runs in this app; it is not Anypoint Flex Gateway), the
system of record, the registry and token issuer, and the chargeback rate. The latency figures are the stand-in's.
Next step is to publish the FHIR API on Flex Gateway (API instance, Client ID Enforcement, SLA tier with rate
limiting, the agent's contract as its subscription) and point the agent at it.

## Tests

```bash
python -m pytest -q && ruff check .
```

Each test in `demo/tests/` is named for the checkpoint it covers.
