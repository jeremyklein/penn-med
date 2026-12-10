from django.core.management.base import BaseCommand

from demo import registry


class Command(BaseCommand):
    help = "Mint a token for a registered agent, e.g. the credential an Agent Network connection presents to the MCP server."

    def add_arguments(self, parser):
        parser.add_argument("agent")
        parser.add_argument("--hours", type=float, default=12)

    def handle(self, *args, **options):
        self.stdout.write("Bearer " + registry.issue_agent_token(options["agent"], ttl=int(options["hours"] * 3600)))
