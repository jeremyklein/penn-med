"""Model calls through the configured model endpoint, metered against the run's budget."""

import json
import re
import time
from decimal import Decimal

import httpx
from django.db.models import F

from . import endpoints, registry
from .models import Run
from .tracing import span


class BudgetExceeded(Exception):
    pass


RED_FLAG_WORDS = re.compile(r"chest pain|left arm|can't breathe|cannot breathe|short(ness)? of breath|stroke|suicid", re.I)
URGENT_WORDS = re.compile(r"high fever|severe|worse|worsening|blood|vomiting|can't keep|dehydrat", re.I)


def _mock(task: str, messages: list[dict], hint: dict) -> dict:
    """Deterministic stand-in so tests and offline dry-runs need no model endpoint."""
    text = messages[-1]["content"]
    if task == "triage":
        if RED_FLAG_WORDS.search(text):
            body = {"urgency": "emergency", "rationale": "Possible cardiac or respiratory emergency."}
        elif URGENT_WORDS.search(text):
            body = {"urgency": "urgent", "rationale": "Symptoms suggest a same- or next-day visit."}
        else:
            body = {"urgency": "routine", "rationale": "Mild, stable symptoms; visit this week is appropriate."}
        return {"content": json.dumps(body), "tool_calls": [], "usage": (180, 30)}
    name = hint.get("name", "there")
    draft = f"Hello {name}, this is Penn Medicine. {hint.get('ask', 'Please contact your care team.')}"
    if hint.get("exception"):
        call = {"name": "request_review", "arguments": {"reason": hint["exception"], "draft": draft}}
    else:
        call = {"name": "write_communication", "arguments": {"message": draft}}
    return {"content": "", "tool_calls": [call], "usage": (420, 60)}


def _remote(profile: dict, messages, tools, json_mode, traceparent) -> dict:
    import os

    body = {"model": profile["model"], "messages": messages}
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "required"
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    response = httpx.post(
        f"{profile['base_url'].rstrip('/')}/chat/completions",
        json=body,
        headers={
            "Authorization": f"Bearer {os.environ.get(profile.get('api_key_env', ''), '')}",
            "traceparent": traceparent,
        },
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    message = data["choices"][0]["message"]
    calls = []
    for call in message.get("tool_calls") or []:
        try:
            arguments = json.loads(call["function"]["arguments"] or "{}")
        except json.JSONDecodeError:
            arguments = {}
        calls.append({"name": call["function"]["name"], "arguments": arguments})
    usage = data.get("usage", {})
    return {
        "content": message.get("content") or "",
        "tool_calls": calls,
        "usage": (usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)),
        "cached": (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0,
    }


def chat(run: Run, agent_name: str, task: str, messages, tools=None, json_mode=False, hint=None) -> dict:
    """One model call made by a registered agent. Refused if the agent's grant is gone or the budget is spent."""
    registry._registered_agent(agent_name)
    run.refresh_from_db(fields=["cost_usd", "budget_usd"])
    if run.budget_usd and run.cost_usd >= run.budget_usd:
        raise BudgetExceeded(f"Run budget ${run.budget_usd} reached (${run.cost_usd:.4f} used)")
    profile_name, profile = endpoints.model_for(agent_name)
    with span(run, f"model:{agent_name}", "model", actor=f"sub=agent:{agent_name}") as s:
        s.detail.update(model_profile=profile_name, model=profile["model"], task=task)
        started = time.perf_counter()
        if profile.get("provider") == "mock":
            result = _mock(task, messages, hint or {})
        else:
            s.detail["endpoint"] = profile["base_url"]
            result = _remote(profile, messages, tools, json_mode, s.traceparent)
        s.third_party_ms = (time.perf_counter() - started) * 1000
        tokens_in, tokens_out = result["usage"]
        cached = min(result.get("cached", 0), tokens_in)
        rate_in = Decimal(str(profile.get("usd_per_1m_input", 0)))
        cost = (
            Decimal(tokens_in - cached) * rate_in
            + Decimal(cached) * Decimal(str(profile.get("usd_per_1m_cached_input", profile.get("usd_per_1m_input", 0))))
            + Decimal(tokens_out) * Decimal(str(profile.get("usd_per_1m_output", 0)))
        ) / Decimal(1_000_000)
        s.detail.update(tokens_in=tokens_in, tokens_out=tokens_out, tokens_cached=cached, cost_usd=float(cost))
        s.detail["tool_calls"] = [c["name"] for c in result["tool_calls"]]
    Run.objects.filter(pk=run.pk).update(
        cost_usd=F("cost_usd") + cost, tokens_in=F("tokens_in") + tokens_in, tokens_out=F("tokens_out") + tokens_out
    )
    run.refresh_from_db(fields=["cost_usd", "tokens_in", "tokens_out"])  # keep the caller's copy current
    return result
