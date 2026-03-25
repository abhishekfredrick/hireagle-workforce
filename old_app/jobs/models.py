import uuid
from django.db import models
from services.utils import generate_uuid


class Job(models.Model):
    """Job description model."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='jobs', db_column='created_by')
    organization = models.ForeignKey('accounts.Organization', on_delete=models.SET_NULL, null=True, blank=True, related_name='jobs', db_column='organization_id')

    title = models.CharField(max_length=200)
    company = models.CharField(max_length=200, blank=True, default='')
    department = models.CharField(max_length=100, blank=True, default='')
    location = models.CharField(max_length=200, blank=True, default='')
    work_mode = models.CharField(max_length=50, blank=True, default='')
    employment_type = models.CharField(max_length=50, blank=True, default='')

    experience_min = models.IntegerField(null=True, blank=True)
    experience_max = models.IntegerField(null=True, blank=True)
    seniority_level = models.CharField(max_length=50, blank=True, default='')

    original_jd_text = models.TextField(blank=True, null=True)
    original_jd_file_path = models.CharField(max_length=500, blank=True, default='')
    enhanced_jd_json = models.JSONField(default=dict, blank=True, null=True)

    salary_min = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    salary_max = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    currency = models.CharField(max_length=10, default='USD')

    is_active = models.BooleanField(default=True)
    is_archived = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    version = models.IntegerField(default=1)

    class Meta:
        db_table = 'jobs'
        ordering = ['-created_at']

    def __str__(self):
        return self.title
