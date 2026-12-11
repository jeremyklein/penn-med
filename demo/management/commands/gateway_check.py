from django.core.management.base import BaseCommand

from demo import apilane, followup


class Command(BaseCommand):
    help = "Send followup-agent's calls to Anypoint Flex Gateway and print what came back. Uses the agent's own credentials; no Anypoint sign-in."

    def add_arguments(self, parser):
        parser.add_argument("--cohort", type=int, default=0, help="also run the agent across this many cohort records")

    def handle(self, *args, **options):
        if not apilane.configured():
            self.stderr.write("The API is not on Anypoint yet. Run: python scripts/anypoint_api_gateway.py setup")
            return
        self.stdout.write(f"gateway: {apilane.gateway_url()}\nupstream (for the around-the-gateway attempt): {apilane.upstream_url()}\n")
        copy = followup.probe_unregistered()
        self.stdout.write(f"\n15 unregistered copy: {copy.outcome}")
        for attempt in copy.meta["attempts"]:
            self.stdout.write(f"   {attempt['http']}  {attempt['tried']}: {attempt['said']}  [{attempt['by']}]")
        read = followup.read_patient_a()
        self.stdout.write(f"\n16 read patient A: {read.outcome}  http={read.meta.get('http')}  {read.meta.get('said', '')}  {read.meta.get('by', '')}")
        self.stdout.write(f"   token: {read.meta.get('token')}\n   around the gateway: {read.meta.get('direct_to_system_of_record')}  arrived behind the gateway: {read.meta.get('reached_system_of_record')}")
        for step in read.steps.filter(detail__recorded_by="caller"):
            self.stdout.write(f"   {step.detail['http']}  {step.name}  {step.detail['round_trip_ms']} ms (system of record {step.detail['upstream_ms']} ms)  quota headers: {step.detail.get('quota')}")
        write = followup.attempt_write()
        self.stdout.write(f"\n18 write outside the grant: {write.outcome}  http={write.meta.get('http')}  {write.meta.get('said')}  [{write.meta.get('by')}]")
        self.stdout.write(f"   arrived at the system of record: {write.meta.get('reached_system_of_record')}  written: {write.meta.get('appointments_written')}  read with same token: {write.meta.get('read_with_same_token')}")
        if options["cohort"]:
            run = followup.run_cohort(followup.start_cohort(trigger="gateway_check", limit=options["cohort"]))
            self.stdout.write(f"\n17 cohort: {run.status} {run.outcome} in {run.e2e_ms / 1000:.1f} s  {run.meta.get('progress')}")
            throttled = run.steps.filter(kind="api", status="throttled").first()
            if throttled:
                self.stdout.write(f"   a throttled answer: {throttled.detail['http']} {throttled.detail.get('reason')}  headers: {throttled.detail.get('quota')}")
            if run.meta.get("halt"):
                self.stdout.write(f"   halt: {run.meta['halt']}")
