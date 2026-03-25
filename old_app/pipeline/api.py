"""Pipeline API views."""
import json
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
from django.views.decorators.csrf import csrf_exempt

from jobs.models import Job
from candidates.models import Candidate
from analytics.models import Analysis
from accounts.models import Role
from accounts.permissions import require_role
from .models import PipelineStage, Application, StageTransition
from . import services


def _format_dt(dt):
    return dt.isoformat() if dt else None


def _serialize_application(app):
    """Serialize an Application for API responses."""
    return {
        'id': str(app.id),
        'job_id': str(app.job_id),
        'candidate_id': str(app.candidate_id),
        'candidate_name': f'{app.candidate.first_name} {app.candidate.last_name}' if app.candidate else 'Unknown',
        'candidate_email': app.candidate.email if app.candidate else None,
        'candidate_current_role': (
            app.candidate.extracted_data.get('work_experience', [{}])[0].get('title')
            if app.candidate and app.candidate.extracted_data and app.candidate.extracted_data.get('work_experience')
            else None
        ),
        'analysis_id': str(app.analysis_id) if app.analysis_id else None,
        'overall_score': float(app.analysis.overall_score) if app.analysis else None,
        'is_suitable': app.analysis.is_suitable if app.analysis else None,
        'current_stage_id': str(app.current_stage_id) if app.current_stage_id else None,
        'current_stage_name': app.current_stage.name if app.current_stage else None,
        'is_active': app.is_active,
        'entered_pipeline_at': _format_dt(app.entered_pipeline_at),
        'moved_by_name': f'{app.moved_by.first_name} {app.moved_by.last_name}' if app.moved_by else None,
        'notes': app.notes,
        'current_ctc': float(app.current_ctc) if app.current_ctc else None,
        'expected_ctc': float(app.expected_ctc) if app.expected_ctc else None,
        'notice_period': app.notice_period or None,
        'notice_period_display': app.get_notice_period_display() if app.notice_period else None,
        'updated_at': _format_dt(app.updated_at),
    }


def _serialize_transition(t):
    """Serialize a StageTransition."""
    return {
        'id': str(t.id),
        'from_stage_name': t.from_stage.name if t.from_stage else None,
        'from_stage_color': t.from_stage.color if t.from_stage else None,
        'to_stage_name': t.to_stage.name if t.to_stage else None,
        'to_stage_color': t.to_stage.color if t.to_stage else None,
        'moved_by_name': f'{t.moved_by.first_name} {t.moved_by.last_name}' if t.moved_by else None,
        'notes': t.notes,
        'created_at': _format_dt(t.created_at),
        'is_comment_only': (
            t.from_stage_id == t.to_stage_id if t.from_stage_id and t.to_stage_id else False
        ),
    }


# ─── Pipeline Board ────────────────────────────────────────────
@login_required
@require_http_methods(["GET"])
def pipeline_board(request, job_id):
    """Get all stages + applications for the Kanban board."""
    try:
        job = Job.objects.get(pk=job_id)
        stages = services.ensure_default_stages(job)

        stages_data = []
        for stage in stages:
            apps = Application.objects.filter(
                job=job, current_stage=stage, is_active=True
            ).select_related('candidate', 'analysis', 'moved_by').order_by('-updated_at')

            stages_data.append({
                'id': str(stage.id),
                'name': stage.name,
                'slug': stage.slug,
                'order': stage.order,
                'color': stage.color,
                'is_terminal': stage.is_terminal,
                'assigned_interviewer': {
                    'id': stage.assigned_interviewer_id,
                    'name': stage.assigned_interviewer.full_name,
                } if stage.assigned_interviewer_id else None,
                'applications': [_serialize_application(a) for a in apps],
                'count': apps.count(),
            })

        total = Application.objects.filter(job=job, is_active=True).count()

        return JsonResponse({
            'status': 'success',
            'data': {
                'stages': stages_data,
                'total_applications': total,
            }
        })
    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Job not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Add to Pipeline ───────────────────────────────────────────
@login_required
@require_role('admin', 'hr')
@require_http_methods(["POST"])
def add_application(request, job_id):
    """Add a candidate to the pipeline at Screening stage."""
    try:
        data = json.loads(request.body)
        candidate_id = data.get('candidate_id')
        analysis_id = data.get('analysis_id')

        if not candidate_id:
            return JsonResponse({'status': 'error', 'error': 'candidate_id is required'}, status=400)

        job = Job.objects.get(pk=job_id)
        candidate = Candidate.objects.get(pk=candidate_id)
        analysis = None
        if analysis_id:
            analysis = Analysis.objects.filter(pk=analysis_id).first()

        application, created = services.add_to_pipeline(job, candidate, analysis, request.user)

        return JsonResponse({
            'status': 'success',
            'created': created,
            'data': _serialize_application(application),
        }, status=201 if created else 200)

    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Job not found'}, status=404)
    except Candidate.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Candidate not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Move Application ──────────────────────────────────────────
