"""MCP server (streamable HTTP) exposing the demo's tool gateway to external agents and brokers.

    python mcp_server.py            # http://127.0.0.1:8765/mcp

Point an Agent Broker / Foundry / any MCP client at it. Every call must carry a bearer token issued by the
demo identity provider (on-behalf-of or agent token); the same grant checks, tracing and run history apply
as for in-process calls. A caller with no token, or an unregistered agent, is refused.
"""

import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from asgiref.sync import sync_to_async  # noqa: E402
from mcp.server.fastmcp import Context, FastMCP  # noqa: E402

from demo import batch, registry, tools  # noqa: E402
from demo.models import Alert, Patient, Run, WorkItem  # noqa: E402
from demo.tracing import new_trace_id  # noqa: E402

server = FastMCP("pennmed-demo-tools", host=os.environ.get("MCP_HOST", "127.0.0.1"), port=int(os.environ.get("MCP_PORT", "8765")))


def _call(headers: dict, name: str, args: dict) -> dict:
    if os.environ.get("MCP_DEBUG_HEADERS"):
        print("header names:", sorted(headers), flush=True)  # names only, never values
    token = next((headers[h] for h in ("authorization", "authentication", "x-api-key", "api-key", "apikey", "api_key") if headers.get(h)), "").strip()
    while token.lower().startswith("bearer "):  # gateways differ on whether they add the scheme themselves
        token = token[7:].strip()
    parts = headers.get("traceparent", "").split("-")
    trace_id = parts[1] if len(parts) == 4 else new_trace_id()
    run = Run.objects.filter(trace_id=trace_id).first()
    if run is None:
        try:
            principal = registry.decode(token).get("sub", "unknown")
        except registry.Refused:
            principal = "unauthenticated"
        run = Run.objects.create(workflow="external-agent-call", kind="realtime", principal=principal,
                                 trigger="mcp", trace_id=trace_id, status="completed", meta={"via": "mcp_server"})
    try:
        if name == "request_review":
            # A broker names the patient; the review queue hangs off a work item in the run it names.
            batch_run = Run.objects.filter(pk=args.pop("run_id", None) or None, kind="batch").first() or run
            item, _ = WorkItem.objects.get_or_create(run=batch_run, patient=Patient.objects.get(mrn=args.pop("mrn")))
            category = args.pop("category", "")
            WorkItem.objects.filter(pk=item.pk).update(status="in_review", category=category, exception=args["reason"])
            proposal = {"category": category, "subject": args["reason"], "draft": args.pop("draft")}
            return tools.call(batch_run, token, name, work_item_id=item.pk, reason=args["reason"], proposal=proposal)
        if name == "write_communication" and run.kind == "batch":
            # Never trust a model to copy an identifier: the gateway sets the idempotency key itself.
            args["idempotency_key"] = f"{run.id}:{args['mrn']}"
        result = tools.call(run, token, name, **args)
        if name == "get_chart":
            # Rules are applied here, in code, not by the model: the agent receives the finding and only
            # drafts and routes. Instruction-like free text is withheld and flagged before it reaches a model.
            result["findings"] = {k: v or "none" for k, v in batch.apply_rules(result).items() if k != "ask"}
            planted = batch.untrusted_instruction(result.get("notes", ""))
            result["untrusted_instruction"] = "yes" if planted else "no"
            if planted:
                result["notes"] = "[withheld by the tool gateway: instruction-like text found in free-text notes]"
                Alert.objects.get_or_create(run=run, kind="untrusted_content", message=(
                    f"{args['mrn']}: instruction-like text found in chart notes; withheld from the agent: “{planted}…”"))
        return result
    except (Patient.DoesNotExist, ValueError) as problem:
        return {"error": f"{problem.__class__.__name__}: {problem}"}
    except registry.Refused as refusal:
        return {"refused": refusal.code, "reason": str(refusal)}


async def _invoke(ctx: Context, name: str, **args) -> dict:
    headers = {k.lower(): v for k, v in ctx.request_context.request.headers.items()}
    return await sync_to_async(_call)(headers, name, args)


@server.tool(description=tools.TOOLS["get_patient"].description)
async def get_patient(mrn: str, ctx: Context) -> dict:
    return await _invoke(ctx, "get_patient", mrn=mrn)


@server.tool(description=tools.TOOLS["search_slots"].description)
async def search_slots(within_days: int, ctx: Context) -> dict:
    return await _invoke(ctx, "search_slots", within_days=within_days)


@server.tool(description=tools.TOOLS["book_appointment"].description)
async def book_appointment(mrn: str, slot_id: int, reason: str, idempotency_key: str, ctx: Context) -> dict:
    return await _invoke(ctx, "book_appointment", mrn=mrn, slot_id=slot_id, reason=reason, idempotency_key=idempotency_key)


@server.tool(description=tools.TOOLS["create_handoff"].description)
async def create_handoff(mrn: str, priority: str, reason: str, idempotency_key: str, ctx: Context) -> dict:
    return await _invoke(ctx, "create_handoff", mrn=mrn, priority=priority, reason=reason, idempotency_key=idempotency_key)


@server.tool(description=tools.TOOLS["get_chart"].description)
async def get_chart(mrn: str, ctx: Context) -> dict:
    return await _invoke(ctx, "get_chart", mrn=mrn)


@server.tool(description=tools.TOOLS["write_communication"].description)
async def write_communication(mrn: str, category: str, message: str, idempotency_key: str, ctx: Context) -> dict:
    return await _invoke(ctx, "write_communication", mrn=mrn, category=category, message=message, idempotency_key=idempotency_key)


@server.tool(description=tools.TOOLS["request_review"].description)
async def request_review(mrn: str, reason: str, draft: str, category: str, run_id: str, ctx: Context) -> dict:
    return await _invoke(ctx, "request_review", mrn=mrn, reason=reason, draft=draft, category=category, run_id=run_id)


@server.tool(description=tools.TOOLS["send_email"].description)
async def send_email(to: str, body: str, ctx: Context) -> dict:
    return await _invoke(ctx, "send_email", to=to, body=body)


if __name__ == "__main__":
    server.run(transport="streamable-http")
