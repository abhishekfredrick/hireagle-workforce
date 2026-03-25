"""workforce app URL patterns."""
from django.urls import path
from workforce import views

app_name = 'workforce'

urlpatterns = [
    path('',                                views.dashboard,               name='dashboard'),
    path('requirements/',                   views.requirement_list,        name='requirement_list'),
    path('requirements/new/',               views.requirement_create,      name='requirement_create'),
    path('requirements/<str:pk>/',          views.requirement_detail,      name='requirement_detail'),
    path('requirements/<str:requirement_pk>/find-candidates/', views.find_candidates, name='find_candidates'),
    path('employees/',                      views.employee_list,           name='employee_list'),
    path('employees/new/',                  views.employee_create_form,    name='employee_create'),
    path('employees/upload/',               views.employee_upload,         name='employee_upload'),
    path('employees/manual/',               views.employee_create_manual,  name='employee_create_manual'),
    path('employees/<str:pk>/',             views.employee_detail,         name='employee_detail'),
    path('employees/<str:pk>/reprocess/',   views.employee_reprocess,      name='employee_reprocess'),
    path('employees/<str:pk>/delete/',      views.employee_delete,         name='employee_delete'),
    path('api/skills/autocomplete/',        views.skill_autocomplete,      name='skill_autocomplete'),
]
