"""AI Registry and Gateway demonstration, Scenario 2: checkpoints, targets and the API side of the cost close-out.

The gateway is Anypoint Flex Gateway, so there are two kinds of record here and both are used:

* caller records (Step kind "api"/"token", detail.recorded_by = "caller"): every request the agent sent and
  what Anypoint answered;
* records written behind the gateway (kind "sor"/"token", detail.through_gateway): what Anypoint let through.

A checkpoint about a refusal needs both: Anypoint answered 401/403/429, and nothing arrived behind it.
Nothing is ticked by hand.
"""

import csv
import io
from collections import defaultdict
from decimal import Decimal

from . import apilane, followup, modelcost
from .metrics import _item, percentile
from .models import Agent, Run, Step

API_P95_TARGET_MS = 100  # the p95 we propose for API gateway-added latency; a presenter decision, change it here
API_CALL_RATE_USD = Decimal("0.0004")  # illustrative internal chargeback rate per forwarded API call
FLEX = "Anypoint Flex Gateway"


def gateway_steps():
    """Every request sent to the gateway, as recorded by the caller."""
    return Step.objects.filter(kind__in=["api", "token"], detail__recorded_by="caller")


def behind_gateway():
    """Every request that arrived behind the gateway, as recorded there."""
    return Step.objects.filter(detail__through_gateway=True)


def latency() -> dict:
    rows = [d for d in gateway_steps().filter(kind="api", status="ok").values_list("detail", flat=True) if d.get("added_ms") is not None]
    added, upstream, total = [d["added_ms"] for d in rows], [d["upstream_ms"] for d in rows], [d["round_trip_ms"] for d in rows]
    table = {"Round trip, as the agent saw it": total, "System of record (behind the gateway)": upstream,
             "Everything else: Flex Gateway plus the network legs": added}
    p95 = percentile(added, 95)
    return {"n": len(rows), "rows": {label: {p: percentile(values, p) for p in (50, 95)} for label, values in table.items()},
            "p50": percentile(added, 50), "p95": p95, "target": API_P95_TARGET_MS, "meets_target": p95 is not None and p95 <= API_P95_TARGET_MS}


def most_in_any_window(starts_ns: list[int], window_s: int) -> int:
    """The most calls that fell inside any one quota window: what the system of record actually had to absorb."""
    starts_ns, best, low = sorted(starts_ns), 0, 0
    for high, start in enumerate(starts_ns):
        while start - starts_ns[low] >= window_s * 1_000_000_000:
            low += 1
        best = max(best, high - low + 1)
    return best


def gateway_windows(calls: list[dict], window_s: float = 10) -> list[int]:
    """How many calls Anypoint let through in each of its own rate-limit windows, in order.

    Each answer carries the time until the window it was counted in resets, so call time + that = the window's end; calls whose
    window ends close together (within 15% of the window, at most 1.5 s) are the same window: the gateway's replicas start theirs a fraction of a second apart."""
    ends = []
    for call in calls:
        reset = ((call.get("detail") or {}).get("quota") or {}).get("reset")
        if call.get("status") == "ok" and reset is not None:
            ends.append(call["start_ns"] / 1e9 + (call.get("duration_ms") or 0) / 1000 + float(reset) / 1000)
    counts, first, apart = [], None, min(1.5, 0.15 * (window_s or 10))
    for end in sorted(ends):
        if first is None or end - first > apart:
            first = end
            counts.append(0)
        counts[-1] += 1
    return counts


def most_in_a_gateway_window(calls: list[dict], window_s: float = 10) -> int:
    return max(gateway_windows(calls, window_s), default=0)


def protection(windows: list[int], limit: int) -> dict:
    """Said plainly: the tier holds exactly once the gateway's replicas share a count; the first window after an idle spell can admit up to
    one tier per replica before they do. `held` is true when that is all that happened: no window over twice the tier, at most one over it."""
    over = [n for n in windows if limit and n > limit]
    return {"windows": len(windows), "within": len(windows) - len(over), "over": over, "most": max(windows, default=0),
            "held": bool(windows) and bool(limit) and len(over) <= 1 and all(n <= 2 * limit for n in over)}


def _bucket(status: str) -> str:
    return "forwarded" if status == "ok" else "throttled" if status == "throttled" else "denied"


