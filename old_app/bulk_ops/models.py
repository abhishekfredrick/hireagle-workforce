import uuid
from django.db import models
from services.utils import generate_uuid


class BulkJob(models.Model):
    """Tracks bulk upload / analysis operations."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    job_code = models.CharField(max_length=20, unique=True)
    type = models.CharField(max_length=50)
    context = models.CharField(max_length=500, blank=True, default='')

    job = models.ForeignKey('jobs.Job', on_delete=models.SET_NULL, null=True, blank=True, related_name='bulk_jobs')

    status = models.CharField(max_length=20, default='queued')
    total_items = models.IntegerField(default=0)
    processed_items = models.IntegerField(default=0)
    failed_items = models.IntegerField(default=0)

    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='bulk_jobs', db_column='created_by')
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'bulk_jobs'
        ordering = ['-created_at']

    @staticmethod
    def generate_job_code():
        last = BulkJob.objects.order_by('-created_at').first()
        if last and last.job_code:
            try:
                num = int(last.job_code.replace('#BJ-', '')) + 1
            except ValueError:
                num = 1
        else:
            num = 1
        return f'#BJ-{num:04d}'

    def __str__(self):
        return f'{self.job_code} - {self.type}'


class BulkJobItem(models.Model):
    """Individual item within a bulk job."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    bulk_job = models.ForeignKey(BulkJob, on_delete=models.CASCADE, related_name='items')

    file_name = models.CharField(max_length=255, blank=True, default='')
    file_path = models.CharField(max_length=500, blank=True, default='')

    status = models.CharField(max_length=20, default='queued')
    message = models.TextField(blank=True, null=True)

    candidate = models.ForeignKey('candidates.Candidate', on_delete=models.SET_NULL, null=True, blank=True, related_name='bulk_job_items')
    analysis = models.ForeignKey('analytics.Analysis', on_delete=models.SET_NULL, null=True, blank=True, related_name='bulk_job_items')

    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'bulk_job_items'
        ordering = ['created_at']

    def __str__(self):
        return f'{self.file_name} ({self.status})'
