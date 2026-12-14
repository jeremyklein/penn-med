"""The solution architecture of each scenario, as the session deck draws it: one diagram per scenario.

Each reads left to right like the "What is running" slide: who starts the work, what orchestrates it, the gateway
instances the calls pass (with their policies in the order the gateway runs them), and what sits behind the gateway.
The registry is across the top; the numbered path underneath is the order things happen in. `standin` says plainly
what in the picture is not the product.
"""

ARCHITECTURE = {
    "rg1": {
        "title": "A clinician's request, through two agents, a tool and a model",
        "registry": "intake-agent and summary-agent are Exchange assets with A2A Agent Cards. Each model proxy, tool and agent is an API instance; access to it is a contract.",
        "starts": [("Clinician 1", "signs in with Penn Medicine's identity provider"), ("Clinician 2", "same question, same patient"), ("An unregistered agent", "calls summary-agent")],
        "work": {"name": "intake-agent", "kind": "the clinician's assistant", "lines": ["Acts for the clinician: the token carries the person and the agent", "Hands summarization to summary-agent over A2A, through the gateway"]},
        "lanes": [
            {"name": "Agent and tool instances", "what": "A2A and MCP", "policies": ["On-behalf-of token exchange", "Authorization checked at each hop", "MCP tool access control", "Unregistered caller refused"]},
            {"name": "Model proxies", "what": "pennmed-phi-router · pennmed-task-router · pennmed-model-proxy", "policies": ["JWT Validation", "Semantic routing: PHI or not, routine or complex", "Model wallet: a budget for each cost center"]},
        ],
        "behind": [("summary-agent", "the specialist agent, A2A"), ("Patient record tool", "MCP, reads the record"), ("PHI-approved model", "BAA-covered endpoint, caching off"), ("General models", "small for routine, large for complex"), ("Approver", "the proposed write waits in Teams")],
        "flow": ["Clinician asks", "Token exchanged: person and agent", "Tool reads the record", "Model call routed by content", "A2A hop to summary-agent", "Write held for approval"],
        "evidence": "One correlation identifier across both agents. Audit events carry the person and the agent. Cost rolls up to the clinician and CC-1001 or RF-2001.",
        "standin": "Most of this scenario is shown from its own environment. The model proxies run in this tenant; both of their routes reach one workshop Azure OpenAI account.",
    },
    "rg2": {
        "title": "An agent on its own authority, reaching the system of record",
        "registry": "followup-agent is a client application with a contract on the FHIR API instance: owner, risk tier, SLA tier (its quota). Revoking the contract is the live change.",
        "starts": [("A schedule", "no person behind the run"), ("An unregistered copy", "same code, no contract")],
        "work": {"name": "followup-agent", "kind": "scheduled agent", "lines": ["Presents its client credentials; holds no system-of-record keys", "Receives a 120-second token scoped to Patient and Appointment read"]},
        "lanes": [
            {"name": "pennmed-sor-fhir-api", "what": "API gateway lane · policies in the order they run", "policies": ["1  Message Logging", "2  Client ID Enforcement: an approved contract, or 401", "3  SLA-based rate limiting: the tier's quota, or 429", "4  JWT Validation: the scoped token; a write needs the write claim", "5  Header Injection: the system of record's key, added at the gateway"]},
        ],
        "behind": [("Token issuer", "short-lived scoped tokens, issued through the gateway"), ("System of record", "FHIR API: Patient, Appointment"), ("Going around the gateway", "the same token direct to the API: 401")],
        "flow": ["Schedule fires", "Agent identifies itself", "Contract and quota checked", "Scoped token validated", "Key injected, call forwarded", "Throttled calls back off"],
        "evidence": "Every call recorded with the agent, its contract and tier, and the API operation. Anypoint's own request counts per minute. Revocation timed from API Manager's confirmation to the first refusal.",
        "standin": "The system of record is a synthetic FHIR API with a simulated response time. The token issuer is a demo issuer; at Penn Medicine it is Penn Medicine's identity provider.",
    },
    "or1": {
        "title": "A patient's message, triaged, then booked or handed to a person",
        "registry": "The broker, its agents, the tools server and the model connection are Exchange assets and API instances. The workflow is code in Git; endpoints are configuration.",
        "starts": [("A patient", "signed in as the test patient"), ("An unregistered agent", "tries to run inside the workflow")],
        "work": {"name": "patient_front_door", "kind": "Agent Network broker, run in Anypoint", "lines": ["Triage step classifies urgency", "scheduling-agent searches appointments and books", "A red flag skips booking and hands off"]},
        "lanes": [
            {"name": "Broker and agents", "what": "A2A instances", "policies": ["Client ID Enforcement", "User context propagation: the patient is carried", "Tracing: one trace id for every step"]},
            {"name": "pennmed_tools", "what": "MCP instance", "policies": ["MCP access control: only the tools in the grant", "Credential injection, on behalf of the patient"]},
            {"name": "azure_openai", "what": "model connection", "policies": ["Prompt guard", "LLM token rate limit"]},
        ],
        "behind": [("Model", "Azure OpenAI"), ("Tools server", "get_patient, search and book appointments"), ("System of record", "FHIR API, synthetic"), ("Representative", "hand-off with message, triage result, options and choice")],
        "flow": ["Patient writes in", "Triage classifies", "Search appointments", "Patient chooses", "Book, or hand off", "Trace and latency recorded"],
        "evidence": "One trace connects every step. End-to-end latency with p50, p95 and p99, and the orchestration's share shown separately from the model's and the tools'.",
        "standin": "The patient portal and the representative's Teams queue are this demo app. The identity provider is a demo issuer the gateway exchanges tokens with.",
    },
    "or2": {
        "title": "A nightly run with no person behind it",
        "registry": "outreach-agent runs under its own client application and a narrow grant: its model connection and two tools. Revoking that contract mid-run is the live change.",
        "starts": [("A schedule", "starts the run under the agent's identity"), ("Batch runner", "workers claim records; a stopped worker's are reclaimed"), ("A planted instruction", "in one patient record")],
        "work": {"name": "outreach_agent", "kind": "Agent Network broker, run in Anypoint", "lines": ["Applies the rules to each patient in the cohort", "Drafts outreach; clinical exceptions go to two-person review", "Called once per patient by the batch runner's workers"]},
        "lanes": [
            {"name": "outreach_agent", "what": "A2A instance", "policies": ["Client ID Enforcement: revoked, the next record is refused", "Tracing"]},
            {"name": "outreach_llm", "what": "model connection", "policies": ["Prompt guard: the planted instruction is blocked", "LLM token rate limit: the run's budget"]},
            {"name": "outreach_tools", "what": "MCP instance", "policies": ["MCP access control: send_email is outside the grant", "Credential injection"]},
        ],
        "behind": [("Model", "Azure OpenAI"), ("Tools server", "read the record, write the draft"), ("Communication record", "synthetic; nothing is sent"), ("Two reviewers", "decision and what each saw, kept")],
        "flow": ["Schedule fires", "Workers take records", "Rules, then a draft", "Exceptions to review", "Result written once", "Budget and run history"],
        "evidence": "Every model and tool call under the agent's own identity. One write per patient after a worker stops. Reviewers, decisions and what they saw in the run history.",
        "standin": "The batch runner (workers, stop and resume) and the two-person review queue are this demo app, not MuleSoft runtime. Outreach is drafted to a record; nothing is sent.",
    },
}


def narration(key: str) -> str:
    """What the film says over a scenario's architecture slide, from the same facts the slide draws."""
    a = ARCHITECTURE[key]
    count = {1: "one instance applies", 2: "two kinds of instance apply", 3: "three instances apply"}[len(a["lanes"])]
    policies = sum(len(lane["policies"]) for lane in a["lanes"])
    return (f"The solution architecture for this scenario. {a['registry']} Work starts on the left, {a['work']['name']} does the work, and every call it makes passes the gateway, "
            f"where {count} the {policies} policies listed here. {a['standin']}").replace("_", " ")