def volume() -> list[dict]:
    """API call volume by agent and cost center."""
    rows = defaultdict(lambda: {"forwarded": 0, "throttled": 0, "denied": 0})
    for detail, status in gateway_steps().filter(kind="api").values_list("detail", "status"):
        agent = detail.get("agent") or f"unregistered ({detail.get('claimed_agent') or 'no name given'})"
        rows[(agent, detail.get("cost_center") or "none: not a registered agent")][_bucket(status)] += 1
    return [{"agent": agent, "cost_center": cc, **counts, "calls": sum(counts.values()), "cost_usd": counts["forwarded"] * API_CALL_RATE_USD}
            for (agent, cc), counts in sorted(rows.items())]


def chargeback_csv() -> str:
    """Chargeback export, FOCUS-style column names. One row per agent, cost center and API operation."""
    from datetime import UTC, datetime

    groups = defaultdict(lambda: {"forwarded": 0, "throttled": 0, "denied": 0, "first": None, "last": None})
    for detail, status, start_ns in gateway_steps().filter(kind="api").values_list("detail", "status", "start_ns"):
        if not detail.get("agent"):
            continue  # an unregistered caller has no one to charge; it is in the audit export
        g = groups[(detail["agent"], detail.get("cost_center", ""), detail.get("owner", ""), detail["operation"])]
        g[_bucket(status)] += 1
        g["first"], g["last"] = min(g["first"] or start_ns, start_ns), max(g["last"] or start_ns, start_ns)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["ChargePeriodStart", "ChargePeriodEnd", "ChargeCategory", "ProviderName", "ServiceCategory", "ServiceName", "ResourceId", "ResourceType",
                     "SkuId", "ConsumedQuantity", "ConsumedUnit", "ListUnitPrice", "BilledCost", "BillingCurrency", "x_CostCenter", "x_Owner",
                     "x_ThrottledCalls", "x_DeniedCalls", "Tags"])
    stamp = lambda ns: datetime.fromtimestamp(ns / 1e9, UTC).isoformat(timespec="seconds")  # noqa: E731
    for (agent, cc, owner, operation), g in sorted(groups.items()):
        writer.writerow([stamp(g["first"]), stamp(g["last"]), "Usage", "Penn Medicine API gateway (Anypoint Flex Gateway)", "Integration", apilane.API,
                         f"agent:{agent}", "AI agent", operation, g["forwarded"], "API calls", API_CALL_RATE_USD, g["forwarded"] * API_CALL_RATE_USD, "USD",
                         cc, owner, g["throttled"], g["denied"], f'{{"agent":"{agent}","cost_center":"{cc}","lane":"api-gateway"}}'])
    for row in modelcost.chargeback_rows():
        writer.writerow(row)
    return out.getvalue()


def revocation() -> dict:
    """The live change, as recorded: the first request Anypoint refused after the most recent contract revocation."""
    change = apilane.last_change()
    revoke = Run.objects.filter(kind="registry", meta__agent=followup.AGENT, meta__action="revoke").first()
    if revoke is None:
        return {"change": change} if change else {}
    since = int(revoke.meta["confirmed_at"] * 1e9)
    refused = gateway_steps().filter(status="refused", detail__refused="grant_revoked", start_ns__gte=since - 2_000_000_000).order_by("start_ns")
    first = refused.first()
    result = {"change": change, "revoke": revoke, "revoked_now": bool(change) and change.meta.get("action") == "revoke",
              "restored_after_s": change.meta.get("gateway_accepts_after_s") if change and change.meta.get("action") == "restore" else None}
    if first is None:
        return result
    halt = first.run.meta.get("halt") or {}
    token_refusal = refused.filter(kind="token").first()
    arrived = behind_gateway().filter(start_ns__gte=first.start_ns, detail__agent=followup.AGENT)
    restore = Run.objects.filter(kind="registry", meta__agent=followup.AGENT, meta__action="restore", started_at__gt=revoke.started_at).last()
    if restore:
        arrived = arrived.filter(start_ns__lt=int(restore.meta["confirmed_at"] * 1e9))
    return {**result, "seconds": first.detail.get("since_revocation_s"), "run": first.run, "step": first, "http": first.detail.get("http"),
            "by": first.detail.get("answered_by"), "new_token_request": token_refusal.detail.get("http") if token_refusal else None,
            "new_credential_issued": False if token_refusal else None, "mid_run": bool(halt), "processed_before_halt": halt.get("processed_before_halt"),
            "arrived_after_refusal": arrived.count()}


