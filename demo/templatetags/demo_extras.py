from django import template

register = template.Library()

STATUS = {
    "ok": "bg-emerald-50 text-emerald-800 ring-emerald-600/20",
    "completed": "bg-emerald-50 text-emerald-800 ring-emerald-600/20",
    "done": "bg-emerald-50 text-emerald-800 ring-emerald-600/20",
    "approved": "bg-emerald-50 text-emerald-800 ring-emerald-600/20",
    "finished": "bg-slate-100 text-slate-700 ring-slate-500/20",
    "running": "bg-sky-50 text-sky-800 ring-sky-600/20",
    "starting": "bg-sky-50 text-sky-800 ring-sky-600/20",
    "claimed": "bg-sky-50 text-sky-800 ring-sky-600/20",
    "awaiting_choice": "bg-sky-50 text-sky-800 ring-sky-600/20",
    "refused": "bg-rose-50 text-rose-800 ring-rose-600/20",
    "error": "bg-rose-50 text-rose-800 ring-rose-600/20",
    "stopped": "bg-rose-50 text-rose-800 ring-rose-600/20",
    "rejected": "bg-rose-50 text-rose-800 ring-rose-600/20",
    "failed": "bg-rose-50 text-rose-800 ring-rose-600/20",
}
AMBER = "bg-amber-50 text-amber-900 ring-amber-600/30"
BAR = {"api": "bg-teal-600", "token": "bg-indigo-500", "model": "bg-violet-500", "tool": "bg-teal-600", "agent": "bg-indigo-500", "human": "bg-amber-500", "policy": "bg-rose-500"}


@register.filter
def anypoint_trace(run):
    from demo import consolelinks

    return consolelinks.trace(run)


@register.filter
def badge(status):
    return STATUS.get(status, AMBER)


@register.filter
def bar(kind):
    return BAR.get(kind, "bg-slate-400")


@register.filter
def pretty(value):
    return str(value).replace("_", " ")


@register.filter
def ms(value):
    return "–" if value is None else f"{value:,.0f} ms"


@register.filter
def get(mapping, key):
    return mapping.get(key) if mapping else None


@register.filter
def ns_time(value):
    """Clock time of a span start (nanoseconds since the epoch), in the demo's time zone."""
    from datetime import UTC, datetime

    from django.utils import timezone

    return timezone.localtime(datetime.fromtimestamp(value / 1e9, UTC)).strftime("%H:%M:%S")
