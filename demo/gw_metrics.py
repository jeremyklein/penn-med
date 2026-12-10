"""AI Registry and Gateway demonstration, Scenario 2: checkpoints, targets and the API side of the cost close-out.

Everything here is read from the gateway's own records (Step rows of kind "api" and "token"). Nothing is ticked by hand.
"""

import csv
import io
from collections import defaultdict
from decimal import Decimal

from . import apilane, followup
from .metrics import _item, percentile
from .models import Agent, Run, Step

API_P95_TARGET_MS = 100  # the p95 we propose for API gateway-added latency; a presenter decision, change it here
API_CALL_RATE_USD = Decimal("0.0004")  # illustrative internal chargeback rate per forwarded API call
S1 = "Shown in Scenario 1 (AI gateway). followup-agent makes no model calls."


def gateway_steps():
    return Step.objects.filter(kind="api", detail__api=apilane.API)


def latency() -> dict:
    rows = list(gateway_steps().filter(status="ok").values_list("detail__gateway_ms", "detail__upstream_ms", "duration_ms"))
    added, upstream, total = [r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows]
    table = {"Gateway-added": added, "System of record (upstream)": upstream, "Total, as the agent saw it": total}
    p95 = percentile(added, 95)
    return {"n": len(rows), "rows": {label: {p: percentile(values, p) for p in (50, 95)} for label, values in table.items()},
            "p50": percentile(added, 50), "p95": p95, "target": API_P95_TARGET_MS, "meets_target": p95 is not None and p95 <= API_P95_TARGET_MS}


def most_in_any_window(starts_ns: list[int], window_s: int) -> int:
    """The most forwarded calls that fell inside any one quota window: what the system of record actually had to absorb."""
    starts_ns, best, low = sorted(starts_ns), 0, 0
    for high, start in enumerate(starts_ns):
        while start - starts_ns[low] >= window_s * 1_000_000_000:
            low += 1
        best = max(best, high - low + 1)
    return best


def volume() -> list[dict]:
    """API call volume by agent and cost center, from the gateway's records."""
    rows = defaultdict(lambda: {"forwarded": 0, "throttled": 0, "denied": 0})
    for detail, status in gateway_steps().values_list("detail", "status"):
        agent = detail.get("agent") or f"unidentified ({detail.get('claimed_agent') or 'no name given'})"
        key = (agent, detail.get("cost_center") or "none: not a registered agent")
        rows[key]["forwarded" if status == "ok" else "throttled" if status == "throttled" else "denied"] += 1
    return [{"agent": agent, "cost_center": cc, **counts, "calls": sum(counts.values()), "cost_usd": counts["forwarded"] * API_CALL_RATE_USD}
            for (agent, cc), counts in sorted(rows.items())]


def chargeback_csv() -> str:
    """Chargeback export, FOCUS-style column names. One row per agent, cost center and API operation."""
    groups = defaultdict(lambda: {"forwarded": 0, "throttled": 0, "denied": 0, "first": None, "last": None})
    for detail, status, start_ns in gateway_steps().values_list("detail", "status", "start_ns"):
        if not detail.get("agent"):
            continue  # an unidentified caller has no one to charge; it is in the audit export
        g = groups[(detail["agent"], detail.get("cost_center", ""), detail.get("owner", ""), detail["operation"])]
        g["forwarded" if status == "ok" else "throttled" if status == "throttled" else "denied"] += 1
        g["first"], g["last"] = min(g["first"] or start_ns, start_ns), max(g["last"] or start_ns, start_ns)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["ChargePeriodStart", "ChargePeriodEnd", "ChargeCategory", "ProviderName", "ServiceCategory", "ServiceName", "ResourceId", "ResourceType",
                     "SkuId", "ConsumedQuantity", "ConsumedUnit", "ListUnitPrice", "BilledCost", "BillingCurrency", "x_CostCenter", "x_Owner",
                     "x_ThrottledCalls", "x_DeniedCalls", "Tags"])
    from datetime import UTC, datetime

    stamp = lambda ns: datetime.fromtimestamp(ns / 1e9, UTC).isoformat(timespec="seconds")  # noqa: E731
    for (agent, cc, owner, operation), g in sorted(groups.items()):
        writer.writerow([stamp(g["first"]), stamp(g["last"]), "Usage", "Penn Medicine API gateway", "Integration", apilane.API, f"agent:{agent}", "AI agent",
                         operation, g["forwarded"], "API calls", API_CALL_RATE_USD, g["forwarded"] * API_CALL_RATE_USD, "USD", cc, owner,
                         g["throttled"], g["denied"], f'{{"agent":"{agent}","cost_center":"{cc}","lane":"api-gateway"}}'])
    return out.getvalue()


