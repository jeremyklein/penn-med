"""The model side of Penn Medicine's cost close-out, computed from this session's own model calls.

Two kinds of model call are in run history, both as `model` steps:

  * calls an agent made through a model proxy on the gateway (the Model proxies page). The token counts are the
    provider's own usage figures from its response; the route, wallet and correlation id are the gateway's headers.
  * calls the orchestration scenarios made to the configured model endpoint (demo/llm.py).

Prices come from config/endpoints.yaml, per model: input, cached input and output, in dollars per million tokens.
"""

import os
import secrets
import time
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal

import httpx
from django.utils import timezone

from . import endpoints, modelproxy
from .models import Agent, Alert, Run, Step
from .tracing import new_trace_id

LARGE_MODEL = "gpt-5-mini"  # what a routed call would have cost is worked out at this model's prices
AI_P95_TARGET_MS = 500  # Penn Medicine's target for AI gateway-added latency
MILLION = Decimal(1_000_000)


def rates(model: str) -> dict:
    """Dollars per million tokens for a model, matched on the name the provider served (gpt-4o-mini-2024-07-18 is gpt-4o-mini)."""
    known = [p for p in endpoints.base_config()["models"].values() if p.get("provider") != "mock"]
    found = max((p for p in known if model and model.startswith(p["model"])), key=lambda p: len(p["model"]), default=None)
    if not found:
        return {"input": Decimal(0), "cached": Decimal(0), "output": Decimal(0), "known": False}
    rate_in = Decimal(str(found.get("usd_per_1m_input", 0)))
    return {"input": rate_in, "cached": Decimal(str(found.get("usd_per_1m_cached_input", rate_in))), "output": Decimal(str(found.get("usd_per_1m_output", 0))), "known": True}


def price(model: str, tokens_in: int, cached: int, tokens_out: int) -> Decimal:
    """What a call costs: uncached input, cached input at the cached rate, and output."""
    r, cached = rates(model), min(cached, tokens_in)
    return (Decimal(tokens_in - cached) * r["input"] + Decimal(cached) * r["cached"] + Decimal(tokens_out) * r["output"]) / MILLION


def record(result: dict) -> Run:
    """Put one model-proxy call in run history: a run of its own with one model step, and an alert if a wallet stopped it."""
    person, agent, ok = result.get("person", ""), result["agent"], result.get("ok")
    stopped = result.get("http") == 429
    model = result.get("served_model") or result.get("model") or ""
    cost = price(model, result.get("tokens_in", 0), result.get("tokens_cached", 0), result.get("tokens_out", 0)) if ok else Decimal(0)
    ms, service = result.get("ms") or result.get("seconds", 0) * 1000, result.get("service_ms")
    run = Run.objects.create(
        workflow=result["proxy"], kind="model", status="completed" if ok else "budget_stopped" if stopped else "refused",
        outcome="answered" if ok else "stopped_at_budget" if stopped else f"http_{result.get('http')}", principal=f"clinician:{person}" if person else f"agent:{agent}",
        trigger="model proxy", trace_id=new_trace_id(), ended_at=timezone.now(), cost_usd=cost, tokens_in=result.get("tokens_in", 0), tokens_out=result.get("tokens_out", 0),
        e2e_ms=ms, third_party_ms=service or 0, meta={"cost_center": result.get("cost_center", ""), "agent": agent, "person": person, "proxy": result["proxy"]})
    Step.objects.create(
        run=run, span_id=secrets.token_hex(8), name=f"model:{agent}", kind="model", status="ok" if ok else "held" if stopped else "refused",
        actor=f"sub=agent:{agent}" + (f" person={person}" if person else ""), start_ns=time.time_ns() - int(ms * 1e6), duration_ms=ms, third_party_ms=service or 0,
        detail={"via": result["proxy"], "agent": agent, "person": person, "cost_center": result.get("cost_center", ""), "model": model, "provider": result.get("provider", ""),
                "http": result.get("http"), "tokens_in": result.get("tokens_in", 0), "tokens_out": result.get("tokens_out", 0), "tokens_cached": result.get("tokens_cached", 0),
                "retries": result.get("retries", 0), "cost_usd": float(cost), "service_ms": service, "gateway_ms": round(ms - service, 1) if ok and service is not None else None,
                "wallet": result.get("wallet", ""), "routing": result.get("routing", ""), "topic": result.get("topic", ""), "reason": result.get("said", ""),
                "fallback": result.get("fallback", False), "correlation": result.get("correlation", ""), "provider_request_id": result.get("provider_request_id", ""),
                "error": result.get("error", "")})
    if stopped:
        charged = result.get("cost_center") or "no cost center"
        Alert.objects.create(run=run, kind="budget", message=f"{agent} was stopped by the gateway: model wallet {result.get('wallet') or 'for ' + charged} "
                                                              f"has reached its budget for work charged to {charged}.")
    return run


