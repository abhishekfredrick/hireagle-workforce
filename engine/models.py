"""
engine app — models for the Redeployment Engine.

MatchAnalysis  — AI-generated deep-score output for Employee vs Requirement pairs.
BulkJob        — Parent record for a batch analysis run (tracks overall progress).
BulkJobItem    — Per-candidate task row within a BulkJob (individual state/error).
TokenAudit     — Lightweight cost tracking for every AI API call.
"""
import uuid
from django.conf import settings
from django.db import models
from workforce.models import Employee, Requirement


def _uuid():
    return uuid.uuid4().hex


class MatchAnalysis(models.Model):
    """
    Stores the result of a deep Claude analysis between an Employee
    profile and an open Requirement (internal role).

    Populated by the bulk Celery task triggered when HR clicks
    "Run AI Analysis" on the shortlisted candidates.
    """
    class Status(models.TextChoices):
        PENDING   = 'pending',   'Pending'
        RUNNING   = 'running',   'Running'
        DONE      = 'done',      'Done'
        FAILED    = 'failed',    'Failed'

    id            = models.CharField(primary_key=True, max_length=32, default=_uuid, editable=False)
    employee      = models.ForeignKey(Employee,    on_delete=models.CASCADE, related_name='analyses')
    requirement   = models.ForeignKey(Requirement, on_delete=models.CASCADE, related_name='analyses')

    status        = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True)

    # Headline scores (null until analysis completes)
    overall_score          = models.IntegerField(null=True, blank=True)           # 0–100
    technical_skills_score = models.IntegerField(null=True, blank=True)           # 0–10
    soft_skills_score      = models.IntegerField(null=True, blank=True)           # 0–10
    experience_score       = models.IntegerField(null=True, blank=True)           # 0–10
    domain_knowledge_score = models.IntegerField(null=True, blank=True)           # 0–10
    project_relevance_score = models.IntegerField(null=True, blank=True)          # 0–10

    # Rich JSON payload — full Claude response
    result_json   = models.JSONField(null=True, blank=True)

    # Convenience flat fields for quick display (extracted from result_json)
    strengths     = models.JSONField(null=True, blank=True)  # list[str]
    gaps          = models.JSONField(null=True, blank=True)  # list[str]
    recommendation_summary = models.TextField(blank=True)

    error_message = models.TextField(blank=True)

    requested_by  = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='analyses_requested',
    )
    created_at    = models.DateTimeField(auto_now_add=True)
    completed_at  = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table        = 'wf_match_analyses'
        unique_together = [('employee', 'requirement')]   # one analysis per pair
        ordering        = ['-overall_score']
        indexes         = [
            models.Index(fields=['requirement', 'status']),
            models.Index(fields=['employee', 'status']),
            models.Index(fields=['overall_score']),
        ]

    def __str__(self):
        score = f"{self.overall_score}%" if self.overall_score is not None else "pending"
        return f"{self.employee.full_name} → {self.requirement.title} [{score}]"


# ---------------------------------------------------------------------------
# TokenAudit — lightweight cost tracking for AI calls
# ---------------------------------------------------------------------------

class TokenAudit(models.Model):
    """Tracks every LiteLLM API call with token usage and USD cost estimate."""

    COST_PER_1K = {
        'claude-sonnet-4-5':  {'input': 0.003,  'output': 0.015},
        'claude-3-5-sonnet':  {'input': 0.003,  'output': 0.015},
        'gemini-1.5-pro':     {'input': 0.00125, 'output': 0.005},
        'gemini-1.5-flash':   {'input': 0.000075,'output': 0.0003},
    }

    operation      = models.CharField(max_length=100)
    model          = models.CharField(max_length=100)
    input_tokens   = models.IntegerField(default=0)
    output_tokens  = models.IntegerField(default=0)
    total_tokens   = models.IntegerField(default=0)
    cost_usd       = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    response_time_ms = models.IntegerField(default=0)
    status         = models.CharField(max_length=20, default='success')
    error_message  = models.TextField(blank=True)

    # Optional context links
    user_id        = models.CharField(max_length=32, blank=True)
    requirement_id = models.CharField(max_length=32, blank=True)
    employee_id    = models.CharField(max_length=32, blank=True)
    analysis_id    = models.CharField(max_length=32, blank=True)

    created_at     = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'wf_token_audits'
        ordering = ['-created_at']
        indexes  = [models.Index(fields=['operation', 'created_at'])]

    @classmethod
    def calculate_cost(cls, input_tokens, output_tokens, model):
        """Return estimated cost in USD based on per-1k token rates."""
        key = next((k for k in cls.COST_PER_1K if k in model.lower()), None)
        if not key:
            return 0
        rates = cls.COST_PER_1K[key]
        return (input_tokens / 1000 * rates['input']) + (output_tokens / 1000 * rates['output'])

    def __str__(self):
        return f"{self.operation} | {self.model} | ${self.cost_usd:.6f}"