def revocation() -> dict:
    """The live change, as recorded: the first request refused after the most recent revocation.

    "at_gateway" says whether that evidence includes the API gateway refusing an API call (what Penn asks to see),
    as opposed to only the token endpoint refusing to issue a token.
    """
    refused = Step.objects.filter(kind__in=["api", "token"], detail__refused="grant_revoked")
    change = Run.objects.filter(kind="registry", meta__action="revoke").first()
    if change:
        refused = refused.filter(start_ns__gte=int(change.started_at.timestamp() * 1e9))
    first = refused.order_by("start_ns").first()
    if first is None:
        return {}
    at_gateway = refused.filter(kind="api").order_by("start_ns").first()
    step = at_gateway or first
    halt = step.run.meta.get("halt") or {}
    return {"seconds": step.detail.get("since_revocation_s"), "run": step.run, "step": step, "at_gateway": bool(at_gateway),
            "new_credential_issued": bool(halt.get("new_credential_issued")), "new_token_request": halt.get("new_token_request"), "mid_run": bool(halt.get("http"))}


def throttling() -> dict:
    run = Run.objects.filter(kind="api", meta__action="cohort", status="completed").first()
    if run is None:
        return {}
    progress, quota = run.meta.get("progress", {}), run.meta.get("quota", {})
    forwarded = list(run.steps.filter(kind="api", status="ok").values_list("start_ns", flat=True))
    return {"run": run, "throttled": progress.get("throttled", 0), "retries": progress.get("retries", 0), "backoff_s": progress.get("backoff_s", 0),
            "records": run.steps.filter(kind="api", status="throttled").count(), "forwarded": len(forwarded), "quota": quota,
            "most_in_window": most_in_any_window(forwarded, quota.get("window_s") or 60), "processed": progress.get("processed"),
            "cohort": progress.get("cohort"), "due": progress.get("due")}


