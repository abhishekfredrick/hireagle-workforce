from django.contrib import admin
from .models import Job


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ('title', 'company', 'location', 'is_active', 'created_at')
    list_filter = ('is_active', 'is_archived', 'work_mode', 'employment_type')
    search_fields = ('title', 'company', 'department')
    ordering = ('-created_at',)