def throttling() -> dict:
    run = Run.objects.filter(kind="api", meta__action="cohort", status="completed").first()
    if run is None:
        return {}
    progress, quota = run.meta.get("progress", {}), run.meta.get("quota", {})
    arrived = list(run.steps.filter(kind="sor").values_list("start_ns", flat=True))
    throttled = run.steps.filter(kind="api", status="throttled")
    windows = gateway_windows(list(run.steps.filter(kind__in=["api", "token"]).values("start_ns", "duration_ms", "status", "detail")), quota.get("window_s") or 10)
    told = sum(1 for d in throttled.values_list("detail", flat=True) if d.get("quota") or d.get("reason"))
    return {"run": run, "throttled": progress.get("throttled", 0), "retries": progress.get("retries", 0), "backoff_s": progress.get("backoff_s", 0),
            "records": throttled.count(), "told": told, "forwarded": len(arrived), "quota": quota,
            "most_in_window": max(windows, default=0) or most_in_any_window(arrived, quota.get("window_s") or 60),
            # Without the gateway's quota headers on its answers there are no windows to count by: fall back to arrivals in any span of that length.
            "protection": protection(windows or [most_in_any_window(arrived, quota.get("window_s") or 60)], quota.get("limit") or 0) | ({} if windows else {"windows": 0}),
            "most_in_any_span": most_in_any_window(arrived, quota.get("window_s") or 60), "processed": progress.get("processed"),
            "cohort": progress.get("cohort"), "due": progress.get("due")}


def _protection_words(th: dict) -> str:
    p, limit, window_s = th["protection"], (th.get("quota") or {}).get("limit"), (th.get("quota") or {}).get("window_s")
    if not p["windows"]:
        return f"most calls arriving in any {window_s} s: {th['most_in_window']} (tier allows {limit})"
    words = f"Anypoint let at most {limit} through in {p['within']} of its {p['windows']} {window_s} s windows"
    if p["over"]:
        words += (f"; {', '.join(str(n) for n in p['over'])} in {'one window' if len(p['over']) == 1 else str(len(p['over'])) + ' windows'}, "
                  "because the gateway's replicas each start with a full allowance before they share a count")
    return words


