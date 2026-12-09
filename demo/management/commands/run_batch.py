from django.core.management.base import BaseCommand

from demo import batch
from demo.models import Run


class Command(BaseCommand):
    help = "Supervise one batch run: start its workers, restart stopped ones, close the run."

    def add_arguments(self, parser):
        parser.add_argument("run_id")

    def handle(self, *args, **options):
        batch.supervise(Run.objects.get(pk=options["run_id"]))
