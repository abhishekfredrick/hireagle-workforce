from django.db import models
from services.utils import generate_uuid


class PipelineStage(models.Model):
    """Configurable hiring pipeline stage per job."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    job = models.ForeignKey('jobs.Job', on_delete=models.CASCADE, related_name='pipeline_stages')

    name = models.CharField(max_length=100)
    slug = models.SlugField(max_length=100)
    order = models.IntegerField(default=0)
    color = models.CharField(max_length=7, default='#6366f1')
    is_terminal = models.BooleanField(default=False)
    assigned_interviewer = models.ForeignKey(
        'accounts.User', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='assigned_stages', db_column='assigned_interviewer_id'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'pipeline_stages'
        ordering = ['order']
        unique_together = [('job', 'slug')]

    def __str__(self):
        return f'{self.name} (Job: {self.job_id})'


class Application(models.Model):
    """Links a candidate to a job with pipeline stage tracking."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    job = models.ForeignKey('jobs.Job', on_delete=models.CASCADE, related_name='applications')
    candidate = models.ForeignKey('candidates.Candidate', on_delete=models.CASCADE, related_name='applications')
    analysis = models.ForeignKey('analytics.Analysis', on_delete=models.SET_NULL, null=True, blank=True, related_name='application')
    current_stage = models.ForeignKey(PipelineStage, on_delete=models.SET_NULL, null=True, blank=True, related_name='applications')

    entered_pipeline_at = models.DateTimeField(auto_now_add=True)
    moved_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='pipeline_moves', db_column='moved_by')
    notes = models.TextField(blank=True, null=True)
    is_active = models.BooleanField(default=True)

    current_ctc = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    expected_ctc = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    NOTICE_PERIOD_CHOICES = [
        ('immediate', 'Immediate'),
        ('less_than_10', 'Less than 10 days'),
        ('less_than_20', 'Less than 20 days'),
        ('1_month', '1 Month'),
        ('2_months', '2 Months'),
        ('3_months', '3 Months'),
    ]
    notice_period = models.CharField(max_length=20, choices=NOTICE_PERIOD_CHOICES, null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'pipeline_applications'
        ordering = ['-entered_pipeline_at']
        unique_together = [('job', 'candidate')]

    def __str__(self):
        return f'{self.candidate} → {self.job} ({self.current_stage})'


class StageTransition(models.Model):
    """Audit trail for every stage change and comment."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name='transitions')
    from_stage = models.ForeignKey(PipelineStage, on_delete=models.SET_NULL, null=True, blank=True, related_name='transitions_from')
    to_stage = models.ForeignKey(PipelineStage, on_delete=models.SET_NULL, null=True, blank=True, related_name='transitions_to')
    moved_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='stage_transitions', db_column='moved_by')
    notes = models.TextField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'pipeline_transitions'
        ordering = ['-created_at']

    def __str__(self):
        from_name = self.from_stage.name if self.from_stage else 'Entry'
        to_name = self.to_stage.name if self.to_stage else '—'
        return f'{from_name} → {to_name}'
