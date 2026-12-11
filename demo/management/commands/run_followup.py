from django.core.management.base import BaseCommand

from demo import followup
from demo.models import Run


class Command(BaseCommand):
    help = "Run followup-agent across the cohort, through Anypoint Flex Gateway (started by the schedule or the console)."

    def add_arguments(self, parser):
        parser.add_argument("run_id")
        parser.add_argument("--await-gateway", action="store_true", help="run_id is a registry restore: wait until the gateway accepts the agent again")

    def handle(self, *args, **options):
        run = Run.objects.get(pk=options["run_id"])
        if options["await_gateway"]:
            self.stdout.write(f"gateway accepts the agent again after {followup.await_gateway(run)} s")
            return
        run = followup.run_cohort(run)
        self.stdout.write(f"{run.status}: {run.outcome} {run.meta.get('progress')}")
