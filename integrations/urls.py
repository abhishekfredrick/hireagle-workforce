from django.urls import path
from . import views

app_name = 'integrations'

urlpatterns = [
    # Main Settings Hub
    path('settings/',                                      views.settings_hub,               name='hub'),
    
    # Specific Config Pages
    path('settings/integrations/sharepoint/',              views.sharepoint_config,          name='sharepoint_config'),
    
    # API / Action endpoints
    path('settings/integrations/sharepoint/connect/',         views.connect_sharepoint,          name='sharepoint_connect'),
    path('settings/integrations/sharepoint/validate-folder/', views.validate_sharepoint_folder,  name='sharepoint_validate_folder'),
    path('settings/integrations/sharepoint/disconnect/',      views.disconnect_sharepoint,       name='sharepoint_disconnect'),
    path('settings/integrations/sharepoint/sync/',            views.trigger_sharepoint_sync,     name='sharepoint_sync'),
    path('settings/integrations/sharepoint/sync/status/',     views.sync_status,                 name='sharepoint_sync_status'),
]
