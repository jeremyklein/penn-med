from django.core.management.base import BaseCommand

from demo import followup
from demo.models import Run


class Command(BaseCommand):
    help = "Run followup-agent across the cohort, through the API gateway (started by the schedule or the console)."

    def add_arguments(self, parser):
        parser.add_argument("run_id")

    def handle(self, *args, **options):
        run = followup.run_cohort(Run.objects.get(pk=options["run_id"]))
        self.stdout.write(f"{run.status}: {run.outcome} {run.meta.get('progress')}")
