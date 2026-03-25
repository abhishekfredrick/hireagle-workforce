from django.contrib import admin
from .models import PipelineStage, Application, StageTransition


@admin.register(PipelineStage)
class PipelineStageAdmin(admin.ModelAdmin):
    list_display = ('name', 'job', 'order', 'is_terminal', 'created_at')
    list_filter = ('is_terminal',)
    ordering = ('job', 'order')


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ('candidate', 'job', 'current_stage', 'is_active', 'entered_pipeline_at')
    list_filter = ('is_active', 'current_stage')
    search_fields = ('candidate__first_name', 'candidate__last_name', 'candidate__email')


@admin.register(StageTransition)
class StageTransitionAdmin(admin.ModelAdmin):
    list_display = ('application', 'from_stage', 'to_stage', 'moved_by', 'created_at')
    list_filter = ('to_stage',)
    readonly_fields = ('created_at',)
