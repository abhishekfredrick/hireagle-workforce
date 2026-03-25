"""accounts app URL patterns for the Workforce Intelligence Platform."""
from django.urls import path
from accounts import views_wf as views

app_name = 'accounts'

urlpatterns = [
    path('login/',  views.login_view,  name='login'),
    path('logout/', views.logout_view, name='logout'),
]
