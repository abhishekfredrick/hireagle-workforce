from django.urls import path
from . import views
from . import api

urlpatterns = [
    # Page views
    path('analysis/<str:analysis_id>', views.analysis_detail, name='analysis_detail'),
    path('interview-questions/<str:questions_id>', views.interview_questions, name='interview_questions'),
    path('token-audit', views.token_audit, name='token_audit'),
    # API endpoints (both with and without trailing slash)
    path('api/v1/analyze', api.analyze_candidate, name='api_analyze'),
    path('api/v1/analyze/', api.analyze_candidate, name='api_analyze_slash'),
    # Also register /analyses (POST) as an alias — the job detail JS uses this URL
    path('api/v1/analyses', api.analyze_candidate, name='api_analyses_create'),
    path('api/v1/analyses/', api.analyze_candidate, name='api_analyses_create_slash'),
    path('api/v1/analyses/<str:analysis_id>', api.get_analysis, name='api_get_analysis'),
    path('api/v1/analyses/<str:analysis_id>/', api.get_analysis, name='api_get_analysis_slash'),
    path('api/v1/interview-questions', api.generate_questions, name='api_generate_questions'),
    path('api/v1/interview-questions/', api.generate_questions, name='api_generate_questions_slash'),
    path('api/v1/interview-questions/<str:questions_id>', api.get_questions, name='api_get_questions'),
    path('api/v1/interview-questions/<str:questions_id>/', api.get_questions, name='api_get_questions_slash'),
    path('api/v1/token-audit', api.get_token_audit, name='api_token_audit'),
    path('api/v1/token-audit/', api.get_token_audit, name='api_token_audit_slash'),
    path('api/v1/token-audit/users', api.get_audit_users, name='api_audit_users'),
    path('api/v1/token-audit/users/', api.get_audit_users, name='api_audit_users_slash'),
]
