"""Jobs API endpoints."""
import json
import traceback

from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from jobs.models import Job
from analytics.models import Analysis
from accounts.models import User, Role, JobInterviewerAssignment
from accounts.permissions import require_role, require_job_access
from services.ai_service import ClaudeService
from services.utils import format_dt


@login_required
@require_http_methods(["GET", "POST"])
@csrf_exempt
def jobs_list(request):
    """GET: list jobs, POST: create job."""
    if request.method == 'POST':
        # Only admin/hr can create jobs
        if request.user.role not in (Role.ADMIN, Role.HR):
            return JsonResponse({'status': 'error', 'error': 'Permission denied'}, status=403)
        return _create_job(request)
    return _get_jobs(request)


def _get_jobs(request):
    try:
        user = request.user

        if user.role == Role.INTERVIEWER:
            # Interviewer only sees jobs they are assigned to
            assigned_job_ids = JobInterviewerAssignment.objects.filter(
                interviewer=user
            ).values_list('job_id', flat=True)
            jobs = Job.objects.filter(
                id__in=assigned_job_ids, is_archived=False
            ).order_by('-created_at')
        else:
            jobs = Job.objects.filter(
                organization_id=user.organization.id, is_archived=False
            ).order_by('-created_at')

        data = [{
            'id': str(job.id),
            'title': job.title,
            'company': job.company,
            'location': job.location,
            'created_at': job.created_at.strftime('%Y-%m-%dT%H:%M:%SZ') if job.created_at else None,
        } for job in jobs]

        return JsonResponse({'status': 'success', 'data': data})
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


def _create_job(request):
    try:
        data = json.loads(request.body)

        job = Job(
            created_by=request.user,
            organization=request.user.organization,
            title=data.get('title', ''),
            company=data.get('company', ''),
            department=data.get('department', ''),
            location=data.get('location', ''),
            original_jd_text=data.get('jd_text', ''),
        )

        # Enhance JD if requested
        if data.get('enhance') and job.original_jd_text:
            ai_service = ClaudeService()
            enhanced = ai_service.enhance_job_description(
                job.original_jd_text, user_id=str(request.user.id)
            )
            if 'error' not in enhanced:
                job.enhanced_jd_json = enhanced

                # Only fill title/company if user left them blank
                if 'job_title' in enhanced and job.title == '':
                    job.title = enhanced['job_title']
                if 'company_overview' in enhanced and job.company == '':
                    job.company = enhanced.get('company', job.company)

                # Map structured metadata → DB columns (only if blank/null)
                if not job.location and enhanced.get('location'):
                    job.location = enhanced['location']

                if not job.work_mode and enhanced.get('work_mode'):
                    job.work_mode = enhanced['work_mode']

                if not job.employment_type and enhanced.get('employment_type'):
                    job.employment_type = enhanced['employment_type']

                if job.experience_min is None and enhanced.get('experience_min') is not None:
                    try:
                        job.experience_min = int(enhanced['experience_min'])
                    except (ValueError, TypeError):
                        pass

                if job.experience_max is None and enhanced.get('experience_max') is not None:
                    try:
                        job.experience_max = int(enhanced['experience_max'])
                    except (ValueError, TypeError):
                        pass

                if not job.seniority_level and enhanced.get('seniority_level'):
                    job.seniority_level = enhanced['seniority_level']

        job.save()

        return JsonResponse({
            'status': 'success',
            'data': {
                'id': str(job.id),
                'title': job.title,
                'company': job.company,
            }
        }, status=201)

    except Exception as e:
        traceback.print_exc()
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET", "DELETE", "PUT"])
@csrf_exempt
def job_detail(request, job_id):
    """GET: job details, PUT: update job, DELETE: remove job."""
    if request.method == 'DELETE':
        if request.user.role not in (Role.ADMIN, Role.HR):
            return JsonResponse({'status': 'error', 'error': 'Permission denied'}, status=403)
        return _delete_job(request, job_id)
    if request.method == 'PUT':
        if request.user.role not in (Role.ADMIN, Role.HR):
            return JsonResponse({'status': 'error', 'error': 'Permission denied'}, status=403)
        return _update_job(request, job_id)
    return _get_job(request, job_id)


