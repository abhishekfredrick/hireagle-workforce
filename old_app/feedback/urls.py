from django.urls import path
from . import api

urlpatterns = [
    path('api/v1/feedback', api.submit_feedback, name='api_feedback'),
    path('api/v1/feedback/', api.submit_feedback, name='api_feedback_slash'),
]
