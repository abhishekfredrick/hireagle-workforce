import uuid
from django.db import models
from services.utils import generate_uuid


class Analysis(models.Model):
    """Resume analysis results."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    job = models.ForeignKey('jobs.Job', on_delete=models.CASCADE, related_name='analyses')
    candidate = models.ForeignKey('candidates.Candidate', on_delete=models.CASCADE, related_name='analyses')
    analyzed_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='analyses', db_column='analyzed_by')

    overall_score = models.DecimalField(max_digits=5, decimal_places=2)
    is_suitable = models.BooleanField(null=True, blank=True)

    technical_skills_score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    soft_skills_score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    experience_score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    education_score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    domain_knowledge_score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    project_relevance_score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)

    skill_matches = models.JSONField(default=dict, blank=True, null=True)
    analytics_data = models.JSONField(default=dict, blank=True, null=True)

    strengths = models.JSONField(default=list, blank=True, null=True)
    gaps = models.JSONField(default=list, blank=True, null=True)
    recommendation_summary = models.TextField(blank=True, null=True)
    talking_points = models.JSONField(default=list, blank=True, null=True)

    ai_model_used = models.CharField(max_length=50, blank=True, default='')
    processing_time_seconds = models.IntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'analyses'
        ordering = ['-created_at']

    def __str__(self):
        return f'Analysis {self.id}'


class InterviewQuestion(models.Model):
    """Generated interview questions for an analysis."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    analysis = models.OneToOneField(Analysis, on_delete=models.CASCADE, related_name='questions')

    questions_json = models.JSONField()

    total_questions = models.IntegerField(null=True, blank=True)
    estimated_time_minutes = models.IntegerField(null=True, blank=True)

    is_customized = models.BooleanField(default=False)
    customized_by = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='customized_questions', db_column='customized_by')
    customization_notes = models.TextField(blank=True, null=True)

    ai_model_used = models.CharField(max_length=50, blank=True, default='')
    generation_time_seconds = models.IntegerField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'interview_questions'

    def __str__(self):
        return f'Questions for Analysis {self.analysis_id}'


class TokenAudit(models.Model):
    """Tracks AI token usage and costs."""

    MODEL_PRICING = {
        'claude-opus-4-6':    {'input': 5.0, 'output': 25.0},
        'claude-opus-4-5':    {'input': 5.0, 'output': 25.0},
        'claude-opus-4-1':    {'input': 15.0, 'output': 75.0},
        'claude-opus-4':      {'input': 15.0, 'output': 75.0},
        'claude-sonnet-4-5':  {'input': 3.0, 'output': 15.0},
        'claude-sonnet-4':    {'input': 3.0, 'output': 15.0},
        'claude-sonnet-4-20250514': {'input': 3.0, 'output': 15.0},
        'claude-sonnet-3-7':  {'input': 3.0, 'output': 15.0},
        'claude-haiku-4-5':   {'input': 1.0, 'output': 5.0},
        # Gemini models (fallback)
        'gemini-3-flash-preview': {'input': 0.15, 'output': 0.60},
        'gemini/gemini-3-flash-preview': {'input': 0.15, 'output': 0.60},
        'gemini-2.0-flash':   {'input': 0.10, 'output': 0.40},
        'gemini-1.5-pro':     {'input': 1.25, 'output': 5.00},
    }

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    operation = models.CharField(max_length=100)
    model = models.CharField(max_length=50)
    input_tokens = models.IntegerField(default=0)
    output_tokens = models.IntegerField(default=0)
    total_tokens = models.IntegerField(default=0)
    response_time_ms = models.IntegerField(null=True, blank=True)
    cost_usd = models.DecimalField(max_digits=10, decimal_places=6, default=0)
    status = models.CharField(max_length=20, default='success')
    error_message = models.TextField(blank=True, null=True)

    user = models.ForeignKey('accounts.User', on_delete=models.SET_NULL, null=True, blank=True, related_name='token_audits')
    job = models.ForeignKey('jobs.Job', on_delete=models.SET_NULL, null=True, blank=True, related_name='token_audits')
    candidate = models.ForeignKey('candidates.Candidate', on_delete=models.SET_NULL, null=True, blank=True, related_name='token_audits')
    analysis = models.ForeignKey(Analysis, on_delete=models.SET_NULL, null=True, blank=True, related_name='token_audits')

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'token_audit'
        ordering = ['-created_at']

    @staticmethod
    def calculate_cost(input_tokens, output_tokens, model):
        rates = TokenAudit.MODEL_PRICING.get(model, {'input': 3.0, 'output': 15.0})
        cost = (input_tokens / 1_000_000 * rates['input']) + \
               (output_tokens / 1_000_000 * rates['output'])
        return round(cost, 6)

    def __str__(self):
        return f'{self.operation} ({self.model})'