# ---------------------------------------------------------------------------
# BulkJob — tracks an overarching background batch (e.g. "Analyze 5 Candidates")
# ---------------------------------------------------------------------------

class BulkJob(models.Model):
    """
    Parent record for a batch AI analysis run.
    Created when HR clicks "Run Analysis" on a shortlist.
    HR Admins can navigate to /engine/jobs/ to see all historical batches.

    Django Pro pattern: state updated via explicit F() expressions inside the
    Celery worker (no signals) to prevent race conditions in concurrent tasks.
    """

    class Status(models.TextChoices):
        PENDING   = 'pending',   'Pending'
        RUNNING   = 'running',   'Running'
        DONE      = 'done',      'Done'
        FAILED    = 'failed',    'Failed'

    class OperationType(models.TextChoices):
        MATCH_ANALYSIS = 'match_analysis', 'Match Analysis'

    id            = models.CharField(primary_key=True, max_length=32, default=_uuid, editable=False)
    requirement   = models.ForeignKey(
        Requirement, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='bulk_jobs',
    )
    operation     = models.CharField(
        max_length=50, choices=OperationType.choices,
        default=OperationType.MATCH_ANALYSIS,
    )
    status        = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True,
    )
    total_items   = models.IntegerField(default=0)
    done_items    = models.IntegerField(default=0)
    failed_items  = models.IntegerField(default=0)

    requested_by  = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='bulk_jobs_requested',
    )
    created_at    = models.DateTimeField(auto_now_add=True)
    completed_at  = models.DateTimeField(null=True, blank=True)
    error_summary = models.TextField(blank=True)

    class Meta:
        db_table = 'wf_bulk_jobs'
        ordering = ['-created_at']
        indexes  = [
            models.Index(fields=['status', 'created_at']),
            models.Index(fields=['requirement', 'status']),
        ]

    def __str__(self):
        req = self.requirement.title if self.requirement else 'N/A'
        return f"BulkJob [{self.status}] {self.done_items}/{self.total_items} — {req}"

    @property
    def progress_pct(self) -> int:
        if not self.total_items:
            return 0
        return round((self.done_items + self.failed_items) / self.total_items * 100)

    @property
    def is_complete(self) -> bool:
        return self.done_items + self.failed_items >= self.total_items and self.total_items > 0


# ---------------------------------------------------------------------------
# BulkJobItem — per-candidate state within a BulkJob
# ---------------------------------------------------------------------------

class BulkJobItem(models.Model):
    """
    Individual processing unit within a BulkJob — one row per employee
    being analyzed. Updated at the Celery task level (not via signals).
    """

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        RUNNING = 'running', 'Running'
        DONE    = 'done',    'Done'
        FAILED  = 'failed',  'Failed'

    id          = models.CharField(primary_key=True, max_length=32, default=_uuid, editable=False)
    bulk_job    = models.ForeignKey(BulkJob, on_delete=models.CASCADE, related_name='items')
    employee    = models.ForeignKey(Employee, null=True, blank=True, on_delete=models.SET_NULL)
    analysis   = models.OneToOneField(
        'MatchAnalysis', null=True, blank=True,
        on_delete=models.SET_NULL, related_name='bulk_job_item',
    )
    status      = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDING, db_index=True,
    )
    error_msg   = models.TextField(blank=True)
    started_at  = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'wf_bulk_job_items'
        ordering = ['bulk_job', 'status']
        indexes  = [
            models.Index(fields=['bulk_job', 'status']),
        ]

    def __str__(self):
        emp = self.employee.full_name if self.employee else 'Unknown'
        return f"BulkJobItem [{self.status}] {emp} → {self.bulk_job_id}"
