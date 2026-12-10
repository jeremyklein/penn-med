from django.core.management.base import BaseCommand

from demo import seed


class Command(BaseCommand):
    help = "Reset the synthetic system of record, registry and run history to a clean demo state."

    def add_arguments(self, parser):
        parser.add_argument("--keep-runs", action="store_true", help="Keep existing run history")
        parser.add_argument("--api-lane-only", action="store_true", help="Only add followup-agent and its visit history (keeps everything else)")
        parser.add_argument("--slots-only", action="store_true", help="Only regenerate appointment slots")

    def handle(self, *args, **options):
        if options["api_lane_only"]:
            self.stdout.write(str(seed.seed_api_lane()))
            return
        if options["slots_only"]:
            seed.seed_slots()
            self.stdout.write("Slots regenerated.")
            return
        self.stdout.write(str(seed.seed(reset_runs=not options["keep_runs"])))
