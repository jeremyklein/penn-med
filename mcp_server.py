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

from demo import registry, tools  # noqa: E402
from demo.models import Run  # noqa: E402
from demo.tracing import new_trace_id  # noqa: E402

server = FastMCP("pennmed-demo-tools", host=os.environ.get("MCP_HOST", "127.0.0.1"), port=int(os.environ.get("MCP_PORT", "8765")))


def _call(headers: dict, name: str, args: dict) -> dict:
    token = headers.get("authorization", "").removeprefix("Bearer ").strip()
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
        return tools.call(run, token, name, **args)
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


@server.tool(description=tools.TOOLS["send_email"].description)
async def send_email(to: str, body: str, ctx: Context) -> dict:
    return await _invoke(ctx, "send_email", to=to, body=body)


if __name__ == "__main__":
    server.run(transport="streamable-http")
