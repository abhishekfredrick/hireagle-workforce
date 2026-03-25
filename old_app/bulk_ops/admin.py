from django.contrib import admin
from .models import BulkJob, BulkJobItem


@admin.register(BulkJob)
class BulkJobAdmin(admin.ModelAdmin):
    list_display = ('job_code', 'type', 'status', 'total_items', 'processed_items', 'failed_items', 'created_at')
    list_filter = ('type', 'status')
    search_fields = ('job_code',)
    ordering = ('-created_at',)


@admin.register(BulkJobItem)
class BulkJobItemAdmin(admin.ModelAdmin):
    list_display = ('file_name', 'status', 'bulk_job', 'processed_at')
    list_filter = ('status',)
    ordering = ('-created_at',)
