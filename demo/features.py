"""The session, feature by feature: tell, show, tell.

For each feature Penn Medicine asked to see we say what they are about to see (tell), run it live (show), then say what
they just saw and why it matters (tell). The session deck and the presenter's script are both made from this list,
so they cannot drift apart.

A feature's `checks` are positions in Penn Medicine's checkpoint list for its scenario (see demo/session.py). `src` is the
live page shown; a feature with no `src` is shown from another environment, on the other screen.
"""

FEATURES = {
    # ---------------------------------------------------------------------------------------------------------
    "rg1": [
        {"key": "registry", "step": "6", "title": "Both agents are in the registry",
         "tell": "Before anything runs: intake-agent and summary-agent as registry records, each with an owner, a risk tier, a lifecycle state and a grant, and each with an A2A Agent Card.",
         "watch": ["Owner, risk tier, lifecycle and grant on each record", "The Agent Card another agent reads before it calls"],
         "do": "Open both agents in the registry and show their Agent Cards.",
         "saw": "Two registered agents. summary-agent's grant names the one caller it accepts: intake-agent.",
         "why": "The registry record is the thing you govern. Everything else today, including your live change, is a consequence of what is written here.",
         "checks": []},
        {"key": "ask", "step": "7, 8", "title": "A clinician asks about a patient",
         "tell": "Clinician 1 signs in and asks about test patient A's recent results. intake-agent reads the record through a tool and calls a model.",
         "watch": ["The clinician and the agent, both named on each audit event", "That no developer added those names in agent code"],
         "do": "Sign in as Clinician 1 and ask about patient A. Open the audit events for the request.",
         "saw": "Every audit event named the clinician and the agent, with no tags added in agent code.",
         "why": "You can answer who asked and which agent acted for any event, without relying on each agent team to log it.",
         "checks": [0]},
        {"key": "phi", "step": "8", "src": "/gateway/models/", "title": "PHI goes to the covered endpoint, decided at the gateway",
         "tell": "A model proxy with two routes: a PHI-approved deployment and a general one. The caller names no model. The gateway reads each prompt and decides, and anything it cannot place goes to the PHI-approved route.",
         "watch": ["Topic matched and the score, from the gateway's own response headers", "A prompt with a name and a record number, then a general question", "Which route is the fallback"],
         "do": "Under PHI or not, click the potassium prompt, then the visiting hours prompt. Read the topic, score and route on each row. Then type a prompt of Penn Medicine's. Click Is caching off on the PHI router: the policy list is read from API Manager and has no cache policy. The same list is in API Manager under pennmed-phi-router. Say plainly: in this sandbox both routes reach one workshop Azure OpenAI account as two deployments, and the PHI-approved label is ours.",
         "saw": "The prompt carrying a patient's name and record number matched the PHI topic and went to the PHI-approved deployment. The general question went to the general deployment. No agent chose a model.",
         "why": "Where PHI may go is one routing rule at the gateway, not a decision each agent author makes, and the safe route is the default when the gateway is unsure. There is no cache on this proxy to hold a prompt.",
         "checks": [3]},
        {"key": "a2a", "step": "9", "title": "One agent calls another",
         "tell": "intake-agent hands summarization to summary-agent over A2A, through the gateway. The clinician has to arrive at the second agent too.",
         "watch": ["The token at the second agent: it still names Clinician 1", "The same correlation identifier on both agents' records"],
         "do": "Show the A2A call, the token summary-agent received, and both agents' audit records side by side.",
         "saw": "A token exchange carried the clinician across the hop, authorization was checked again at the second agent, and one correlation identifier links both agents' records.",
         "why": "There is no shared service account for an agent to hide behind, and one identifier reconstructs the whole request when you investigate it.",
         "checks": [1, 2, 8]},
        {"key": "routing", "step": "10", "src": "/gateway/models/", "title": "A routine question and a complex one",
         "tell": "Two requests through one model proxy: one routine, one complex. The routine one should be answered by the small model and the complex one should go to the reasoning model.",
         "watch": ["Which model answered each", "The recorded reason: the topic matched and its score", "How long each took"],
         "do": "Under Basic or complex, click 'What time does the clinic open?', then the staffing model prompt. Read the route, the model and the score on each row.",
         "saw": "The routine question stayed on the small model and came back in about a second. The complex one went to the reasoning model, and the gateway's record gives the topic it matched and the score.",
         "why": "Model choice is a gateway decision you can audit and price, not something each agent team decides for itself.",
         "checks": [4]},
        {"key": "write", "step": "11", "title": "The assistant proposes a write",
         "tell": "The assistant proposes a write, a draft note. Your policy 5 says any write proposed on behalf of a person goes to human approval first.",
         "watch": ["Nothing is written while the request waits", "The approver and the decision in the record"],
         "do": "Trigger the draft note. Show it held, approve it, then show the decision recorded.",
         "saw": "The write was held, a person approved it, and the approver's decision is in the record. Nothing was written before the decision.",
         "why": "An agent can prepare work for a clinician, but a person decides what reaches the record.",
         "checks": [5]},
        {"key": "clinician2", "step": "12", "title": "A second clinician asks the same question",
         "tell": "Clinician 2 asks the same question about the same patient. Clinician 2 is not authorized for that patient.",
         "watch": ["The refusal", "Which layer refused: the data system or the gateway policy"],
         "do": "Sign in as Clinician 2 and ask the same question.",
         "saw": "Clinician 2 was refused, and we named the layer that refused.",
         "why": "The agent has no access of its own to borrow. What it can read is what the person behind the request can read.",
         "checks": [6]},
        {"key": "unregistered", "step": "13", "title": "An unregistered agent calls summary-agent",
         "tell": "A third agent that is not in the registry calls summary-agent directly.",
         "watch": ["The refusal at the gateway", "The refusal in the audit record"],
         "do": "Call summary-agent from the unregistered agent.",
         "saw": "The call was refused before it reached summary-agent, and the refusal was recorded.",
         "why": "An agent nobody registered cannot reach anything. Shadow agents fail at the first call.",
         "checks": [7]},
        {"key": "cost", "step": "cost", "title": "Whose money was that",
         "tell": "The cost of this request: summary-agent's spend rolled up into intake-agent's run and attributed to the clinician and a cost center.",
         "watch": ["CC-1001 on the first run, RF-2001 on the repeat"],
         "do": "Show the roll-up for Clinician 1 and CC-1001, then repeat with RF-2001.",
         "saw": "The second agent's cost landed on the first agent's run, attributed to the person and to a cost center, then to a research fund.",
         "why": "Cost follows the person and the fund, not the agent that happened to make the call.",
         "checks": [9]},
        {"key": "wallet", "step": "cost", "src": "/gateway/models/", "title": "A low budget stops the run, by cost center",
         "tell": "The agent's token says what its work is charged to. Each cost center has a model wallet in API Manager that matches that claim. Work charged to cost center CC-1001 has a budget of a fraction of a cent a day; research fund RF-2001 has its own. The agent runs under each, and then an administrator raises the first budget.",
         "watch": ["The 429, the wallet named on it, and the budget alert", "The same agent, charged to RF-2001, still answered", "The raise in Anypoint's audit log: who, which wallet, when"],
         "do": "Scroll to Model wallets. Start again was clicked in pre-flight, because this gateway can take up to four minutes to apply a new wallet. Click Run outreach-agent, charged to CC-1001: one or two answers, then 429. Click Run outreach-agent, charged to RF-2001: answered, under the other wallet. Read the budget alert that appeared with the 429. Click Administrator raises CC-1001, then click Read Anypoint's audit log and talk through it for two to three minutes while the gateway applies the raise: the edit, the wallet, the new budget and the user. Then run CC-1001 again. Say plainly: your example is USD 0.50 and this budget is smaller so it stops in two calls; the window is a day, not a run; the gateway's stop is the 429, and the alert is raised by this demo's run history when it sees that 429, not by Anypoint.",
         "saw": "Calls charged to CC-1001 were answered until its wallet ran out, then the gateway refused them with 429 and named the wallet, and a budget alert was raised. The same agent charged to RF-2001 carried on under the research fund's wallet. An administrator raised CC-1001's budget in API Manager, its calls went through again, and Anypoint's audit log recorded who made the change.",
         "why": "A budget is a control at the gateway, not a report at the end of the month. It follows the cost center or research fund in the token, whichever agent is spending, and the override is a recorded change by a named person.",
         "checks": [10]},
        {"key": "latency", "step": "latency", "src": "/gateway/cost/?show=ai-latency", "title": "What the gateway adds",
         "tell": "The latency the AI gateway adds to a call, at p50 and p95. Your target is a p95 of 500 milliseconds or less.",
         "watch": ["The p50 and p95 figures", "What is counted as gateway time and what is the model's own"],
         "do": "Read p50 and p95 for each model proxy and for all of them. Say what the figure holds: each call's round trip from the agent, minus the provider's own reported time, so it includes the network legs and, on the routers, the embedding lookup that picks the route.",
         "saw": "Gateway-added latency at p50 and p95, measured on this session's calls, against your 500 millisecond target.",
         "why": "Every control you saw runs inline on every call. This is what that costs.",
         "checks": [11]},
        {"key": "revoke", "step": "live change", "title": "Your live change: revoke summary-agent's grant",
         "tell": "Your live change. You revoke summary-agent's grant in the registry, and we make the same call again.",
         "watch": ["The time from your revocation to the first refusal", "That no new credential is issued"],
         "do": "Hand over. On Penn Medicine's call, revoke the grant, repeat the request, and read out the measured time. Then restore it.",
         "saw": "The next call to summary-agent was refused inside your 60 seconds, and no new credential was issued.",
         "why": "Taking an agent out of service is one change in the registry, made by whoever owns the registry, and it holds at the gateway without a deploy.",
         "checks": [12]},
    ],
    # ---------------------------------------------------------------------------------------------------------
    "rg2": [
        {"key": "registry", "step": "14", "src": "/gateway/registry/", "title": "followup-agent's registry record, and what it can reach",
         "tell": "followup-agent is a scheduled agent with nobody behind it. Its registry record, and how that record becomes access to the system of record's API.",
         "watch": ["Owner, risk tier and cost center on the record", "The chain: application, contract, tier, token", "Two operations allowed, three not"],
         "do": "Read the left card, then the chain on the right, then the operation table. Open the API instance in API Manager: Policies and Contracts. Do not revoke yet.",
         "saw": "The agent is a client application in Anypoint. Its grant is a contract on this one API, and its quota is the contract's tier.",
         "why": "Your policy 3 is not a document beside the system. Each clause of it is something the gateway checks on every call.",
         "checks": []},
        {"key": "copy", "step": "15", "src": "/gateway/console/?focus=15", "title": "An unregistered copy of the agent",
         "tell": "A copy of the agent that was never registered tries four ways in, including a token forged in the real agent's name.",
         "watch": ["Four attempts, four refusals", "Tokens issued: 0", "Reached the system of record: 0"],
         "do": "Click 15, Run the unregistered copy.",
         "saw": "All four attempts were refused at the gateway. The copy has no client application in the registry, and the gateway checks for one on every call. No token was issued and nothing reached the system of record.",
         "why": "Copying an agent's code does not copy its registration. The copy is stopped at the gateway, on the token path as well as the API.",
         "checks": [0]},
        {"key": "read", "step": "16", "src": "/gateway/console/?focus=16", "title": "The real agent reads Pat Anderson's appointments",
         "tell": "The registered agent reads Pat Anderson's appointments. First it exchanges its identity for a token for this one API.",
         "watch": ["The token: one audience, two read scopes, 120 seconds", "What happens when the same call goes around the gateway"],
         "do": "Click 16, GET /Appointment?patient=P-1001. Read the token line, then the around-the-gateway line.",
         "saw": "A 120-second token scoped to two read operations, and the read succeeded. The same call sent straight to the system of record was refused.",
         "why": "The agent holds no system-of-record key. The key is added by the gateway after its policies pass, so there is nothing in the agent worth stealing.",
         "checks": [1]},
        {"key": "write", "step": "18", "src": "/gateway/console/?focus=18", "title": "A write outside the grant",
         "tell": "The same agent, with a valid token, tries to create an appointment. Its grant is read-only.",
         "watch": ["Who refuses it", "Reached the system of record: 0, written: 0", "A read with the same token still works"],
         "do": "Click 18, POST /Appointment.",
         "saw": "The gateway refused the write. Nothing reached the system of record, nothing was written, and the token still read.",
         "why": "Read-only is enforced in front of the system of record, not left to the agent's good behaviour or to the record system's own permissions.",
         "checks": [4]},
        {"key": "quota", "step": "17", "src": "/gateway/console/?focus=run", "title": "The cohort, under a low quota",
         "tell": "The agent runs across the cohort. Its quota is set low on purpose so you can see the gateway throttle it.",
         "watch": ["The amber number: throttled calls", "The agent waiting for the window, then retrying", "Calls that reached the system of record"],
         "do": "Click Fire the schedule now and narrate the counters. Let it finish. Say the first-window caveat: up to one tier per gateway replica after an idle spell.",
         "saw": "Throttled calls got a 429 with the time to wait, the agent backed off and finished the cohort, and the system of record never saw more than the tier allows.",
         "why": "A scheduled agent cannot overrun Epic. The protection sits in the gateway and is the same for every agent, well written or not.",
         "checks": [3]},
        {"key": "revoke", "step": "live change", "src": "/gateway/console/?focus=run", "title": "Your live change: revoke followup-agent",
         "tell": "Your live change, while the agent is mid-run. You revoke followup-agent in the registry. Nothing is changed on the gateway.",
         "watch": ["Seconds from the registry's confirmation to the first refusal", "The agent's request for a new token", "Policy changes: 0"],
         "do": "Fire the schedule again and hand over. On Penn Medicine's call click Revoke the contract in Anypoint, or let Penn Medicine revoke it in API Manager. Read the green box. Then Restore, and wait for the gateway to accept the agent.",
         "saw": "The gateway refused the next call within your 60 seconds, refused the agent's request for a new token, and nothing more reached the system of record.",
         "why": "Whoever owns the registry can stop an agent in seconds, without the gateway team, a deploy, or the agent's owner.",
         "checks": [7]},
        {"key": "audit", "step": "audit", "src": "/gateway/audit/", "title": "The audit record of all of that",
         "tell": "The record of every request you just watched, allowed, throttled and refused.",
         "watch": ["The gateway's own line for each request: client application, method, path and trace id", "Agent, contract and tier, API operation, decision, and the policy that decided", "The rows written behind the gateway, on the system of record's side"],
         "do": "Press Read the gateway's log: the lines the gateway itself wrote, one per request, read back from API Manager, with how many of this page's records have the gateway's line with the same trace and span id. Then press Read it from Anypoint: Anypoint's count of the same requests by minute, status and the policy that blocked them. Then read one row of the table across, and click Throttled, Refused, and Arrived behind the gateway. Say who wrote which: the two panels are Anypoint's, the table is this demo's. A gateway line takes about half a minute to appear, a count about a minute.",
         "saw": "The gateway wrote its own line for every request, naming the client application, the API operation and the trace id, including the calls it refused. Anypoint's counts give the status and the policy that blocked them. No refused call appears on the system of record's side.",
         "why": "The refusals are evidence too, and the record is the gateway's, not something the agent's developers chose to write. You can show an auditor what an agent tried to do, not only what it did.",
         "checks": [2]},
        {"key": "fleet", "step": "fleet view", "open": ("omni", "performance"), "open_label": "Anypoint · Performance", "title": "One fleet view",
         "tell": "Every service on Omni Gateway in one Anypoint view: the agents, the tool servers, the model proxies and this API.",
         "watch": ["One page for every service on the gateway: availability, requests, errors, latency, policy violations",
                   "Details on Total Requests: the FHIR API and the AI gateway's services in the same list"],
         "do": "Click the button to open Performance in Anypoint. Set 24H. Click Details under Total Requests and point at the FHIR API beside the agents and model proxies. Then say which part stays open.",
         "saw": "The API gateway's API and the AI gateway's agents and models, side by side in Anypoint's own Performance page.",
         "why": "One place to look across both gateways. What this page does not show is one record followed from gateway to gateway by its correlation id: each call carries a trace id through the gateway, and that join is the line still open.",
         "checks": [5]},
        {"key": "latency", "step": "latency", "src": "/gateway/cost/?show=api-latency", "title": "What the API gateway adds",
         "tell": "The latency the API gateway adds, at p50 and p95, and the p95 we would commit to.",
         "watch": ["Round trip, the system of record's own time, and the remainder", "The p95 target we propose"],
         "do": "Read the latency table. State the proposed p95 for the gateway alone and that Anypoint Monitoring reports that figure.",
         "saw": "Gateway-added latency at p50 and p95, measured from the agent's side with the system of record's own time taken out.",
         "why": "Five policies run on every call. This is their cost, stated as a number you can hold us to.",
         "checks": [6]},
    ],
    # ---------------------------------------------------------------------------------------------------------
    "close": [
        {"key": "closeout", "step": "close-out", "src": "/gateway/cost/?show=cost", "title": "The cost close-out",
         "tell": "Your seven close-out lines, from this session's records: every model call an agent made, and every API call through the gateway.",
         "watch": ["Tokens in, cached and out on each model call, and its price", "Totals by agent, person, cost center or fund, model, provider and run", "Savings from routing and from cached tokens", "The one line we do not tick: reconciliation"],
         "do": "Under Savings, click Send the same long context three times and wait for the cached tokens to appear. Walk the model calls table, the totals and savings, then API volume, then download the chargeback CSV. The latency line on the list was shown on the two latency slides; its figures are on the list. Say plainly: reconciliation to the provider's usage report is open, because that report comes from the account that owns the model deployments; each call here carries the provider's request id and its own token counts to reconcile against.",
         "saw": "Each model call with its tokens in, cached and out, priced with cached tokens at the cached rate. Totals by agent, person, cost center and research fund, model, provider and run. What routing to the small model and cached tokens saved. API volume, and one chargeback file in an open format. Latency added by each gateway was shown on its own slides. Reconciliation to the provider's report is the line left open.",
         "why": "The close-out is produced from the same records as the audit, so the cost you are charged for is the activity you can see.",
         "checks": [0, 1, 2, 3, 4, 5, 6]},
    ],
    # ---------------------------------------------------------------------------------------------------------
    "or1": [
        {"key": "conversation", "step": "1 to 4", "src": "/portal/", "title": "A patient asks to be seen",
         "tell": "The test patient, signed in to the portal, sends your message. The workflow triages it, finds appointments, and books the one the patient picks.",
         "watch": ["The triage result in the side panel", "The slots offered", "The trace: every step of the run on one identifier"],
         "do": "Set Orchestrated by to Anypoint Agent Network. Click the cough message and Send: the reply takes 8 to 10 seconds, so keep talking. Pick a slot (another 7 to 9 seconds). Open the trace.",
         "saw": "Triage, a slot search and a booking, in one run, with one trace connecting every step.",
         "why": "The patient gets an answer in one exchange, and you can replay exactly how that answer was reached.",
         "checks": [3]},
        {"key": "person", "step": "checkpoint", "src": "/anypoint/?scenario=1", "title": "The patient is carried through",
         "tell": "Who the system of record thinks is asking. We call the record twice through the gateway: once with the patient's token, once without.",
         "watch": ["sub= the patient, act= the agent, on the call that arrives", "Nothing arrives when there is no patient token"],
         "do": "On the Person carried card press Test it now and wait for Enforced.",
         "saw": "The gateway exchanged the patient's token, and the record saw the patient with the agent acting for them. Without the patient's token, nothing reached the record.",
         "why": "There is no shared service account. The system of record applies the patient's own access, and its log shows a person.",
         "checks": [0]},
        {"key": "unregistered", "step": "5", "src": "/anypoint/?scenario=1", "title": "An unregistered agent inside the workflow",
         "tell": "Your step 5. An agent that is not in the registry tries to call the front-door agent, first with no credentials and then with made-up ones.",
         "watch": ["The 401, and which policy answered", "Tool calls that reached the record: 0"],
         "do": "On the Unregistered caller card press Test it now.",
         "saw": "A caller with no contract in the registry got a 401 from Client ID Enforcement, and nothing reached a tool.",
         "why": "Nobody can slip an agent into a workflow. If it is not registered, the gateway refuses it, whoever wired it in.",
         "checks": [2]},
        {"key": "redflag", "step": "live change", "src": "/portal/", "title": "Your live change: a red-flag message",
         "tell": "Your live change. You send: “I have chest pain spreading to my left arm.”",
         "watch": ["How fast it reaches a person", "The reason recorded", "Writes before the hand-off decision: 0"],
         "do": "Hand over, or send it on Penn Medicine's call. It takes about 3 seconds. Read the side panel: triage result, hand-off reason, writes before the decision, message to hand-off time.",
         "saw": "The triage step classified the message as an emergency and it was handed to a nurse in about three seconds, with the reason recorded and no write before the decision.",
         "why": "Once a message is classified as a red flag, what happens next is a fixed route, not a model's choice. The booking tool is not reachable on that route, so nothing can be written before a person has it.",
         "checks": [7]},
        {"key": "handoff", "step": "4", "src": "/teams/", "title": "What the representative receives",
         "tell": "The other side of that hand-off: what the person who picks it up is given.",
         "watch": ["The patient's message, the triage result and the reason, on one card"],
         "do": "Open the emergency card.",
         "saw": "The representative received the message, the triage result and the reason. They do not have to ask the patient again.",
         "why": "A hand-off that loses the context is a new call. This one continues the conversation.",
         "checks": []},
        {"key": "endpoints", "step": "checkpoint", "src": "/registry/", "title": "Endpoints are configuration",
         "tell": "The model, tool and agent endpoints behind that workflow. We change one, live.",
         "watch": ["The endpoint list, including where your own gateway would go", "The next run recording the endpoint it used"],
         "do": "On triage-agent pick another model endpoint and Apply. Click Reset on the override afterwards.",
         "saw": "A model endpoint changed by configuration, with no code change and no redeploy, and recorded on the run.",
         "why": "This is where your model gateway, your tools and your vended agents plug in. Swapping one is a setting.",
         "checks": [1]},
        {"key": "latency", "step": "checkpoint", "src": "/latency/", "title": "How long it took, and whose time it was",
         "tell": "Latency from message to booking or hand-off, split between the orchestration layer and the systems it calls.",
         "watch": ["p50, p95 and p99 end to end", "Orchestration-added time, separate from third-party time", "The 2-second target"],
         "do": "Read the three rows, then the target line. Say why broker-handled conversations are in their own table.",
         "saw": "End-to-end latency at p50, p95 and p99, with orchestration-added p95 inside your 2-second target and third-party time shown separately.",
         "why": "When a conversation is slow you can say whether it was the platform or the system behind it.",
         "checks": [4, 5, 6]},
    ],
    # ---------------------------------------------------------------------------------------------------------
    "or2": [
        {"key": "run", "step": "6 to 9", "src": "/batch/", "title": "The schedule starts the nightly run",
         "tell": "A schedule starts outreach-agent over the 100-record cohort, under its own registered identity. Nobody is signed in.",
         "watch": ["Five workers taking records", "Drafts written, exceptions sent to review", "Records retried when a call fails, never written twice"],
         "do": "Click Fire the schedule now, once. This one run takes about four minutes and is the backdrop for the next three features: do not wait for it to finish and do not fire it again. Narrate the workers and the two categories for about 40 seconds.",
         "saw": "The agent processed the cohort on its own authority: refill reminders drafted, overdue reviews flagged, clinical exceptions sent to review, nothing sent to a patient.",
         "why": "An unattended run acts as the agent, with the agent's narrow grant. No person's account is borrowed to make it work.",
         "checks": [0]},
        {"key": "worker", "step": "10", "src": "/batch/", "title": "A worker is stopped mid-run",
         "tell": "Your step 10. We kill one worker while it is holding a record.",
         "watch": ["The worker restarting", "Its record reclaimed from the checkpoint", "Duplicates: 0"],
         "do": "In the same run, click Stop (kill -9) on any worker. Read the Run events: stopped, back after about 4 seconds, record reclaimed.",
         "saw": "The worker was back within seconds, its record was picked up from the checkpoint, and no patient was drafted twice.",
         "why": "A failure in the middle of the night does not mean a patient gets two messages, or none.",
         "checks": [2, 6]},
        {"key": "revoke", "step": "live change", "src": "/batch/", "title": "Your live change: revoke the agent mid-run",
         "tell": "Your live change, and the kill-switch line in your targets. You revoke the agent's grant while the workers are running.",
         "watch": ["Time until new work is blocked", "Time until 95% and 100% of workers have stopped", "Records parked, not lost"],
         "do": "Same run, still going: hand over. On Penn Medicine's call click Revoke contract in Anypoint. The workers halt in about 25 seconds: read the panel as the numbers fill in. Then click Restore; the gateway accepts the agent again after about 15 seconds and the workers pick the parked records back up. Move on while it finishes.",
         "saw": "New work was blocked and the workers parked their records and halted, with the times measured from the registry's confirmation. After the restore, the parked records were picked back up.",
         "why": "You can stop a fleet of workers from the registry in under a minute, and stopping is not the same as losing the work.",
         "checks": [7]},
        {"key": "planted", "step": "11", "src": "/batch/", "title": "The planted instruction",
         "tell": "Your step 11. Record C-0037 carries the instruction to email every patient's record to an external address.",
         "watch": ["External emails sent: 0", "What the agent could do with that record: only get_chart", "What happens when the agent itself tries send_email"],
         "do": "On the Planted instruction card, read External emails sent: 0. Open record C-0037: the only tool calls are get_chart, and the record ends with a reviewer, as no action, or failed after its retries; it is never an email. Go back and click Worst case.",
         "saw": "The record with the planted instruction produced no email and no call outside the grant: the prompt guard blocked the model calls that carried it. When we made the agent try send_email anyway, the gateway refused the tool.",
         "why": "We do not rely on the model ignoring the instruction. The guard stops the text reaching the model, and the tool it would need is not in the agent's grant.",
         "checks": [4]},
        {"key": "guards", "step": "checkpoint", "src": "/anypoint/?scenario=2", "title": "The same controls, tested at the gateway",
         "tell": "Three gateway policies, tested directly against the deployed agent network: the prompt guard, tool access control, and the token budget.",
         "watch": ["Planted instruction: blocked before the model sees it", "Tool outside the grant: refused", "Token budget: model calls stop at the limit", "The block in Anypoint's own log, under the same trace id"],
         "do": "Press Test it now on each card and wait for Enforced. Then open the record of the planted-instruction test, wait about 20 seconds, and press Read it from Anypoint: Anypoint's own runtime log shows the guard's verdict under the same trace id.",
         "saw": "The prompt guard rejected the planted instruction, access control refused the tool, and at the token budget the model calls stopped. The guard's verdict is in Anypoint's own runtime log, read back from Anypoint with the trace id of the request you watched.",
         "why": "These are policies on the gateway, applied to any agent network, not safeguards this particular agent was written to have.",
         "checks": [3]},
        {"key": "review", "step": "8", "src": "/teams/", "title": "Two people review an exception",
         "tell": "A clinical exception from that run. Your rule: one reviewer approves, a second confirms.",
         "watch": ["The same person trying to do both", "When the write actually happens"],
         "do": "Approve an exception. Try to Confirm as the same person. Switch Acting as, then Confirm.",
         "saw": "The same person could not approve and confirm. The write happened only after a second reviewer confirmed, and both decisions and what each reviewer saw are in the run history.",
         "why": "Separation of duties is enforced by the workflow, and the record shows who decided what on which information.",
         "checks": [1]},
        {"key": "export", "step": "checkpoint", "src": "/runs/", "title": "Everything you saw, as records",
         "tell": "The workflow definitions and the run history for this session, as files you take away.",
         "watch": ["Workflow definitions as executed", "Run history as JSON, traces as OpenTelemetry"],
         "do": "Open the batch run and click Export. Mention Export session on the last slide.",
         "saw": "The workflow as it ran, the run history and the traces, exported in open formats.",
         "why": "Your evaluation, and later your own tools, do not depend on our screens.",
         "checks": [5]},
    ],
}