@login_required
@require_role('admin', 'hr')
@require_http_methods(["PATCH", "POST"])
def move_application(request, app_id):
    """Move an application to a different stage."""
    try:
        data = json.loads(request.body)
        to_stage_id = data.get('to_stage_id')
        notes = data.get('notes', '')

        if not to_stage_id:
            return JsonResponse({'status': 'error', 'error': 'to_stage_id is required'}, status=400)

        application = Application.objects.select_related(
            'candidate', 'analysis', 'current_stage', 'moved_by'
        ).get(pk=app_id)

        to_stage = PipelineStage.objects.get(pk=to_stage_id)

        transition = services.move_application(application, to_stage, request.user, notes)
        application.refresh_from_db()

        return JsonResponse({
            'status': 'success',
            'data': _serialize_application(application),
            'transition': _serialize_transition(transition),
        })
    except Application.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Application not found'}, status=404)
    except PipelineStage.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Stage not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Application Detail + Timeline ─────────────────────────────
@login_required
@require_http_methods(["GET"])
def application_detail(request, app_id):
    """Get application detail with full transition timeline."""
    try:
        application = Application.objects.select_related(
            'candidate', 'analysis', 'current_stage', 'moved_by', 'job'
        ).get(pk=app_id)

        transitions = StageTransition.objects.filter(
            application=application
        ).select_related('from_stage', 'to_stage', 'moved_by').order_by('created_at')

        return JsonResponse({
            'status': 'success',
            'data': {
                **_serialize_application(application),
                'job_title': application.job.title if application.job else None,
                'job_company': application.job.company if application.job else None,
                'timeline': [_serialize_transition(t) for t in transitions],
            }
        })
    except Application.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Application not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Add Comment ────────────────────────────────────────────────
@login_required
@require_http_methods(["POST"])
def add_comment(request, app_id):
    """Add a comment to the current stage without moving."""
    try:
        data = json.loads(request.body)
        notes = data.get('notes', '').strip()
        if not notes:
            return JsonResponse({'status': 'error', 'error': 'notes is required'}, status=400)

        application = Application.objects.select_related('current_stage').get(pk=app_id)
        transition = services.add_comment(application, request.user, notes)

        return JsonResponse({
            'status': 'success',
            'data': _serialize_transition(transition),
        })
    except Application.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Application not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Remove from Pipeline ──────────────────────────────────────
@login_required
@require_role('admin', 'hr')
@require_http_methods(["DELETE"])
def remove_application(request, app_id):
    """Remove (deactivate) an application from the pipeline."""
    try:
        application = Application.objects.get(pk=app_id)
        application.is_active = False
        application.save(update_fields=['is_active', 'updated_at'])

        return JsonResponse({'status': 'success', 'message': 'Application removed from pipeline.'})
    except Application.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Application not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Update CTC ─────────────────────────────────────────────────
@login_required
@require_role('admin', 'hr')
@require_http_methods(["PATCH", "POST"])
def update_ctc(request, app_id):
    """Update current and expected CTC for an application."""
    try:
        data = json.loads(request.body)
        application = Application.objects.get(pk=app_id)

        current_ctc = data.get('current_ctc')
        expected_ctc = data.get('expected_ctc')

        update_fields = ['updated_at']
        if current_ctc is not None:
            application.current_ctc = current_ctc if current_ctc != '' else None
            update_fields.append('current_ctc')
        if expected_ctc is not None:
            application.expected_ctc = expected_ctc if expected_ctc != '' else None
            update_fields.append('expected_ctc')

        notice_period = data.get('notice_period')
        if notice_period is not None:
            application.notice_period = notice_period if notice_period != '' else None
            update_fields.append('notice_period')

        application.save(update_fields=update_fields)

        return JsonResponse({
            'status': 'success',
            'data': {
                'current_ctc': float(application.current_ctc) if application.current_ctc else None,
                'expected_ctc': float(application.expected_ctc) if application.expected_ctc else None,
                'notice_period': application.notice_period or None,
                'notice_period_display': application.get_notice_period_display() if application.notice_period else None,
            }
        })
    except Application.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Application not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Stage Management ──────────────────────────────────────────
@login_required
@require_http_methods(["GET"])
def list_stages(request, job_id):
    """List all stages for a job."""
    try:
        job = Job.objects.get(pk=job_id)
        stages = services.ensure_default_stages(job)

        return JsonResponse({
            'status': 'success',
            'data': [{
                'id': str(s.id),
                'name': s.name,
                'slug': s.slug,
                'order': s.order,
                'color': s.color,
                'is_terminal': s.is_terminal,
            } for s in stages],
        })
    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Job not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@login_required
