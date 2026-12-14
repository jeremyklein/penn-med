# Demo script: AI Registry and Gateway, Scenario 1 (placeholder)

**AI gateway: a clinician assistant with a specialist agent.**
Source: `DemoScripts-AIRegistryAndGatewayv.02.pdf`, steps 6 to 13, the Scenario 1 checkpoints, the live change, and
the model lines of the cost close-out.

> **Not built in this repo yet. Someone else is building it.** This page holds the slot so the set of scripts and
> the video have a place for it. Replace everything below the line with the run of show when the build lands.
>
> Owner: _to be filled in_ · Expected: _to be filled in_ · Where the build lives: _to be filled in_

---

## What Penn Medicine asked to see

Purpose: a person-initiated request moving through models, an AI tool and a second agent, with the person carried
and checked at every step.

| Step | From Penn Medicine's script |
|---|---|
| 6 | Registry records and A2A Agent Cards for `intake-agent` and `summary-agent`: owner, risk tier, lifecycle, grant |
| 7 | Clinician 1 signs in and asks the assistant about test patient A's recent results |
| 8 | `intake-agent` reads the patient's records through a tool and calls a model. The call is PHI-flagged. |
| 9 | `intake-agent` passes summarization to `summary-agent` over A2A through the gateway; `summary-agent` calls a model |
| 10 | One routine question goes to the small model; one complex question escalates to the large model |
| 11 | The assistant proposes a write, for example a draft note |
| 12 | Clinician 2 asks the same question about the same patient |
| 13 | An unregistered third agent calls `summary-agent` |

**Live change:** Penn Medicine revokes `summary-agent`'s grant. The next call is refused within 60 seconds, no new
credential is issued, and the measured time is shared.

## Checkpoints this script has to cover

- The person and the agent appear on every audit event, with no tags added by developers.
- Token exchange carries the person across the A2A hop; no shared service account.
- Authorization is checked at each hop.
- The PHI-flagged call goes only to the BAA-covered endpoint, with caching off.
- The escalation from the small to the large model is recorded with a reason.
- The proposed write is held for approval in Teams or ServiceNow, and the decision is recorded.
- Clinician 2 is refused, and we say whether the data system or the gateway policy enforces it.
- The unregistered agent's call is refused and recorded.
- One correlation identifier links the audit records of both agents.
- `summary-agent`'s cost rolls up to `intake-agent`'s run, attributed to Clinician 1 and CC-1001; repeated with RF-2001.
- With a low run budget the run stops and an alert fires; an administrator override is audited.
- AI gateway-added latency at p50 and p95, against a p95 target of 500 ms.

## What Scenario 2 is waiting on from this build

These are open in `docs/demo-script-ai-gateway-scenario-2.md` until Scenario 1 exists:

1. **One fleet view.** The Scenario 2 checkpoint "API gateway records join the Scenario 1 AI gateway records"
   stays unticked. Scenario 1 runs need to land in the same run history (`/runs/`) with W3C trace ids.
2. **Cost close-out.** Five of the seven close-out lines are model lines: tokens in, out and cached per call;
   totals by agent, person, cost center or research fund, model, provider and run; reconciliation to the
   provider's usage report; savings from small-model routing and caching.
3. **MCP tool access.** The Scenario 2 deck tells Penn Medicine that MCP tools are served through the AI gateway lane and
   shown in Scenario 1.
4. **Same registry and gateway.** Scenario 2 says both lanes check the same kind of contract on the same Flex
   Gateway (`agent-shared-network-gw`). Scenario 1 should register its agents the same way, or the "Two lanes,
   one registry" slide needs rewording.

## To fill in when it is built

- What Penn Medicine will see, in one paragraph
- What runs where
- One-time setup and the two-minutes-before check
- Run of show, slide by slide
- Checkpoints and where each is shown
- If something goes wrong
- Records to send Penn Medicine afterwards
- Narration for the video: add segments to `scripts/video_narration.json` in place of the `placeholder` segment