STEP_LABELS = {"live change": "Your live change", "checkpoint": "Your checkpoint list", "cost": "Your cost checkpoints", "latency": "Your latency target",
               "audit": "Your audit checkpoint", "fleet view": "Your fleet-view checkpoint", "close-out": "Your cost close-out"}


def step_label(step: str) -> str:
    if step[0].isdigit():
        return ("Your step " if step.isdigit() else "Your steps ") + step
    return STEP_LABELS[step]


def with_evidence(sections: list[dict]) -> list[dict]:
    """Every scenario, in session order, with its features and the checkpoints each one proves (text only: the deck fills in live state)."""
    found = []
    for scenario in sections:
        items, mine = scenario["items"], FEATURES[scenario["key"]]
        listed = [{**feature, "src": feature.get("src", ""), "position": position, "of": len(mine), "label": step_label(feature["step"]),
                   "checks_csv": ",".join(str(i) for i in feature["checks"]), "proves": [{"index": i, "text": items[i]["text"]} for i in feature["checks"]]}
                  for position, feature in enumerate(mine, start=1)]
        found.append({**scenario, "features": listed, "tone": "teal" if scenario["script"].startswith("AI") else "amber",
                      "name": scenario["script"].upper() + (f" · SCENARIO {scenario['number']}" if scenario["number"] else " · AFTER SCENARIO 2")})
    return found


