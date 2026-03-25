from django.urls import path
from . import views
from . import api

urlpatterns = [
    # Page view
    path('agent', views.agent_chat, name='agent_chat'),
    # API endpoints (both with and without trailing slash)
    path('api/v1/agent/chat', api.chat, name='api_agent_chat'),
    path('api/v1/agent/chat/', api.chat, name='api_agent_chat_slash'),
    path('api/v1/agent/reset', api.reset_conversation, name='api_agent_reset'),
    path('api/v1/agent/reset/', api.reset_conversation, name='api_agent_reset_slash'),
]
