from django.core.management.base import BaseCommand

from demo import batch
from demo.models import Run


class Command(BaseCommand):
    help = "One batch worker process."

    def add_arguments(self, parser):
        parser.add_argument("run_id")
        parser.add_argument("name")

    def handle(self, *args, **options):
        self.stdout.write(batch.work(Run.objects.get(pk=options["run_id"]), options["name"]))
