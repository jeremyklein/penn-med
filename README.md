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
| `/deck/` | Tell-show-tell deck for the session. Live pages are embedded in the Show slides; the right rail ticks each Penn Medicine checkpoint from run history as it happens. |
| `/` | Penn Medicine's checkpoints. Each box ticks itself from run-history evidence and links to it. |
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
- `agent-network/` holds two Agent Network 2.0 projects, both deployed to the Sandbox of the org named by `ANYPOINT_ORG` in `env.txt`
  (gateway `agent-shared-network-gw`, a private space in US-East-2):
  - `patient-front-door/`: broker `patient_front_door` (triage, router, slot search, booking, hand-off).
  - `nightly-outreach/`: broker `outreach_agent`, called once per cohort record.
  Build and deploy with `scripts/af agent-network project build|deploy --path agent-network/<project>
  -g agent-shared-network-gw --property llm.url:... --property llm.apiKey:... --property pennmedTools.url:...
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
- In Anypoint mode the tools server applies Penn Medicine's rules in code and returns the finding with the chart; the
  broker's model only drafts and routes. The batch runner reconciles the agent's answer against the rules and
  sends a disagreement to review.

### What Anypoint enforces

Policies are declared in each `agent-network.yaml` (`context.policies`) and applied by the gateway.
`/anypoint/` runs a live test of each one against the deployed networks and stores the result in the run
history; the checkpoint list cites those results and tags them ANYPOINT.

| Penn Medicine checkpoint | Anypoint policy | Where | Probe |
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
  behaviors Penn Medicine asks for; they are not evidence of what the product does. What Anypoint itself enforces is
  listed under "What Anypoint enforces".

## AI Registry and Gateway demo: Scenario 2 (API gateway lane, on Anypoint)

Scenario 2 of `DemoScripts-AIRegistryAndGatewayv.02.pdf`: a scheduled agent, `followup-agent`, calling the system
of record's FHIR API through **Anypoint Flex Gateway**. Scenario 1 (AI gateway lane) is not built yet. The
presenter's script, with setup and troubleshooting, is `docs/demo-script-ai-gateway-scenario-2.md`.

```bash
python manage.py migrate
python manage.py seed_demo --api-lane-only        # adds followup-agent and visit history; keeps existing run history
python mcp_server.py                              # tools server; the gateway forwards to it through the ngrok tunnel
python scripts/anypoint_api_gateway.py setup      # signs in to Anypoint: API instance, policies, SLA tier, application, contract
python manage.py runserver                        # then open http://127.0.0.1:8000/gateway/deck/
python manage.py gateway_check --cohort 20        # the agent's calls against the real gateway, printed
```

What Anypoint holds and enforces (created by `demo/apigw_setup.py`, safe to run again):

| In Anypoint | What it is here |
|---|---|
| Exchange asset and API instance `pennmed-sor-fhir-api` on gateway `agent-shared-network-gw`, base path `/sor-fhir-api` | The system-of-record API as agents reach it |
| Client application `pennmed-followup-agent` | The agent's registry record (owner, risk tier, lifecycle, cost center in its description) |
| Contract on SLA tier `followup-low` (default 20 requests per 10 s) | The grant and its quota. Revoking the contract is Penn Medicine's live change. |
| Client ID Enforcement | Unregistered or revoked callers get 401, on the token path as well |
| SLA-based rate limiting | 429 with `x-ratelimit-reset` when the tier is used up |
| JWT Validation, twice | Every FHIR call needs a valid RS256 token for this API; write methods need `fhir_write = true` in it |
| Header Injection | Adds the system of record's key. Agents never hold it. |
| Message Logging | One line per request in the instance's Message Log |

What runs in this repo:

- `demo/apilane.py`: what sits behind the gateway. The token issuer (`/sor/oauth/token`, RFC 8693 exchange of the
  agent's workload identity for a 120-second token) and the FHIR API (`/sor/fhir/...`). Both refuse a request
  without the key the gateway adds. Served by `mcp_server.py`, which is what the tunnel exposes. Nothing here
  decides whether an agent may call.
- `demo/followup.py`: the agent, an HTTPS client of the gateway. Caches its token; on 429 waits until the window
  resets and retries; on a refusal asks once for a new token and halts if that is refused too. It records every
  call and what Anypoint answered. `python manage.py run_followup <run id>` is the process the console starts.
- `demo/gw_metrics.py`: checkpoints, targets, latency, volume and the chargeback export, from those records and
  from the records written behind the gateway.
- Pages under `/gateway/`: deck, checkpoints, registry (read back from Anypoint), console, audit, cost.
- Tests use `demo/tests/fake_flex.py` (the same policies, answering as the Flex Gateway documentation describes)
  and a faked Anypoint API; they never reach the real org.

Stand-ins: the system of record and the token issuer (this laptop, behind the gateway), the agent's schedule
(fired from the console), and the chargeback rate. Latency is measured from the caller, so it includes the
network legs to CloudHub and back through the tunnel; Anypoint Monitoring has the gateway's own figure.

## Hosted demo (no laptop backend, no tunnel)

The pages and the tools server can run on one small AWS host with fixed HTTPS names, so the presenting laptop
needs only a browser and the Anypoint gateway calls a stable address in place of an ngrok tunnel.

| | |
|---|---|
| Pages | `https://agentdemo.<zone>`, behind one shared password (`DEMO_HOST_USER` / `DEMO_HOST_PASSWORD` in `.env`) |
| Tools server and stand-in system of record | `https://agentdemo-tools.<zone>`. No password: every path checks a token or the key the gateway adds. |
| Infrastructure | `terraform/modules/demo_host`, `terraform/envs/dev`: EC2 (us-east-2, next to the gateway), Elastic IP, two Route 53 records, instance role. State in S3 with a DynamoDB lock. |
| On the host | Caddy (certificates, password), `pennmed-web` and `pennmed-tools` systemd units, SQLite. Files in `deploy/`. |
| Configuration | Parameter Store SecureStrings under `/pennmed-demo/dev`, written by the deploy script from the local git-ignored files and read by the host's role. Only the Anypoint sign-in and the model endpoint are taken from `env.txt`. |