def calls() -> list[dict]:
    """Every model call in run history, oldest first, priced."""
    centers, rows = dict(Agent.objects.values_list("name", "cost_center")), []
    for step in Step.objects.filter(kind="model").select_related("run").order_by("start_ns"):
        d, run = step.detail, step.run
        agent = d.get("agent") or step.name.split(":", 1)[-1]
        model, via = d.get("model", ""), d.get("via", "")
        tokens_in, tokens_out, cached = d.get("tokens_in", 0), d.get("tokens_out", 0), d.get("tokens_cached", 0)
        person = d.get("person") or (run.principal if not run.principal.startswith("agent:") else "")
        rows.append({
            "at": timezone.localtime(datetime.fromtimestamp(step.start_ns / 1e9, tz=UTC)).strftime("%H:%M:%S"), "start_ns": step.start_ns,
            "run": run, "run_label": f"{run.workflow} {run.short}", "agent": agent, "person": person or "none: the agent's own authority",
            "cost_center": d.get("cost_center") or centers.get(agent) or "none", "model": model or "none", "via": via or "model endpoint (orchestration)",
            "provider": d.get("provider") or ("azureopenai" if "azure" in d.get("endpoint", "") else d.get("model_profile", "") or "none"),
            "ok": step.status == "ok", "status": "answered" if step.status == "ok" else "stopped at the wallet" if step.status == "held" else "refused",
            "tokens_in": tokens_in, "tokens_out": tokens_out, "tokens_cached": cached, "retries": d.get("retries", 0),
            "cost_usd": price(model, tokens_in, cached, tokens_out) if step.status == "ok" else Decimal(0), "gateway_ms": d.get("gateway_ms"), "wallet": d.get("wallet", ""),
            "task_routed": via == modelproxy.TASK_ROUTER, "provider_request_id": d.get("provider_request_id", "")})
    return rows


DIMENSIONS = [("agent", "Agent"), ("person", "Person"), ("cost_center", "Cost center or research fund"), ("model", "Model"), ("provider", "Provider"), ("run_label", "Run")]


def totals(rows: list[dict]) -> list[dict]:
    """Totals by each of Penn Medicine's dimensions."""
    found = []
    for key, title in DIMENSIONS:
        groups = defaultdict(lambda: {"calls": 0, "tokens_in": 0, "tokens_out": 0, "tokens_cached": 0, "cost_usd": Decimal(0)})
        for row in rows:
            g = groups[row[key]]
            g["calls"] += 1
            for field in ("tokens_in", "tokens_out", "tokens_cached", "cost_usd"):
                g[field] += row[field]
        found.append({"key": key, "title": title, "rows": [{"name": name, **g} for name, g in sorted(groups.items(), key=lambda kv: (-kv[1]["cost_usd"], kv[0]))]})
    return found


def summary(rows: list[dict]) -> dict:
    answered = [r for r in rows if r["ok"]]
    return {"calls": len(rows), "answered": len(answered), "stopped": sum(1 for r in rows if r["status"] == "stopped at the wallet"),
            "refused": sum(1 for r in rows if r["status"] == "refused"), "retries": sum(r["retries"] for r in rows),
            "tokens_in": sum(r["tokens_in"] for r in answered), "tokens_out": sum(r["tokens_out"] for r in answered),
            "tokens_cached": sum(r["tokens_cached"] for r in answered), "cost_usd": sum((r["cost_usd"] for r in answered), Decimal(0)),
            "with_provider_id": sum(1 for r in answered if r["provider_request_id"])}


def savings(rows: list[dict]) -> dict:
    """What small-model routing and cached tokens saved, at list prices.

    Routing: calls the task router sent to a smaller model, priced again at the large model's rates for the same
    token counts. Caching: cached input tokens, at the difference between the input rate and the cached rate.
    """
    routed = [r for r in rows if r["ok"] and r["task_routed"] and not r["model"].startswith(LARGE_MODEL)]
    at_large = sum((price(LARGE_MODEL, r["tokens_in"], r["tokens_cached"], r["tokens_out"]) for r in routed), Decimal(0))
    paid = sum((r["cost_usd"] for r in routed), Decimal(0))
    cached = [r for r in rows if r["ok"] and r["tokens_cached"]]
    saved = sum((Decimal(r["tokens_cached"]) * (rates(r["model"])["input"] - rates(r["model"])["cached"]) / MILLION for r in cached), Decimal(0))
    return {"routed": len(routed), "routed_paid": paid, "routed_at_large": at_large, "routing": at_large - paid, "large": LARGE_MODEL,
            "cached_calls": len(cached), "cached_tokens": sum(r["tokens_cached"] for r in cached), "caching": saved}


def _percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


BASELINE_PROFILE, BASELINE_PROMPT = "azure-gpt-4o-mini", "What time does the clinic open?"


