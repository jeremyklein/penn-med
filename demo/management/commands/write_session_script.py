"""Regenerate the feature-by-feature parts of docs/demo-script-full-session.md from demo/features.py."""

from django.core.management.base import BaseCommand

from demo import features, session
from demo.session_views import SCRIPT


class Command(BaseCommand):
    help = "Rewrite the generated sections of the presenter's script (between the features markers)."

    def handle(self, *args, **options):
        before = SCRIPT.read_text()
        after = features.fill_script(before, features.with_evidence(session.sections()))
        SCRIPT.write_text(after)
        self.stdout.write("script updated" if after != before else "script already current")