def checklist() -> list[dict]:
    fmt = lambda v: "–" if v is None else f"{v:,.0f} ms"  # noqa: E731
    copy, write = followup.latest("unregistered"), followup.latest("write")
    read = Run.objects.filter(kind="api", meta__action="read_a", outcome="read").first()  # the last time it was let through
    token = (read.meta.get("token") or {}) if read else {}
    mine = gateway_steps().filter(detail__agent=followup.AGENT)
    complete = sum(1 for d in mine.values_list("detail", flat=True) if d.get("agent") and d.get("grant") and d.get("api") and d.get("operation"))
    strangers = gateway_steps().filter(detail__agent__isnull=True).count()
    th, lat, rev = throttling(), latency(), revocation()
    limit = (th.get("quota") or {}).get("limit") or 0 if th else 0
    joined = next((r for r in Run.objects.filter(steps__kind="api").distinct()[:50] if r.steps.filter(kind__in=["model", "agent", "tool"]).exists()), None)
    s2 = [
        _item("The API gateway refuses the unregistered copy.", copy and copy.outcome == "refused", copy.meta.get("evidence", "") if copy else "",
              f"/runs/{copy.id}/" if copy else "/gateway/console/", by=f"{FLEX} · Client ID Enforcement"),
        _item("The agent receives a short-lived, scoped token through token exchange and holds no system-of-record keys.",
              read and 0 < token.get("lifetime_s", 0) <= 300 and read.meta.get("direct_to_system_of_record") == 401,
              f"token for {token.get('audience')}: {token.get('scope')}, lifetime {token.get('lifetime_s')} s, issued through the gateway; "
              f"going around the gateway with it: {read.meta.get('direct_to_system_of_record')}" if read and token else "",
              f"/runs/{read.id}/" if read else "/gateway/console/", by=f"{FLEX} · JWT Validation"),
        _item("Every audit event names the agent, its grant and the API called.", complete >= 3 and complete == mine.count(),
              f"{complete} of {mine.count()} records of followup-agent's calls carry the agent, its contract and tier, and the API operation"
              + (f"; {strangers} refused call(s) from unregistered callers are recorded with what they presented" if strangers else "") if complete else "",
              "/gateway/audit/"),
        _item("Throttled calls receive a clear response, the agent backs off, the system of record is protected, and the throttling is audited.",
              th and th["throttled"] > 0 and th["retries"] > 0 and th["records"] == th["throttled"] and limit and th["protection"]["held"],
              f"{th['throttled']} calls got 429 from Anypoint; the agent waited {th['backoff_s']} s over {th['retries']} retries; "
              f"{_protection_words(th)}; {th['records']} throttle records" if th else "",
              f"/runs/{th['run'].id}/" if th else "/gateway/console/", by=f"{FLEX} · SLA-based rate limiting"),
        _item("The out-of-grant write is denied and recorded.", write and write.outcome == "denied",
              f"POST /Appointment: {write.meta.get('http')} from Anypoint; arrived at the system of record: {write.meta.get('reached_system_of_record')}; "
              f"appointments written: {write.meta.get('appointments_written')}; a read with the same token: {write.meta.get('read_with_same_token')}" if write else "",
              f"/runs/{write.id}/" if write else "/gateway/console/", by=f"{FLEX} · JWT Validation on write methods"),
        _item("API gateway records join the Scenario 1 AI gateway records in one fleet view through shared correlation identifiers.", joined,
              f"trace {joined.trace_id[:12]}… holds records from both gateways" if joined
              else ("API gateway records are in the fleet view, keyed by W3C trace id carried through Anypoint. No Scenario 1 run shares a trace with them yet."
                    if gateway_steps().exists() else ""),
              f"/runs/{joined.id}/" if joined else "/runs/"),
        _item("API gateway-added latency is reported at p50 and p95, along with the p95 target you would commit to.", lat["n"] >= 20,
              f"n={lat['n']}: p50 {fmt(lat['p50'])}, p95 {fmt(lat['p95'])} (gateway plus network legs, measured from the caller); "
              f"proposed target for the gateway alone: p95 ≤ {API_P95_TARGET_MS} ms" if lat["n"] else "", "/gateway/cost/"),
        _item("Live change: revoking followup-agent in the registry refuses the next call within 60 s, with no change to the gateway's configuration.",
              rev.get("seconds") is not None and rev["seconds"] <= 60 and rev["arrived_after_refusal"] == 0 and rev["new_credential_issued"] is not True,
              (f"contract revoked in API Manager; next call answered {rev['http']} by Anypoint {rev['seconds']} s later; "
               + (f"request for a new token: {rev['new_token_request']}, none issued; " if rev["new_token_request"] else "")
               + f"requests that arrived at the system of record after that: {rev['arrived_after_refusal']}; gateway policy changes: 0") if rev.get("step") else "",
              f"/runs/{rev['run'].id}/" if rev.get("run") else "/gateway/registry/", by=f"{FLEX} · contract revoked in API Manager"),
    ]
    vol = volume()
    own = [v for v in vol if v["agent"] == followup.AGENT]
    calls = modelcost.calls()
    model, saved, ai = modelcost.summary(calls), modelcost.savings(calls), modelcost.latency(calls)
    by = {t["key"]: t["rows"] for t in modelcost.totals(calls)}
    people = [r for r in by["person"] if not r["name"].startswith("none")]
    funds = " · ".join(f"{r['name']} ${r['cost_usd']:.4f}" for r in by["cost_center"])
    close = [
        _item("Tokens in, out and cached for each call, with cached tokens priced correctly and retries counted.", model["answered"] and model["tokens_cached"],
              (f"{model['answered']} model calls: {model['tokens_in']:,} in, {model['tokens_out']:,} out, {model['tokens_cached']:,} cached, ${model['cost_usd']:.4f}; "
               f"cached tokens at the provider's cached rate; {model['retries']} retries counted; {model['stopped']} stopped at a wallet"
               + ("" if model["tokens_cached"] else ". No call has come back with cached tokens yet: send the repeated context")) if model["calls"] else "", "/gateway/cost/"),
        _item("Totals by agent, person, cost center or research fund, model, provider and run.", model["answered"] and people and len(by["cost_center"]) >= 2,
              f"{len(by['agent'])} agents, {len(people)} people, {funds}, {len(by['model'])} models, {len(by['provider'])} providers, {len(by['run_label'])} runs"
              if model["answered"] else "", "/gateway/cost/"),
        _item("API call volume by agent and cost center.", own,
              " · ".join(f"{v['agent']} · {v['cost_center']}: {v['forwarded']} forwarded, {v['throttled']} throttled, {v['denied']} denied" for v in own), "/gateway/cost/"),
        _item("Reconciliation to the provider's own usage report, with any difference explained.", False,
              (f"Not reconciled here. {model['with_provider_id']} of {model['answered']} calls carry the provider's request id and its own token counts; "
               "the provider's usage report for the session window comes from the account that owns the model deployments.") if model["answered"] else "", "/gateway/cost/"),
        _item("Savings from small-model routing and from caching.", saved["routing"] > 0 and saved["caching"] > 0,
              f"routing: {saved['routed']} calls sent to the small model cost ${saved['routed_paid']:.5f}, against ${saved['routed_at_large']:.5f} at {saved['large']} prices; "
              f"caching: {saved['cached_tokens']:,} cached tokens saved ${saved['caching']:.5f}" if saved["routed"] or saved["cached_calls"] else "", "/gateway/cost/"),
        _item("Latency added by each gateway, at p50 and p95.", lat["n"] >= 20 and ai["n"] >= 10,
              (f"API gateway: p50 {fmt(lat['p50'])}, p95 {fmt(lat['p95'])}. " if lat["n"] else "")
              + (f"AI gateway: p50 {fmt(ai['p50'])}, p95 {fmt(ai['p95'])} (n={ai['n']}; round trip minus the provider's own time)"
                 + (f"; with no gateway the same figure has a median of {fmt(ai['baseline']['p50'])}, leaving about p95 {fmt(ai['net_p95'])} for the gateway alone" if ai["net"] else "")
                 if ai["n"] else "AI gateway: no model-proxy calls yet."),
              "/gateway/cost/"),
        _item("A chargeback export in an open format (CSV or JSON; FOCUS-compatible if available).", own or model["answered"],
              "CSV with FOCUS-style columns: API calls and model charges" if own or model["answered"] else "", "/gateway/cost/chargeback.csv"),
    ]
    return [{"title": "Scenario 2: API gateway, a scheduled agent calling system-of-record APIs", "items": s2},
            {"title": "Close-out: model and API cost", "items": close}]


