"""Data model: synthetic system of record, agent registry, and run history."""

import uuid

from django.db import models
from django.utils import timezone


# --- synthetic system of record ---------------------------------------------------
class Patient(models.Model):
    mrn = models.CharField(max_length=16, unique=True)
    given = models.CharField(max_length=60)
    family = models.CharField(max_length=60)
    birth_date = models.DateField()
    phone = models.CharField(max_length=24)
    email = models.CharField(max_length=120)
    pcp = models.CharField(max_length=80)
    last_visit = models.DateField(null=True, blank=True)
    outreach_opt_out = models.BooleanField(default=False)
    notes = models.TextField(blank=True)  # free text: untrusted content as far as agents are concerned

    class Meta:
        ordering = ["mrn"]

    @property
    def name(self):
        return f"{self.given} {self.family}"

    def __str__(self):
        return f"{self.name} ({self.mrn})"


class Slot(models.Model):
    start = models.DateTimeField()
    provider = models.CharField(max_length=80)
    location = models.CharField(max_length=80)
    visit_type = models.CharField(max_length=40)  # primary-care | urgent-care | telehealth
    booked = models.BooleanField(default=False)

    class Meta:
        ordering = ["start"]


class Appointment(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE)
    slot = models.OneToOneField(Slot, on_delete=models.CASCADE)
    reason = models.CharField(max_length=300)
    run = models.ForeignKey("Run", null=True, on_delete=models.SET_NULL)
    idempotency_key = models.CharField(max_length=120, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    written_as = models.CharField(max_length=200)  # "sub … act …" of the token that wrote it


class Visit(models.Model):
    """Visit history the system of record serves as FHIR Appointment resources (API lane). Past = fulfilled, ahead = booked."""

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="visits")
    start = models.DateTimeField()
    provider = models.CharField(max_length=80)
    location = models.CharField(max_length=80)
    visit_type = models.CharField(max_length=40)
    reason = models.CharField(max_length=300)
    written_as = models.CharField(max_length=200)  # who created it: the seed, or the "sub …" of an API caller

    class Meta:
        ordering = ["start"]


class Medication(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="medications")
    name = models.CharField(max_length=80)
    controlled = models.BooleanField(default=False)
    last_fill = models.DateField()
    days_supply = models.IntegerField()
    refills_remaining = models.IntegerField()


class CareGap(models.Model):
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="care_gaps")
    measure = models.CharField(max_length=80)
    due_date = models.DateField()
    last_result = models.CharField(max_length=80, blank=True)


class Communication(models.Model):
    """Write-back target (FHIR Communication-like). 'preparation' = drafted, never sent to a patient."""

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE)
    category = models.CharField(max_length=40)
    status = models.CharField(max_length=20, default="preparation")
    payload = models.TextField()
    run = models.ForeignKey("Run", null=True, on_delete=models.SET_NULL)
    idempotency_key = models.CharField(max_length=120, unique=True)
    written_as = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)


class Task(models.Model):
    """Human task (FHIR Task-like): representative hand-offs surfaced in the Teams stand-in."""

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE)
    kind = models.CharField(max_length=30)  # handoff
    priority = models.CharField(max_length=20, default="routine")
    status = models.CharField(max_length=20, default="requested")
    payload = models.JSONField(default=dict)
    run = models.ForeignKey("Run", null=True, on_delete=models.SET_NULL)
    idempotency_key = models.CharField(max_length=120, unique=True)
    written_as = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True)
    claimed_by = models.CharField(max_length=80, blank=True)

    class Meta:
        ordering = ["-created_at"]


# --- registry ---------------------------------------------------------------------
class Agent(models.Model):
    name = models.CharField(max_length=60, unique=True)
    description = models.CharField(max_length=300)
    registered = models.BooleanField(default=True)
    owner = models.CharField(max_length=80, default="Digital Front Door team")
    risk_tier = models.CharField(max_length=20, blank=True)  # Low | Medium | High
    lifecycle = models.CharField(max_length=20, default="production")  # proposed | approved | production | retired
    cost_center = models.CharField(max_length=20, blank=True)  # CC-1001, RF-2001

    def __str__(self):
        return self.name


class Grant(models.Model):
    agent = models.OneToOneField(Agent, on_delete=models.CASCADE)
    scopes = models.JSONField(default=list)
    run_budget_usd = models.DecimalField(max_digits=8, decimal_places=4, default=0)  # 0 = no cap
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoked_by = models.CharField(max_length=80, blank=True)
    # API lane: the plan this agent is subscribed to on the system-of-record API (0 = no quota).
    api_plan = models.CharField(max_length=40, blank=True)
    api_quota = models.IntegerField(default=0)  # calls allowed per window
    api_quota_window_s = models.IntegerField(default=60)

    @property
    def active(self):
        return self.revoked_at is None


class Setting(models.Model):
    """Live overrides of config/endpoints.yaml (dotted key -> value)."""

    key = models.CharField(max_length=120, unique=True)
    value = models.JSONField()
    updated_at = models.DateTimeField(auto_now=True)


