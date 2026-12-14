import time

from django.core.management import call_command
from django.core.management.base import BaseCommand

from demo import session


class Command(BaseCommand):
    help = "Clean slate for a session: seed_demo, then load_frontdoor. Started from /session/prep/; records its progress for that page."

    def add_arguments(self, parser):
        parser.add_argument("--n", type=int, default=30)

    def handle(self, *args, **options):
        try:
            call_command("seed_demo")
            session.clear_marks()
            session.write_reset_status(state="building latency distribution")
            call_command("load_frontdoor", n=options["n"])
        except Exception as problem:  # the page must be able to say that it failed, and why
            session.write_reset_status(state="failed", error=f"{problem.__class__.__name__}: {problem}", finished=time.strftime("%Y-%m-%d %H:%M:%S %Z"))
            raise
        session.write_reset_status(state="done", finished=time.strftime("%Y-%m-%d %H:%M:%S %Z"))