def checklist() -> list[dict]:
    fmt = lambda v: "–" if v is None else f"{v:,.1f} ms"  # noqa: E731
    copy, write = followup.latest("unregistered"), followup.latest("write")
    read = Run.objects.filter(kind="api", meta__action="read_a", outcome="read").first()  # the last time it was let through
    token = (read.meta.get("token") or {}) if read else {}
    identified = gateway_steps().filter(detail__agent__isnull=False)
    complete = sum(1 for d in identified.values_list("detail", flat=True) if d.get("agent") and d.get("grant") and d.get("api") and d.get("operation"))
    anonymous = gateway_steps().filter(detail__agent__isnull=True).count()
    th, lat, rev = throttling(), latency(), revocation()
    joined = next((r for r in Run.objects.filter(steps__kind="api").distinct()[:50] if r.steps.filter(kind__in=["model", "agent", "tool"]).exists()), None)
    s2 = [
        _item("The API gateway refuses the unregistered copy.", copy and copy.outcome == "refused", copy.meta.get("evidence", "") if copy else "",
              f"/runs/{copy.id}/" if copy else "/gateway/console/"),
        _item("The agent receives a short-lived, scoped token through token exchange and holds no system-of-record keys.",
              read and read.outcome == "read" and 0 < token.get("lifetime_s", 0) <= 300 and read.meta.get("direct_to_system_of_record") == 401,
              f"token for {token.get('audience')}: {' '.join(token.get('scope') or [])}, lifetime {token.get('lifetime_s')} s; "
              f"direct call to the system of record with it: {read.meta.get('direct_to_system_of_record')}" if read and token else "",
              f"/runs/{read.id}/" if read else "/gateway/console/"),
        _item("Every audit event names the agent, its grant and the API called.", complete >= 3 and complete == identified.count(),
              f"{complete} of {identified.count()} gateway records carry agent, grant and API operation"
              + (f"; {anonymous} refusal(s) of callers with no valid identity recorded with the name they claimed" if anonymous else "") if complete else "",
              "/gateway/audit/"),
        _item("Throttled calls receive a clear response, the agent backs off, the system of record is protected, and the throttling is audited.",
              th and th["throttled"] > 0 and th["retries"] > 0 and th["records"] == th["throttled"] and th["most_in_window"] <= th["quota"].get("limit", 0),
              f"{th['throttled']} calls got 429 with Retry-After; the agent waited {th['backoff_s']} s over {th['retries']} retries; most calls reaching the "
              f"system of record in any {th['quota'].get('window_s')} s: {th['most_in_window']} (quota {th['quota'].get('limit')}); {th['records']} throttle records" if th else "",
              f"/runs/{th['run'].id}/" if th else "/gateway/console/"),
        _item("The out-of-grant write is denied and recorded.", write and write.outcome == "denied",
              f"POST /Appointment: {write.meta.get('http')} out_of_grant; appointments written: {write.meta.get('appointments_written')}" if write else "",
              f"/runs/{write.id}/" if write else "/gateway/console/"),
        _item("API gateway records join the Scenario 1 AI gateway records in one fleet view through shared correlation identifiers.", joined,
              f"trace {joined.trace_id[:12]}… holds records from both gateways" if joined
              else ("API gateway records are in the fleet view, keyed by W3C trace id. No Scenario 1 run shares a trace with them yet." if gateway_steps().exists() else ""),
              f"/runs/{joined.id}/" if joined else "/runs/"),
        _item("API gateway-added latency is reported at p50 and p95, along with the p95 target you would commit to.", lat["n"] >= 20,
              f"n={lat['n']}: p50 {fmt(lat['p50'])}, p95 {fmt(lat['p95'])}; proposed target p95 ≤ {API_P95_TARGET_MS} ms" if lat["n"] else "", "/gateway/cost/"),
        _item("Live change: revoking followup-agent in the registry refuses the next call within 60 s, with no change to the gateway's configuration.",
              rev and rev["at_gateway"] and rev["seconds"] is not None and rev["seconds"] <= 60 and not rev["new_credential_issued"],
              ((f"next call refused {rev['seconds']} s after the revocation (403 grant_revoked; its token had not expired); " if rev["at_gateway"]
                else f"request for a token refused {rev['seconds']} s after the revocation; the agent held no unexpired token, so no API call was made; ")
               + (f"request for a new token: {rev['new_token_request']}, none issued; " if rev["mid_run"] else "") + "gateway configuration changes: 0") if rev else "",
              f"/runs/{rev['run'].id}/" if rev else "/gateway/registry/"),
    ]
    vol = volume()
    mine = [v for v in vol if v["agent"] == followup.AGENT]
    close = [
        _item("Tokens in, out and cached for each call, with cached tokens priced correctly and retries counted.", False, S1, "/gateway/cost/"),
        _item("Totals by agent, person, cost center or research fund, model, provider and run.", False, S1, "/gateway/cost/"),
        _item("API call volume by agent and cost center.", mine,
              " · ".join(f"{v['agent']} · {v['cost_center']}: {v['forwarded']} forwarded, {v['throttled']} throttled, {v['denied']} denied" for v in mine), "/gateway/cost/"),
        _item("Reconciliation to the provider's own usage report, with any difference explained.", False, S1, "/gateway/cost/"),
        _item("Savings from small-model routing and from caching.", False, S1, "/gateway/cost/"),
        _item("Latency added by each gateway, at p50 and p95.", False,
              f"API gateway: p50 {fmt(lat['p50'])}, p95 {fmt(lat['p95'])}. AI gateway: Scenario 1." if lat["n"] else "", "/gateway/cost/"),
        _item("A chargeback export in an open format (CSV or JSON; FOCUS-compatible if available).", mine,
              "CSV with FOCUS-style columns; API calls so far, model charges join it with Scenario 1" if mine else "", "/gateway/cost/chargeback.csv"),
    ]
    return [{"title": "Scenario 2: API gateway, a scheduled agent calling system-of-record APIs", "items": s2},
            {"title": "Close-out: model and API cost", "items": close}]


