from django.urls import path
from . import views

urlpatterns = [
    # Pages
    path('', views.dashboard, name='dashboard'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('signup/', views.signup_view, name='signup'),
    path('onboarding/', views.onboarding_view, name='onboarding'),
    path('profile/', views.profile_view, name='profile'),
    path('settings/', views.settings_view, name='settings'),
    path('my-interviews/', views.interviewer_dashboard_view, name='interviewer_dashboard'),
    path('accept-invite/<str:token>/', views.accept_invite_view, name='accept_invite'),

    # Profile APIs
    path('api/v1/profile/', views.profile_api, name='profile_api'),
    path('api/v1/profile/password/', views.change_password_api, name='change_password_api'),

    # User Management APIs
    path('api/v1/users/', views.users_list_api, name='users_list_api'),
    path('api/v1/users/create/', views.user_create_api, name='user_create_api'),
    path('api/v1/users/<str:user_id>/', views.user_detail_api, name='user_detail_api'),
    path('api/v1/interviewers/', views.interviewers_list_api, name='interviewers_list_api'),

    # Invite APIs
    path('api/v1/organizations/invites/', views.create_invite_api, name='create_invite_api'),
    path('api/v1/organizations/invites/list/', views.invites_list_api, name='invites_list_api'),

    # Onboarding API
    path('api/v1/onboarding/complete/', views.onboarding_complete_api, name='onboarding_complete_api'),

    # Settings tabs APIs
    path('api/v1/subscription/', views.subscription_info_api, name='subscription_info_api'),
    path('api/v1/ai-audit-log/', views.ai_audit_log_api, name='ai_audit_log_api'),

    # Navbar badge API
    path('api/v1/analysis-count/', views.analysis_count_api, name='analysis_count_api'),
]
