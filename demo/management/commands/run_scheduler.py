import time

from django.core.management.base import BaseCommand
from django.utils import timezone

from demo import batch
from demo.models import Schedule


class Command(BaseCommand):
    help = "Fire enabled schedules at their time of day (the clock that starts the nightly run)."

    def handle(self, *args, **options):
        self.stdout.write("Scheduler running. Ctrl-C to stop.")
        while True:
            now = timezone.localtime()
            for schedule in Schedule.objects.filter(enabled=True):
                fired_today = schedule.last_fired and timezone.localtime(schedule.last_fired).date() == now.date()
                if now.time() >= schedule.time_of_day and not fired_today:
                    run = batch.fire_schedule(schedule, how="clock")
                    self.stdout.write(f"{now:%H:%M:%S} fired {schedule.name} -> run {run.id}")
            time.sleep(15)