def targets() -> list[dict]:
    lat, rev, th = latency(), revocation(), throttling()
    copy, write = followup.latest("unregistered"), followup.latest("write")
    any_records = gateway_steps().exists()
    return [
        {"objective": "Unregistered-agent and unauthorized-call refusal", "target": "Next call refused, no credential issued", "where": "Scenario 2",
         "measured": f"copy refused, {copy.meta.get('credentials_issued')} credentials issued" + ("; out-of-grant write 403" if write and write.outcome == "denied" else "") if copy else "not shown yet",
         "ok": bool(copy) and copy.outcome == "refused"},
        {"objective": "Grant revocation", "target": "Next call refused within 60 s, on both gateways", "where": "Scenario 2 live change",
         "measured": f"API gateway: {rev['seconds']} s" if rev and rev["at_gateway"] else "not shown yet",
         "ok": bool(rev) and rev["at_gateway"] and rev["seconds"] is not None and rev["seconds"] <= 60},
        {"objective": "API gateway added latency", "target": f"We propose p95 ≤ {API_P95_TARGET_MS} ms", "where": "Scenario 2 and close-out",
         "measured": f"p50 {lat['p50']:,.1f} ms · p95 {lat['p95']:,.1f} ms (n={lat['n']})" if lat["n"] >= 20 else "not shown yet", "ok": lat["n"] >= 20 and lat["meets_target"]},
        {"objective": "System-of-record protection", "target": "Per-agent quotas enforced, throttling audited", "where": "Scenario 2",
         "measured": f"most in any {th['quota'].get('window_s')} s: {th['most_in_window']} of {th['quota'].get('limit')} allowed; {th['records']} throttle records" if th else "not shown yet",
         "ok": bool(th) and th["throttled"] > 0 and th["most_in_window"] <= th["quota"].get("limit", 0)},
        {"objective": "Correlation and audit availability", "target": "Both gateways in the fleet view within 5 min", "where": "Scenarios 1 and 2",
         "measured": "API gateway records appear as each call finishes; Scenario 1 to come" if any_records else "not shown yet", "ok": None},
        {"objective": "Cost record availability", "target": "Reconciled and exportable after the session", "where": "Close-out",
         "measured": "API chargeback CSV and session export available now" if any_records else "not shown yet", "ok": any_records or None},
        {"objective": "AI gateway added latency", "target": "p95 ≤ 500 ms", "where": "Scenario 1", "measured": "Scenario 1", "ok": None},
        {"objective": "Availability · RTO · RPO · retention · maintenance notice", "target": "99.9% · ≤ 15 min · ≤ 5 min · ≥ 13 months · 10 business days",
         "where": "Q&A", "measured": "discussed, not demonstrated", "ok": None},
    ]


def registry_record() -> dict:
    agent = Agent.objects.select_related("grant").get(name=followup.AGENT)
    return {"agent": agent, "grant": agent.grant, "access": apilane.api_products(agent)}