@require_role('admin', 'hr')
@require_http_methods(["POST"])
def create_stage(request, job_id):
    """Create a new custom pipeline stage."""
    try:
        data = json.loads(request.body)
        name = data.get('name', '').strip()
        order = data.get('order')
        color = data.get('color', '#6366f1')

        if not name:
            return JsonResponse({'status': 'error', 'error': 'name is required'}, status=400)
        if order is None:
            return JsonResponse({'status': 'error', 'error': 'order is required'}, status=400)

        job = Job.objects.get(pk=job_id)
        stage = services.add_custom_stage(job, name, int(order), color)

        return JsonResponse({
            'status': 'success',
            'data': {
                'id': str(stage.id),
                'name': stage.name,
                'slug': stage.slug,
                'order': stage.order,
                'color': stage.color,
                'is_terminal': stage.is_terminal,
            }
        }, status=201)
    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Job not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@login_required
@require_role('admin', 'hr')
@require_http_methods(["DELETE"])
def delete_stage(request, stage_id):
    """Delete a custom pipeline stage (only non-terminal, non-default stages)."""
    try:
        stage = PipelineStage.objects.get(pk=stage_id)

        # Prevent deleting terminal or default stages
        default_slugs = {'screening', 'interview', 'offer', 'hired', 'rejected'}
        if stage.slug in default_slugs:
            return JsonResponse({'status': 'error', 'error': 'Cannot delete default stages.'}, status=400)

        # Check if any active applications are in this stage
        if Application.objects.filter(current_stage=stage, is_active=True).exists():
            return JsonResponse({'status': 'error', 'error': 'Stage has active applications. Move them first.'}, status=400)

        stage.delete()
        return JsonResponse({'status': 'success', 'message': 'Stage deleted.'})
    except PipelineStage.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Stage not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Candidate Pipeline History (for candidate profile) ────────
@login_required
@require_http_methods(["GET"])
def candidate_pipeline_history(request, candidate_id):
    """Get all pipeline applications and timelines for a candidate across all jobs."""
    try:
        candidate = Candidate.objects.get(pk=candidate_id)
        applications = Application.objects.filter(
            candidate=candidate
        ).select_related('job', 'current_stage', 'analysis', 'moved_by').order_by('-entered_pipeline_at')

        result = []
        for app in applications:
            transitions = StageTransition.objects.filter(
                application=app
            ).select_related('from_stage', 'to_stage', 'moved_by').order_by('created_at')

            result.append({
                **_serialize_application(app),
                'job_title': app.job.title if app.job else None,
                'job_company': app.job.company if app.job else None,
                'timeline': [_serialize_transition(t) for t in transitions],
            })

        return JsonResponse({'status': 'success', 'data': result})
    except Candidate.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Candidate not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Interviewer: My Candidates ────────────────────────────────

@login_required
@require_http_methods(["GET"])
def interviewer_my_candidates(request):
    """Return all candidates in stages assigned to the logged-in interviewer."""
    from accounts.models import Role
    user = request.user
    if user.role != Role.INTERVIEWER:
        return JsonResponse({'status': 'error', 'error': 'Only interviewers can access this'}, status=403)

    stages = PipelineStage.objects.filter(assigned_interviewer=user).select_related('job')
    apps = Application.objects.filter(
        current_stage__in=stages, is_active=True
    ).select_related('candidate', 'current_stage', 'job', 'analysis')

    data = []
    for app in apps:
        data.append({
            'app_id': app.id,
            'candidate_name': f'{app.candidate.first_name} {app.candidate.last_name}'.strip(),
            'candidate_email': app.candidate.email or '',
            'job_title': app.job.title,
            'job_id': app.job_id,
            'stage_name': app.current_stage.name if app.current_stage else '—',
            'stage_color': app.current_stage.color if app.current_stage else '#6366f1',
            'score': app.analysis.overall_score if app.analysis else 0,
            'analysis_id': app.analysis_id,
            'entered_at': _format_dt(app.entered_pipeline_at),
        })

    return JsonResponse({'status': 'success', 'data': data})


# ─── Assign Interviewer to Stage ───────────────────────────────

@login_required
@require_http_methods(["PUT"])
def assign_stage_interviewer(request, stage_id):
    """Assign an interviewer to a pipeline stage (HR/Admin only)."""
    from accounts.models import Role, User
    if request.user.role not in (Role.ADMIN, Role.HR):
        return JsonResponse({'status': 'error', 'error': 'Permission denied'}, status=403)

    try:
        stage = PipelineStage.objects.get(id=stage_id)
    except PipelineStage.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Stage not found'}, status=404)

    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)

    interviewer_id = body.get('interviewer_id')
    if interviewer_id:
        try:
            interviewer = User.objects.get(id=interviewer_id, role=Role.INTERVIEWER)
            stage.assigned_interviewer = interviewer
        except User.DoesNotExist:
            return JsonResponse({'status': 'error', 'error': 'Interviewer not found'}, status=404)
    else:
        stage.assigned_interviewer = None

    stage.save(update_fields=['assigned_interviewer'])
    return JsonResponse({
        'status': 'success',
        'data': {
            'stage_id': stage.id,
            'assigned_interviewer': {
                'id': stage.assigned_interviewer.id,
                'name': stage.assigned_interviewer.full_name,
            } if stage.assigned_interviewer else None,
        }
    })
