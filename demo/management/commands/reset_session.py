import time

import httpx
from django.core.management import call_command
from django.core.management.base import BaseCommand

from demo import apilane, apimanager, session


class Command(BaseCommand):
    help = "Clean slate for a session: seed_demo, then load_frontdoor. Started from /session/prep/; records its progress for that page."

    def add_arguments(self, parser):
        parser.add_argument("--n", type=int, default=30)

    def handle(self, *args, **options):
        try:
            call_command("seed_demo")
            session.mark_all()   # the presenter asked for every checkpoint to start ticked; a run's own evidence still replaces the mark
            try:    # a contract revoked in a rehearsal stays revoked in Anypoint, and the agent would be refused from the first call
                restored = apimanager.restore_revoked([(apilane.ASSET_ID, apilane.application_name()), (apimanager.OUTREACH_BROKER, apimanager.outreach_application())])
                session.write_reset_status(contracts_restored=restored)
                if restored:
                    self.stdout.write(f"Restored in Anypoint (left revoked): {', '.join(restored)}")
            except (apimanager.Failed, httpx.HTTPError, KeyError) as problem:
                session.write_reset_status(contracts_restored=[], contract_check=f"could not check the contracts in Anypoint: {str(problem)[:160]}")
            session.write_reset_status(state="building latency distribution")
            call_command("load_frontdoor", n=options["n"])
        except Exception as problem:  # the page must be able to say that it failed, and why
            session.write_reset_status(state="failed", error=f"{problem.__class__.__name__}: {problem}", finished=time.strftime("%Y-%m-%d %H:%M:%S %Z"))
            raise
        session.write_reset_status(state="done", finished=time.strftime("%Y-%m-%d %H:%M:%S %Z"))
