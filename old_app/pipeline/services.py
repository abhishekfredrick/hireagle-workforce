"""Pipeline business logic — stage seeding, application creation, moves."""
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from .models import PipelineStage, Application, StageTransition


# Default stages seeded on first pipeline access for a job
DEFAULT_STAGES = [
    {'name': 'Screening',  'slug': 'screening',  'order': 0, 'color': '#8b5cf6', 'is_terminal': False},
    {'name': 'Interview',  'slug': 'interview',   'order': 1, 'color': '#f59e0b', 'is_terminal': False},
    {'name': 'Offer',      'slug': 'offer',       'order': 2, 'color': '#10b981', 'is_terminal': False},
    {'name': 'Hired',      'slug': 'hired',       'order': 3, 'color': '#059669', 'is_terminal': True},
    {'name': 'Rejected',   'slug': 'rejected',    'order': 4, 'color': '#ef4444', 'is_terminal': True},
]


def ensure_default_stages(job):
    """Create default pipeline stages for a job if none exist yet."""
    if PipelineStage.objects.filter(job=job).exists():
        return PipelineStage.objects.filter(job=job).select_related('assigned_interviewer').order_by('order')

    stages = []
    for s in DEFAULT_STAGES:
        stages.append(PipelineStage.objects.create(job=job, **s))
    return stages


def get_or_create_screening_stage(job):
    """Return the Screening stage for a job, creating defaults if needed."""
    ensure_default_stages(job)
    stage = PipelineStage.objects.filter(job=job, slug='screening').first()
    return stage


def add_to_pipeline(job, candidate, analysis, user):
    """
    Add a candidate to the pipeline at the Screening stage.
    Returns (application, created) tuple.
    """
    existing = Application.objects.filter(job=job, candidate=candidate).first()
    if existing:
        return existing, False

    screening_stage = get_or_create_screening_stage(job)

    application = Application.objects.create(
        job=job,
        candidate=candidate,
        analysis=analysis,
        current_stage=screening_stage,
        moved_by=user,
    )

    # Record the initial transition
    StageTransition.objects.create(
        application=application,
        from_stage=None,
        to_stage=screening_stage,
        moved_by=user,
        notes='Entered pipeline via screening selection.',
    )

    return application, True


def move_application(application, to_stage, user, notes=''):
    """Move an application to a new stage and record the transition."""
    from_stage = application.current_stage

    application.current_stage = to_stage
    application.moved_by = user
    application.save(update_fields=['current_stage', 'moved_by', 'updated_at'])

    transition = StageTransition.objects.create(
        application=application,
        from_stage=from_stage,
        to_stage=to_stage,
        moved_by=user,
        notes=notes,
    )

    return transition


def add_comment(application, user, notes):
    """Add a comment to the current stage without moving."""
    transition = StageTransition.objects.create(
        application=application,
        from_stage=application.current_stage,
        to_stage=application.current_stage,
        moved_by=user,
        notes=notes,
    )
    return transition


def add_custom_stage(job, name, order, color='#6366f1'):
    """Add a custom pipeline stage for a job."""
    ensure_default_stages(job)
    slug = slugify(name)
    # Ensure unique slug per job
    base_slug = slug
    counter = 1
    while PipelineStage.objects.filter(job=job, slug=slug).exists():
        slug = f'{base_slug}-{counter}'
        counter += 1

    # Shift existing stages at or after this order
    PipelineStage.objects.filter(job=job, order__gte=order).update(
        order=models.F('order') + 1
    )

    stage = PipelineStage.objects.create(
        job=job,
        name=name,
        slug=slug,
        order=order,
        color=color,
        is_terminal=False,
    )
    return stage