def measure_baseline(n: int = 8) -> Run:
    """The same kind of call sent straight to the provider endpoint, with no gateway in the path.

    Its round trip minus the provider's own reported time is what the network and the provider's endpoint add on
    their own. That is the part of the model proxies' figure that is not the gateway. These calls are measurements:
    they are kept as `baseline` steps and are not charged to anyone.
    """
    profile = endpoints.base_config()["models"][BASELINE_PROFILE]
    run = Run.objects.create(workflow="latency-baseline", kind="model", status="completed", outcome="measured", principal="operator:presenter", trigger="cost page",
                             trace_id=new_trace_id(), ended_at=timezone.now(), meta={"endpoint": profile["base_url"]})
    with httpx.Client() as client:
        for _ in range(n + 1):  # the first call opens the connection and is not kept
            sent = time.perf_counter()
            reply = client.post(f"{profile['base_url'].rstrip('/')}/chat/completions", timeout=60, headers={"Authorization": f"Bearer {os.environ.get(profile.get('api_key_env', ''), '')}"},
                                json={"model": profile["model"], "messages": [{"role": "user", "content": BASELINE_PROMPT}], "max_completion_tokens": 60})
            ms = (time.perf_counter() - sent) * 1000
            service = ((reply.json().get("usage") or {}).get("latency_checkpoint") or {}).get("service_ttlt_ms") if reply.status_code == 200 else None
            if _ and service is not None:
                Step.objects.create(run=run, span_id=secrets.token_hex(8), name="baseline:direct", kind="baseline", start_ns=time.time_ns() - int(ms * 1e6), duration_ms=ms,
                                    third_party_ms=service, detail={"model": profile["model"], "service_ms": service, "overhead_ms": round(ms - service, 1)})
    return run


def latency(rows: list[dict] | None = None) -> dict:
    """What the AI gateway added: each call's round trip from the agent, minus the provider's own reported time for it.

    When a baseline has been measured, the median of the same figure for calls that did not pass the gateway is
    taken off both percentiles, which leaves an estimate of the gateway alone (not a per-call measurement).
    """
    rows = calls() if rows is None else rows
    added = [r["gateway_ms"] for r in rows if r["ok"] and r["gateway_ms"] is not None]
    by_proxy = defaultdict(list)
    for r in rows:
        if r["ok"] and r["gateway_ms"] is not None:
            by_proxy[r["via"]].append(r["gateway_ms"])
    base = [d["overhead_ms"] for d in Step.objects.filter(kind="baseline").values_list("detail", flat=True) if d.get("overhead_ms") is not None]
    p50, p95, base50, base95 = _percentile(added, 0.5), _percentile(added, 0.95), _percentile(base, 0.5), _percentile(base, 0.95)
    net = len(base) >= 5 and bool(added)
    net50, net95 = (max(0.0, p50 - base50), max(0.0, p95 - base50)) if net else (None, None)  # the baseline's median, off both: its own tail is a few calls
    judged = net95 if net else p95
    return {"n": len(added), "p50": p50, "p95": p95, "target": AI_P95_TARGET_MS, "meets": judged is not None and judged <= AI_P95_TARGET_MS,
            "baseline": {"n": len(base), "p50": base50, "p95": base95}, "net": net, "net_p50": net50, "net_p95": net95,
            "by_proxy": [{"proxy": proxy, "n": len(v), "p50": _percentile(v, 0.5), "p95": _percentile(v, 0.95)} for proxy, v in sorted(by_proxy.items())]}


def chargeback_rows(rows: list[dict] | None = None) -> list[list]:
    """Model charges for the chargeback export: one row per agent, person, cost center, model and provider."""
    groups = defaultdict(lambda: {"tokens": 0, "cached": 0, "calls": 0, "cost": Decimal(0), "first": None, "last": None})
    for r in (calls() if rows is None else rows):
        if not r["ok"]:
            continue
        g = groups[(r["agent"], r["cost_center"], r["person"], r["model"], r["provider"])]
        g["tokens"] += r["tokens_in"] + r["tokens_out"]
        g["cached"] += r["tokens_cached"]
        g["calls"] += 1
        g["cost"] += r["cost_usd"]
        g["first"], g["last"] = min(g["first"] or r["start_ns"], r["start_ns"]), max(g["last"] or r["start_ns"], r["start_ns"])
    stamp = lambda ns: datetime.fromtimestamp(ns / 1e9, UTC).isoformat(timespec="seconds")  # noqa: E731
    return [[stamp(g["first"]), stamp(g["last"]), "Usage", f"Model provider ({provider}) through Anypoint", "AI and Machine Learning", model, f"agent:{agent}", "AI agent",
             model, g["tokens"], "Tokens", "", g["cost"], "USD", cc, "", 0, 0,
             f'{{"agent":"{agent}","cost_center":"{cc}","person":"{person}","lane":"ai-gateway","calls":{g["calls"]},"cached_tokens":{g["cached"]}}}']
            for (agent, cc, person, model, provider), g in sorted(groups.items())]
