from django.urls import path
from . import views
from . import api

urlpatterns = [
    # Page views
    path('jobs/new', views.job_create, name='job_create'),
    path('jobs/<str:job_id>', views.job_detail, name='job_detail'),
    path('requirements', views.requirements_view, name='requirements'),
    # API endpoints (both with and without trailing slash for robustness)
    path('api/v1/jobs', api.jobs_list, name='api_jobs_list'),
    path('api/v1/jobs/', api.jobs_list, name='api_jobs_list_slash'),
    path('api/v1/jobs/<str:job_id>', api.job_detail, name='api_job_detail'),
    path('api/v1/jobs/<str:job_id>/', api.job_detail, name='api_job_detail_slash'),
    path('api/v1/jobs/<str:job_id>/analyses', api.job_analyses, name='api_job_analyses'),
    path('api/v1/jobs/<str:job_id>/analyses/', api.job_analyses, name='api_job_analyses_slash'),
    path('api/v1/jobs/<str:job_id>/analyses/<str:candidate_id>', api.check_analysis_exists, name='api_check_analysis'),
    path('api/v1/jobs/<str:job_id>/analyses/<str:candidate_id>/', api.check_analysis_exists, name='api_check_analysis_slash'),
    path('api/v1/jobs/<str:job_id>/interviewers/', api.job_interviewers, name='api_job_interviewers'),
    path('api/v1/jobs/<str:job_id>/interviewers', api.job_interviewers, name='api_job_interviewers_no_slash'),
]
