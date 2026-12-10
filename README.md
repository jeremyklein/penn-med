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
- The cloud brokers reach `mcp_server.py` through a temporary tunnel:
  `cloudflared tunnel --url http://127.0.0.1:8765 --http-host-header 127.0.0.1:8765`.
  These tunnels expire without warning (one lasted about two and a half hours). When that happens the
  brokers return errors and a redeploy crash-loops; open a new tunnel and run
  `scripts/deploy-network.sh patient-front-door <url>` and `scripts/deploy-network.sh nightly-outreach <url>`.
- In Anypoint mode the tools server applies Penn's rules in code and returns the finding with the chart; the
  broker's model only drafts and routes. Instruction-like free text in chart notes is withheld and flagged
  before it reaches a model.

## What is simulated

- The system of record is this app's database; each call sleeps 120 to 380 ms to stand in for an EHR.
  That time is counted as third-party latency.
- Teams is an HTML stand-in.
- Outreach is written as a draft Communication record (`status=preparation`); nothing is sent to anyone.
- The orchestration engine, workers, checkpoints, grants and budget enforcement here are Python, not
  MuleSoft runtime. They show the behaviors Penn asks for; they are not evidence of what the product does.

## Tests

```bash
python -m pytest -q && ruff check .
```

Each test in `demo/tests/` is named for the checkpoint it covers.