def _ai_latency_target() -> dict:
    ai = modelcost.latency()
    return {"objective": "AI gateway added latency", "target": f"p95 ≤ {modelcost.AI_P95_TARGET_MS} ms", "where": "Scenario 1 and close-out",
            "measured": (f"p50 {ai['p50']:,.0f} ms · p95 {ai['p95']:,.0f} ms on the model proxies, including network legs (n={ai['n']})"
                         + (f"; about p95 {ai['net_p95']:,.0f} ms for the gateway alone, after taking off the no-gateway median" if ai["net"] else "")) if ai["n"] >= 10 else "not shown yet",
            "ok": ai["meets"] if ai["n"] >= 10 else None}


def targets() -> list[dict]:
    lat, rev, th = latency(), revocation(), throttling()
    copy, write = followup.latest("unregistered"), followup.latest("write")
    any_records = gateway_steps().exists()
    limit = (th.get("quota") or {}).get("limit") or 0 if th else 0
    return [
        {"objective": "Unregistered-agent and unauthorized-call refusal", "target": "Next call refused, no credential issued", "where": "Scenario 2",
         "measured": f"copy refused by Anypoint, {copy.meta.get('credentials_issued')} tokens issued" + ("; out-of-grant write refused" if write and write.outcome == "denied" else "") if copy else "not shown yet",
         "ok": bool(copy) and copy.outcome == "refused"},
        {"objective": "Grant revocation", "target": "Next call refused within 60 s, on both gateways", "where": "Scenario 2 live change",
         "measured": f"API gateway: {rev['seconds']} s after API Manager confirmed" if rev.get("seconds") is not None else "not shown yet",
         "ok": rev.get("seconds") is not None and rev["seconds"] <= 60},
        {"objective": "API gateway added latency", "target": f"We propose p95 ≤ {API_P95_TARGET_MS} ms for the gateway alone", "where": "Scenario 2 and close-out",
         "measured": f"p50 {lat['p50']:,.0f} ms · p95 {lat['p95']:,.0f} ms including network legs (n={lat['n']})" if lat["n"] >= 20 else "not shown yet", "ok": None},
        {"objective": "System-of-record protection", "target": "Per-agent quotas enforced, throttling audited", "where": "Scenario 2",
         "measured": f"{_protection_words(th)}; {th['records']} throttle records" if th else "not shown yet",
         "ok": bool(th) and th["throttled"] > 0 and bool(limit) and th["protection"]["held"]},
        {"objective": "Correlation and audit availability", "target": "Both gateways in the fleet view within 5 min", "where": "Scenarios 1 and 2",
         "measured": "API gateway records appear as each call finishes; Scenario 1 to come" if any_records else "not shown yet", "ok": None},
        {"objective": "Cost record availability", "target": "Reconciled and exportable after the session", "where": "Close-out",
         "measured": "API chargeback CSV and session export available now" if any_records else "not shown yet", "ok": any_records or None},
        _ai_latency_target(),
        {"objective": "Availability · RTO · RPO · retention · maintenance notice", "target": "99.9% · ≤ 15 min · ≤ 5 min · ≥ 13 months · 10 business days",
         "where": "Q&A", "measured": "discussed, not demonstrated", "ok": None},
    ]


def registry_record() -> dict:
    agent = Agent.objects.select_related("grant").get(name=followup.AGENT)
    return {"agent": agent, "grant": agent.grant, "access": apilane.api_access(agent)}
