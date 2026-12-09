import random

from django.core.management.base import BaseCommand

from demo import frontdoor, registry, seed
from demo.models import Patient

MESSAGES = [
    "I've had a dry cough and a mild fever for three days. Can I see someone this week?",
    "My seasonal allergies are acting up, can I get an appointment in the next few days?",
    "I have a sore throat that started yesterday. Is there anything open this week?",
    "My knee has been aching for a week after a run. I'd like to see someone.",
    "I've had a severe headache and vomiting since last night, I need to be seen soon.",
    "I need a follow-up visit for my blood pressure medication.",
]


class Command(BaseCommand):
    help = "Drive N front-door conversations end to end to build the latency distribution (p50/p95/p99)."

    def add_arguments(self, parser):
        parser.add_argument("--n", type=int, default=30)

    def handle(self, *args, **options):
        patient = Patient.objects.get(mrn="P-1001")
        rng = random.Random(7)
        for index in range(options["n"]):
            token = registry.issue_user_token(patient)
            run = frontdoor.start(patient, rng.choice(MESSAGES), token, meta={"load_test": True})
            if run.status == "awaiting_choice":
                choice = "representative" if index % 5 == 4 else str(run.meta["options"][0]["slot_id"])
                run = frontdoor.choose(run, patient, choice, token)
            self.stdout.write(f"{index + 1:>3} {run.outcome:<22} e2e={run.e2e_ms:7.0f}ms orchestration={run.orchestration_ms:6.1f}ms")
        seed.seed_slots()
        self.stdout.write("Done. Slots regenerated so the live demo has a full calendar.")