def _get_job(request, job_id):
    try:
        job = Job.objects.get(pk=job_id)
        return JsonResponse({
            'status': 'success',
            'data': {
                'id': str(job.id),
                'title': job.title,
                'company': job.company,
                'department': job.department,
                'location': job.location,
                'original_jd': job.original_jd_text,
                'enhanced_jd': job.enhanced_jd_json,
                'created_at': format_dt(job.created_at),
            }
        })
    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


def _update_job(request, job_id):
    """Update job title, company, department, location."""
    try:
        job = Job.objects.get(pk=job_id)
        data = json.loads(request.body)
        for field in ('title', 'company', 'department', 'location'):
            if field in data:
                setattr(job, field, data[field])
        job.save()
        return JsonResponse({
            'status': 'success',
            'data': {
                'id': str(job.id),
                'title': job.title,
                'company': job.company,
                'department': job.department,
                'location': job.location,
            }
        })
    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


def _delete_job(request, job_id):
    try:
        job = Job.objects.get(pk=job_id)
        if str(job.created_by_id) != str(request.user.id):
            return JsonResponse({'status': 'error', 'error': 'Unauthorized'}, status=403)

        job.delete()
        return JsonResponse({'status': 'success', 'message': 'Job deleted'})
    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET"])
def job_analyses(request, job_id):
    """Get all analyses for a specific job."""
    try:
        from pipeline.models import Application
        from bulk_ops.models import BulkJobItem
        job = Job.objects.get(pk=job_id)
        analyses = Analysis.objects.filter(job=job).select_related(
            'candidate', 'analyzed_by'
        ).prefetch_related('questions').order_by('-created_at')

        # Build a set of candidate IDs already in the pipeline for this job
        in_pipeline_candidate_ids = set(
            Application.objects.filter(job=job, is_active=True)
            .values_list('candidate_id', flat=True)
        )

        # Candidates whose analysis is queued/processing right now (survive refresh)
        in_progress = (
            BulkJobItem.objects
            .filter(bulk_job__job=job, status__in=['queued', 'processing'])
            .exclude(candidate__isnull=True)
            .values('candidate_id', 'bulk_job_id')
        )
        # { str(candidate_id): str(bulk_job_id) }
        in_progress_map = {
            str(row['candidate_id']): str(row['bulk_job_id'])
            for row in in_progress
        }

        result_list = []
        for a in analyses:
            analyzer_name = None
            if a.analyzed_by:
                analyzer_name = f"{a.analyzed_by.first_name} {a.analyzed_by.last_name}"

            questions = getattr(a, 'questions', None)
            result_list.append({
                'id': str(a.id),
                'candidate_id': str(a.candidate_id),
                'candidate_name': f"{a.candidate.first_name} {a.candidate.last_name}" if a.candidate else "Unknown",
                'candidate_email': a.candidate.email if a.candidate else None,
                'candidate_current_role': a.candidate.extracted_data.get('work_experience')[0].get('title') if a.candidate.extracted_data.get('work_experience') else None,
                'overall_score': float(a.overall_score),
                'is_suitable': a.is_suitable,
                'recommendation': a.recommendation_summary,
                'analyzed_by_name': analyzer_name,
                'questions_id': str(questions.id) if questions else None,
                'in_pipeline': str(a.candidate_id) in {str(cid) for cid in in_pipeline_candidate_ids},
                'full_result': {
                    'overall_score': float(a.overall_score),
                    'technical_skills_score': float(a.technical_skills_score) if a.technical_skills_score else 0,
                    'soft_skills_score': float(a.soft_skills_score) if a.soft_skills_score else 0,
                    'experience_score': float(a.experience_score) if a.experience_score else 0,
                    'education_score': float(a.education_score) if a.education_score else 0,
                    'domain_knowledge_score': float(a.domain_knowledge_score) if a.domain_knowledge_score else 0,
                    'project_relevance_score': float(a.project_relevance_score) if a.project_relevance_score else 0,
                    'strengths': a.strengths,
                    'gaps': a.gaps,
                    'recommendation_summary': a.recommendation_summary,
                    'skill_matches': a.skill_matches,
                    'is_suitable': a.is_suitable,
                    'email_drafts': a.analytics_data.get('email_drafts') if a.analytics_data else None,
                },
                'created_at': format_dt(a.created_at),
            })

        return JsonResponse({
            'status': 'success',
            'data': result_list,
            'in_progress': in_progress_map,   # { candidate_id: bulk_job_id }
        })
    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET"])
