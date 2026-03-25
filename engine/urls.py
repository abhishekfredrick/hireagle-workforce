"""engine app URL patterns."""
from django.urls import path
from engine import views

app_name = 'engine'

urlpatterns = [
    # API endpoints (called by Alpine.js via fetch)
    path('api/find-candidates/<str:requirement_pk>/', views.api_find_candidates,  name='api_find_candidates'),
    path('api/run-analysis/',                         views.api_run_analysis,      name='api_run_analysis'),
    path('api/analysis-status/<str:requirement_pk>/', views.api_analysis_status,   name='api_analysis_status'),
    # Results: transient overview (from find_candidates flow)
    path('results/<str:requirement_pk>/',             views.analysis_results,      name='analysis_results'),
    # Individual candidate deep-dive
    path('analysis/<str:match_id>/',                  views.analysis_detail,       name='analysis_detail'),
    # Bulk Job admin dashboard
    path('jobs/',                                     views.bulk_job_list,         name='bulk_job_list'),
    path('jobs/<str:job_id>/',                        views.bulk_job_detail,       name='bulk_job_detail'),
]
