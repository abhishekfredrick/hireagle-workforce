from django.urls import path
from . import views
from . import api

urlpatterns = [
    # Page views
    path('candidates', views.candidates_list, name='candidates_list'),
    path('candidates/<str:candidate_id>', views.candidate_detail, name='candidate_detail'),
    # API endpoints — IMPORTANT: specific paths must come before generic <str:candidate_id>
    path('api/v1/candidates', api.candidates_list_api, name='api_candidates_list'),
    path('api/v1/candidates/', api.candidates_list_api, name='api_candidates_list_slash'),
    # /resume must be declared BEFORE /<str:candidate_id> or Django matches it as an ID
    path('api/v1/candidates/resume', api.candidates_list_api, name='api_candidates_resume'),
    path('api/v1/candidates/resume/', api.candidates_list_api, name='api_candidates_resume_slash'),
    path('api/v1/candidates/<str:candidate_id>', api.candidate_detail_api, name='api_candidate_detail'),
    path('api/v1/candidates/<str:candidate_id>/', api.candidate_detail_api, name='api_candidate_detail_slash'),
    path('api/v1/candidates/<str:candidate_id>/resume', api.get_resume, name='api_get_resume'),
    path('api/v1/candidates/<str:candidate_id>/resume/', api.get_resume, name='api_get_resume_slash'),
]