```bash
cd terraform/envs/dev
terraform init -backend-config="bucket=pennmed-demo-tfstate-<account>" -backend-config="dynamodb_table=pennmed-demo-tflock"
terraform apply            # dev.auto.tfvars (git-ignored): ssh_public_key, ssh_cidr, zone_name
cd ../../.. && scripts/deploy-host.sh --with-db     # code, configuration, and a copy of the local database
scripts/deploy-host.sh                              # later: code and configuration only; the host's run history is kept
```

Point Anypoint at the host once (these sign in to Anypoint), then push the updated `.env`:

```bash
scripts/deploy-network.sh patient-front-door https://agentdemo-tools.<zone>
scripts/deploy-network.sh nightly-outreach   https://agentdemo-tools.<zone>      # after the gateway is back from STARTING
python scripts/anypoint_api_gateway.py setup https://agentdemo-tools.<zone>
scripts/deploy-host.sh
```

Management commands on the host: `ssh ubuntu@<ip>`, then
`sudo -u pennmed sh -c "cd /opt/pennmed/app && .venv/bin/python manage.py seed_demo"`.
The pages run under Django's development server with `DEBUG` on, behind the password: a demo host, not a
production deployment. `ssh_cidr` is the one address allowed to SSH; re-apply if the deploying machine moves.
`terraform destroy` removes everything except the state bucket, the lock table and the parameters.

## The whole session: one deck and one script

| Page | What it is |
|---|---|
| `/session/` | The one deck for the whole session. After the opening slides, every feature Penn Medicine asked to see is three slides: tell them what they are about to see, show it (the live page is embedded in the slide), tell them what they saw and why it matters, with the checkpoints it proved ticking from run history. 34 features, defined in `demo/features.py`. N shows presenter notes, `]` jumps to the next feature. |
| `/session/script/` | The presenter's script, rendered from `docs/demo-script-full-session.md`. Its feature sections are generated from `demo/features.py` by `manage.py write_session_script`; a test fails if the file is out of date. |
| `/session/prep/` | Pre-flight: reachability checks against the real gateway, and a clean-slate reset (`seed_demo`, then `load_frontdoor --n 30`) that can be started from the browser. |

Three scenarios tick from run history. The AI gateway scenario runs in another environment, so its 13 lines are
marked by the presenter on the deck and labelled as such (`demo/session.py`; marks are kept in
`exports/session-marks.json`). `/deck/?at=<slide key>` and `/gateway/deck/?at=<slide key>` open a live deck at a
named slide.

## Demo scripts and the narrated video

`docs/demo-scripts.md` lists the four use cases in Penn Medicine's two scripts, the presenter's script for each (one is a
placeholder for the scenario being built elsewhere), and how the narrated walk-through MP4 is recorded and built
(`scripts/record_video.py`, `scripts/build_video.py`, narration in `scripts/video_narration.json`).

## Tests

```bash
python -m pytest -q && ruff check .
```

Each test in `demo/tests/` is named for the checkpoint it covers.
