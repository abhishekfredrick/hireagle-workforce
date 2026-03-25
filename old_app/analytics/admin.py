from django.contrib import admin
from .models import Analysis, InterviewQuestion, TokenAudit


@admin.register(Analysis)
class AnalysisAdmin(admin.ModelAdmin):
    list_display = ('id', 'job', 'candidate', 'overall_score', 'is_suitable', 'created_at')
    list_filter = ('is_suitable', 'ai_model_used')
    ordering = ('-created_at',)


@admin.register(InterviewQuestion)
class InterviewQuestionAdmin(admin.ModelAdmin):
    list_display = ('id', 'analysis', 'total_questions', 'is_customized', 'created_at')
    list_filter = ('is_customized',)
    ordering = ('-created_at',)


@admin.register(TokenAudit)
class TokenAuditAdmin(admin.ModelAdmin):
    list_display = ('operation', 'model', 'total_tokens', 'cost_usd', 'status', 'created_at')
    list_filter = ('model', 'status')
    search_fields = ('operation',)
    ordering = ('-created_at',)
