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

from demo import apilane, batch, registry, tools  # noqa: E402
from demo.models import Patient, Run, WorkItem  # noqa: E402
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
        if name == "create_handoff" and run.meta.get("message"):
            # The representative gets the whole conversation, not just the agent's one-line reason; and the
            # hand-off is unique per conversation, so a repeat demo still produces a fresh card.
            args["idempotency_key"] = f"{run.id}:{args['idempotency_key']}"
            args["context"] = {"message": run.meta["message"], "options_offered": run.meta.get("options", []), "choice": run.meta.get("choice"),
                               "triage": {"urgency": "emergency" if args.get("priority") == "emergency" else "routine",
                                          "rationale": args.get("reason", ""), "source": "Anypoint broker"}}
        result = tools.call(run, token, name, **args)
        if name == "get_chart":
            # Rules are applied here, in code, not by the model: the agent receives the finding and only
            # drafts and routes.
            result["findings"] = {k: v or "none" for k, v in batch.apply_rules(result).items() if k != "ask"}
            # Free-text notes are returned as they are. Screening instruction-like text is the gateway's job
            # (Anypoint Regex Prompt Guard on the model connection), not this stand-in system's.
        return result
    except (Patient.DoesNotExist, ValueError) as problem:
        return {"error": f"{problem.__class__.__name__}: {problem}"}
    except registry.Refused as refusal:
        return {"refused": refusal.code, "reason": str(refusal)}


@server.custom_route("/oauth/token", methods=["POST"])
async def token_exchange(request):
    """Token endpoint the Anypoint gateway calls to swap the patient's token for an on-behalf-of token."""
    import base64

    from starlette.responses import JSONResponse

    form = dict(await request.form())
    client_id, client_secret = form.get("client_id", ""), form.get("client_secret", "")
    basic = request.headers.get("authorization", "")
    if basic.lower().startswith("basic "):
        try:
            client_id, _, client_secret = base64.b64decode(basic[6:]).decode().partition(":")
        except ValueError:
            pass
    if os.environ.get("MCP_DEBUG_HEADERS"):
        print("token exchange fields:", sorted(form), "client:", client_id, "grant:", form.get("grant_type"), flush=True)  # no values of secrets
    if form.get("grant_type") != "urn:ietf:params:oauth:grant-type:token-exchange":
        return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)
    try:
        return JSONResponse(await sync_to_async(registry.exchange_token)(form.get("subject_token", ""), client_id, client_secret))
    except registry.Refused as refusal:
        status = 401 if refusal.code == "invalid_client" else 400
        return JSONResponse({"error": "invalid_client" if status == 401 else "invalid_grant", "error_description": str(refusal)}, status_code=status)


# --- Scenario 2 of the AI Registry and Gateway demo: what sits behind Anypoint Flex Gateway -------------------
# The API instance pennmed-sor-fhir-api forwards here. Both doors refuse a request that does not carry the key
# the gateway adds, so calling this server directly gets nothing. See demo/apilane.py.
@server.custom_route("/sor/{rest:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def behind_the_gateway(request):
    import json

    from starlette.responses import JSONResponse

    headers = {k.lower(): v for k, v in request.headers.items()}
    parts = [part for part in request.path_params["rest"].split("/") if part]
    if parts == ["oauth", "token"] and request.method == "POST":
        status, body = await sync_to_async(apilane.idp_exchange)(headers, dict(await request.form()))
        return JSONResponse(body, status_code=status)
    if len(parts) not in (2, 3) or parts[0] != "fhir":
        return JSONResponse(apilane.outcome("not-found", "No such path."), status_code=404)
    try:
        body = json.loads(await request.body() or b"{}") if request.method in ("POST", "PUT", "PATCH") else {}
    except ValueError:
        return JSONResponse(apilane.outcome("invalid", "Request body is not JSON"), status_code=400)
    status, payload, extra = await sync_to_async(apilane.sor_handle)(
        request.method, parts[1], parts[2] if len(parts) == 3 else "", dict(request.query_params), body, headers)
    return JSONResponse(payload, status_code=status, headers=extra)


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