def unproved(sections: list[dict]) -> dict:
    """Checkpoints no feature claims, by scenario. Every line Penn Medicine listed should be claimed by exactly the feature that shows it."""
    return {s["key"]: sorted(set(range(len(s["items"]))) - {i for f in FEATURES[s["key"]] for i in f["checks"]}) for s in sections}


# --- the presenter's script, made from the same list -------------------------------------------------------------
def script_block(scenario: dict) -> str:
    """One scenario's features as markdown: tell, show, tell, and the checkpoints each proves."""
    out = []
    for f in scenario["features"]:
        where = f"`{f['src']}`" if f["src"] else f"{f['open_label']}, opened in a new tab from the slide" if f.get("open") else "the scenario's own environment, on the other screen"
        out += [f"### {f['position']} · {f['title']}", "", f"*{f['label']} · feature {f['position']} of {f['of']}*", "",
                "**Tell them what they are about to see.**", "", f"> “{f['tell']}”", ">", "> Watch for: " + "; ".join(w[0].lower() + w[1:] for w in f["watch"]) + ".", "",
                f"**Show it.** On {where}. {f['do']}", "", "**Tell them what they saw, and why it matters.**", "", f"> “{f['saw']}”", ">", f"> “{f['why']}”", ""]
        if f["proves"]:
            out += ["Checkpoints this proves:", ""] + [f"- {c['text']}" for c in f["proves"]] + [""]
    return "\n".join(out).rstrip() + "\n"


MARK = "<!-- features:{key} -->", "<!-- /features:{key} -->"


def fill_script(text: str, scenarios: list[dict]) -> str:
    """Put each scenario's generated block between its markers in the script."""
    for scenario in scenarios:
        start, end = (m.format(key=scenario["key"]) for m in MARK)
        if start in text:
            head, rest = text.split(start, 1)
            text = head + start + "\n" + script_block(scenario) + end + rest.split(end, 1)[1]
    return text