# --- run history ------------------------------------------------------------------
class Run(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workflow = models.CharField(max_length=60)
    workflow_version = models.CharField(max_length=20, default="1")
    kind = models.CharField(max_length=12)  # realtime | batch | proof | api | registry
    status = models.CharField(max_length=24, default="running")
    outcome = models.CharField(max_length=40, blank=True)
    principal = models.CharField(max_length=120)  # patient:MRN or agent:name — whose authority the run uses
    trigger = models.CharField(max_length=60, default="message")
    trace_id = models.CharField(max_length=32)
    started_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True, blank=True)
    budget_usd = models.DecimalField(max_digits=8, decimal_places=4, default=0)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    tokens_in = models.IntegerField(default=0)
    tokens_out = models.IntegerField(default=0)
    e2e_ms = models.FloatField(null=True, blank=True)  # machine time, message -> booking/hand-off
    third_party_ms = models.FloatField(null=True, blank=True)
    orchestration_ms = models.FloatField(null=True, blank=True)
    meta = models.JSONField(default=dict)

    class Meta:
        ordering = ["-started_at"]

    @property
    def short(self):
        return str(self.id)[:8]


class Step(models.Model):
    """One span of a run. Steps are the run history *and* the OpenTelemetry trace."""

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="steps")
    span_id = models.CharField(max_length=16)
    parent_span_id = models.CharField(max_length=16, blank=True)
    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=16)  # orchestration | model | tool | agent | human | policy | api | token
    status = models.CharField(max_length=12, default="ok")  # ok | refused | error | held | throttled
    actor = models.CharField(max_length=200, blank=True)  # authority used: "sub=… act=…"
    start_ns = models.BigIntegerField()
    duration_ms = models.FloatField(default=0)
    third_party_ms = models.FloatField(default=0)  # portion spent waiting on a model / system of record
    consequential = models.BooleanField(default=False)  # a write to a system of record or to a patient
    work_item = models.ForeignKey("WorkItem", null=True, blank=True, on_delete=models.SET_NULL)
    worker = models.CharField(max_length=40, blank=True)
    detail = models.JSONField(default=dict)

    class Meta:
        ordering = ["start_ns", "id"]


class WorkItem(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="items")
    patient = models.ForeignKey(Patient, on_delete=models.CASCADE)
    status = models.CharField(max_length=16, default="pending")
    # pending | claimed | done | in_review | parked | failed
    category = models.CharField(max_length=30, blank=True)  # refill_due | care_gap_overdue | no_action
    exception = models.CharField(max_length=200, blank=True)
    worker = models.CharField(max_length=40, blank=True)
    lease_until = models.DateTimeField(null=True, blank=True)
    claimed_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    attempts = models.IntegerField(default=0)
    state = models.JSONField(default=dict)  # checkpoint: completed stages + their outputs

    class Meta:
        ordering = ["id"]
        unique_together = [("run", "patient")]


class Worker(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="workers")
    name = models.CharField(max_length=40)
    pid = models.IntegerField(null=True)
    status = models.CharField(max_length=16, default="starting")
    # starting | running | stopped (killed) | halted (revocation) | finished
    started_at = models.DateTimeField(default=timezone.now)
    heartbeat = models.DateTimeField(null=True)
    stopped_at = models.DateTimeField(null=True, blank=True)
    halted_at = models.DateTimeField(null=True, blank=True)
    resumed_at = models.DateTimeField(null=True, blank=True)
    generation = models.IntegerField(default=1)
    items_done = models.IntegerField(default=0)

    class Meta:
        ordering = ["name"]
        unique_together = [("run", "name")]


class Review(models.Model):
    """Two-person review of a clinical or policy exception: one approves, a different one confirms."""

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="reviews")
    work_item = models.OneToOneField(WorkItem, on_delete=models.CASCADE)
    status = models.CharField(max_length=20, default="awaiting_approval")
    # awaiting_approval | awaiting_confirmation | approved | rejected
    reason = models.CharField(max_length=200)
    proposal = models.JSONField(default=dict)
    first_reviewer = models.CharField(max_length=80, blank=True)
    first_decision = models.CharField(max_length=20, blank=True)
    first_at = models.DateTimeField(null=True, blank=True)
    first_saw = models.JSONField(default=dict)
    second_reviewer = models.CharField(max_length=80, blank=True)
    second_decision = models.CharField(max_length=20, blank=True)
    second_at = models.DateTimeField(null=True, blank=True)
    second_saw = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]


class Alert(models.Model):
    run = models.ForeignKey(Run, null=True, on_delete=models.CASCADE, related_name="alerts")
    kind = models.CharField(max_length=30)
    message = models.CharField(max_length=400)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Schedule(models.Model):
    name = models.CharField(max_length=60, unique=True)
    agent = models.ForeignKey(Agent, on_delete=models.CASCADE)
    time_of_day = models.TimeField()
    enabled = models.BooleanField(default=True)
    last_fired = models.DateTimeField(null=True, blank=True)
    workers = models.IntegerField(default=8)
