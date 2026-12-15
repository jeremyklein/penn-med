"""Create the model proxies, semantic routing topics and model wallet in API Manager (skips whatever already exists)."""

from django.core.management.base import BaseCommand

from demo import modelproxy_setup


class Command(BaseCommand):
    help = "Build the demo's model proxies and model wallet on the gateway. Safe to run again."

    def handle(self, *args, **options):
        built = modelproxy_setup.Builder(say=self.stdout.write).build()
        for name, api_id in built.items():
            self.stdout.write(f"{name}: API instance {api_id}")
