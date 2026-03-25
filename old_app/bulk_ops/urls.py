from django.urls import path
from . import views
from . import api

urlpatterns = [
    # Page views
    path('import', views.bulk_jobs_list, name='bulk_jobs_list'),
    path('import/<str:bulk_job_id>', views.bulk_job_detail, name='bulk_job_detail'),
    # API endpoints (both with and without trailing slash)
    path('api/v1/bulk-jobs', api.bulk_jobs_list_api, name='api_bulk_jobs_list'),
    path('api/v1/bulk-jobs/', api.bulk_jobs_list_api, name='api_bulk_jobs_list_slash'),
    path('api/v1/bulk-jobs/candidates', api.bulk_upload_candidates, name='api_bulk_upload'),
    path('api/v1/bulk-jobs/candidates/', api.bulk_upload_candidates, name='api_bulk_upload_slash'),
    path('api/v1/bulk-jobs/analyses', api.bulk_analyze, name='api_bulk_analyze'),
    path('api/v1/bulk-jobs/analyses/', api.bulk_analyze, name='api_bulk_analyze_slash'),
    path('api/v1/bulk-jobs/<str:bulk_job_id>', api.bulk_job_detail_api, name='api_bulk_job_detail'),
    path('api/v1/bulk-jobs/<str:bulk_job_id>/', api.bulk_job_detail_api, name='api_bulk_job_detail_slash'),
    path('api/v1/bulk-jobs/<str:bulk_job_id>/retry', api.retry_failed_items, name='api_bulk_retry'),
    path('api/v1/bulk-jobs/<str:bulk_job_id>/retry/', api.retry_failed_items, name='api_bulk_retry_slash'),
]