def check_analysis_exists(request, job_id, candidate_id):
    """Check if an analysis exists for this job + candidate combination."""
    try:
        analysis = Analysis.objects.filter(
            job_id=job_id, candidate_id=candidate_id
        ).select_related('candidate').prefetch_related('questions').first()

        if analysis:
            questions = getattr(analysis, 'questions', None)
            return JsonResponse({
                'status': 'success',
                'exists': True,
                'data': {
                    'id': str(analysis.id),
                    'overall_score': float(analysis.overall_score),
                    'candidate_name': f"{analysis.candidate.first_name} {analysis.candidate.last_name}" if analysis.candidate else "Unknown",
                    'recommendation': analysis.recommendation_summary,
                    'questions_id': str(questions.id) if questions else None,
                    'full_result': {
                        'overall_score': float(analysis.overall_score),
                        'technical_skills_score': float(analysis.technical_skills_score) if analysis.technical_skills_score else 0,
                        'soft_skills_score': float(analysis.soft_skills_score) if analysis.soft_skills_score else 0,
                        'experience_score': float(analysis.experience_score) if analysis.experience_score else 0,
                        'education_score': float(analysis.education_score) if analysis.education_score else 0,
                        'domain_knowledge_score': float(analysis.domain_knowledge_score) if analysis.domain_knowledge_score else 0,
                        'project_relevance_score': float(analysis.project_relevance_score) if analysis.project_relevance_score else 0,
                        'strengths': analysis.strengths,
                        'gaps': analysis.gaps,
                        'recommendation_summary': analysis.recommendation_summary,
                        'skill_matches': analysis.skill_matches,
                        'email_drafts': analysis.analytics_data.get('email_drafts') if analysis.analytics_data else None,
                    },
                }
            })
        else:
            return JsonResponse({'status': 'success', 'exists': False})
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


# ─── Job Interviewers ──────────────────────────────────────────

@login_required
@require_http_methods(["GET", "PUT"])
@csrf_exempt
def job_interviewers(request, job_id):
    """GET: list interviewers assigned to this job. PUT: replace assignments."""
    from accounts.models import JobInterviewerAssignment as JIA

    try:
        job = Job.objects.get(pk=job_id)
    except Job.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Job not found'}, status=404)

    if request.method == 'PUT':
        # Only admin/hr can manage interviewer assignments
        if request.user.role not in (Role.ADMIN, Role.HR):
            return JsonResponse({'status': 'error', 'error': 'Permission denied'}, status=403)

    if request.method == 'GET':
        assignments = JIA.objects.filter(
            job=job
        ).select_related('interviewer')
        return JsonResponse({
            'status': 'success',
            'data': [
                {'id': a.interviewer_id, 'name': a.interviewer.full_name}
                for a in assignments
            ]
        })

    # PUT — replace assignments
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)

    interviewer_ids = body.get('interviewer_ids', [])
    # Delete existing
    JIA.objects.filter(job=job).delete()
    # Re-create
    for iid in interviewer_ids:
        try:
            user = User.objects.get(id=iid, role=Role.INTERVIEWER)
            JIA.objects.create(
                job=job, interviewer=user, assigned_by=request.user
            )
        except User.DoesNotExist:
            pass

    # Return updated list
    assignments = JIA.objects.filter(
        job=job
    ).select_related('interviewer')
    return JsonResponse({
        'status': 'success',
        'data': [
            {'id': a.interviewer_id, 'name': a.interviewer.full_name}
            for a in assignments
        ]
    })
