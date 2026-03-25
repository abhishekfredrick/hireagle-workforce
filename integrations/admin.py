from django.contrib import admin
from .models import IntegrationConfig, SyncLog


@admin.register(IntegrationConfig)
class IntegrationConfigAdmin(admin.ModelAdmin):
    list_display  = ('provider', 'status', 'last_connected_at', 'updated_at')
    list_filter   = ('provider', 'status')
    readonly_fields = ('id', 'created_at', 'updated_at', 'last_connected_at')
    search_fields = ('provider',)


@admin.register(SyncLog)
class SyncLogAdmin(admin.ModelAdmin):
    list_display  = ('integration', 'result', 'files_found', 'files_ok', 'files_failed', 'started_at')
    list_filter   = ('result', 'integration__provider')
    readonly_fields = ('started_at', 'finished_at')
