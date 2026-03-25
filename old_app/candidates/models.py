import uuid
from django.db import models
from services.utils import generate_uuid


class Candidate(models.Model):
    """Candidate profile with resume data."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    created_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='candidates', db_column='created_by')
    organization = models.ForeignKey('accounts.Organization', on_delete=models.SET_NULL, null=True, blank=True, related_name='candidates', db_column='organization_id')

    first_name = models.CharField(max_length=100, blank=True, default='')
    last_name = models.CharField(max_length=100, blank=True, default='')
    email = models.EmailField(max_length=255, blank=True, default='')
    phone = models.CharField(max_length=20, blank=True, default='')
    location = models.CharField(max_length=200, blank=True, default='')
    linkedin_url = models.CharField(max_length=500, blank=True, default='')
    github_url = models.CharField(max_length=500, blank=True, default='')
    portfolio_url = models.CharField(max_length=500, blank=True, default='')

    resume_file_path = models.CharField(max_length=500, blank=True, default='')
    resume_file_name = models.CharField(max_length=255, blank=True, default='')
    resume_upload_date = models.DateTimeField(null=True, blank=True)

    resume_text = models.TextField(blank=True, null=True)
    extracted_data = models.JSONField(default=dict, blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    email_hash = models.CharField(max_length=64, blank=True, default='')

    class Meta:
        db_table = 'candidates'
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.first_name} {self.last_name}'
