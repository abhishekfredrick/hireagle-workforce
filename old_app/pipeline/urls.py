from django.urls import path
from . import views
from . import api

urlpatterns = [
    # Page views
    path('pipeline', views.global_pipeline_view, name='global_pipeline'),
    path('pipeline/', views.global_pipeline_view, name='global_pipeline_slash'),
    path('jobs/<str:job_id>/pipeline', views.pipeline_board_view, name='pipeline_board'),
    path('jobs/<str:job_id>/pipeline/', views.pipeline_board_view, name='pipeline_board_slash'),

    # API: Pipeline board
    path('api/v1/jobs/<str:job_id>/pipeline/', api.pipeline_board, name='api_pipeline_board'),
    path('api/v1/jobs/<str:job_id>/pipeline', api.pipeline_board, name='api_pipeline_board_no_slash'),

    # API: Applications
    path('api/v1/jobs/<str:job_id>/pipeline/applications/', api.add_application, name='api_add_application'),
    path('api/v1/jobs/<str:job_id>/pipeline/applications', api.add_application, name='api_add_application_no_slash'),

    path('api/v1/pipeline/applications/<str:app_id>/', api.application_detail, name='api_application_detail'),
    path('api/v1/pipeline/applications/<str:app_id>', api.application_detail, name='api_application_detail_no_slash'),

    path('api/v1/pipeline/applications/<str:app_id>/move/', api.move_application, name='api_move_application'),
    path('api/v1/pipeline/applications/<str:app_id>/move', api.move_application, name='api_move_application_no_slash'),

    path('api/v1/pipeline/applications/<str:app_id>/comment/', api.add_comment, name='api_add_comment'),
    path('api/v1/pipeline/applications/<str:app_id>/comment', api.add_comment, name='api_add_comment_no_slash'),

    path('api/v1/pipeline/applications/<str:app_id>/remove/', api.remove_application, name='api_remove_application'),
    path('api/v1/pipeline/applications/<str:app_id>/remove', api.remove_application, name='api_remove_application_no_slash'),

    path('api/v1/pipeline/applications/<str:app_id>/ctc/', api.update_ctc, name='api_update_ctc'),
    path('api/v1/pipeline/applications/<str:app_id>/ctc', api.update_ctc, name='api_update_ctc_no_slash'),

    # API: Stages
    path('api/v1/jobs/<str:job_id>/pipeline/stages/', api.list_stages, name='api_list_stages'),
    path('api/v1/jobs/<str:job_id>/pipeline/stages', api.list_stages, name='api_list_stages_no_slash'),

    path('api/v1/jobs/<str:job_id>/pipeline/stages/create/', api.create_stage, name='api_create_stage'),
    path('api/v1/jobs/<str:job_id>/pipeline/stages/create', api.create_stage, name='api_create_stage_no_slash'),

    path('api/v1/pipeline/stages/<str:stage_id>/', api.delete_stage, name='api_delete_stage'),
    path('api/v1/pipeline/stages/<str:stage_id>', api.delete_stage, name='api_delete_stage_no_slash'),

    # API: Candidate pipeline history
    path('api/v1/candidates/<str:candidate_id>/pipeline-history/', api.candidate_pipeline_history, name='api_candidate_pipeline_history'),
    path('api/v1/candidates/<str:candidate_id>/pipeline-history', api.candidate_pipeline_history, name='api_candidate_pipeline_history_no_slash'),

    # API: Interviewer dashboard
    path('api/v1/interviewer/my-candidates/', api.interviewer_my_candidates, name='api_interviewer_my_candidates'),

    # API: Assign interviewer to stage
    path('api/v1/pipeline/stages/<str:stage_id>/assign-interviewer/', api.assign_stage_interviewer, name='api_assign_stage_interviewer'),
]
