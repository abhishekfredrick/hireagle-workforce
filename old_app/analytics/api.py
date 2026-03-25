"""Analytics API endpoints — analysis, questions, token audit."""
import json
import traceback

from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from analytics.models import Analysis, InterviewQuestion, TokenAudit
from jobs.models import Job
from candidates.models import Candidate
from accounts.models import User
from accounts.permissions import require_role
from services.ai_service import ClaudeService
from services.utils import format_dt


@csrf_exempt
@login_required
@require_role('admin', 'hr')
@require_http_methods(["POST"])
def analyze_candidate(request):
    """Start analysis in the background — returns immediately with a tracking ID."""
    try:
        data = json.loads(request.body)

        job_id_str = data.get('job_id')
        candidate_id_str = data.get('candidate_id')

        if not job_id_str or not candidate_id_str:
            return JsonResponse({'error': 'Missing job_id or candidate_id'}, status=400)

        try:
            job = Job.objects.get(pk=str(job_id_str))
        except Job.DoesNotExist:
            return JsonResponse({'error': 'Job not found'}, status=404)

        try:
            candidate = Candidate.objects.get(pk=str(candidate_id_str))
        except Candidate.DoesNotExist:
            return JsonResponse({'error': 'Candidate not found'}, status=404)

        from bulk_ops.models import BulkJob, BulkJobItem
        from services.bulk_service import BulkProcessingService

        # ── Duplicate guard 1: completed Analysis already exists ──────────
        existing_analysis = Analysis.objects.filter(
            job=job, candidate=candidate
        ).order_by('-created_at').first()
        if existing_analysis:
            return JsonResponse({
                'status': 'already_analyzed',
                'data': {
                    'analysis_id': str(existing_analysis.id),
                    'message': (
                        f'{candidate.first_name} {candidate.last_name} has already been '
                        f'analyzed for this job.'
                    ),
                }
            }, status=409)

        # ── Duplicate guard 2: analysis already in-flight (queued/processing) ──
        in_flight = BulkJobItem.objects.filter(
            candidate=candidate,
            bulk_job__job=job,
            status__in=['queued', 'processing'],
        ).select_related('bulk_job').order_by('-created_at').first()
        if in_flight:
            return JsonResponse({
                'status': 'in_progress',
                'data': {
                    'bulk_job_id': str(in_flight.bulk_job_id),
                    'job_code': in_flight.bulk_job.job_code,
                    'message': (
                        f'Analysis for {candidate.first_name} {candidate.last_name} '
                        f'is already in progress ({in_flight.bulk_job.job_code}).'
                    ),
                }
            }, status=409)

        bulk_job = BulkJob(
            job_code=BulkJob.generate_job_code(),
            type='single_analysis',
            context=f"Analyzing {candidate.first_name} {candidate.last_name} for {job.title}",
            job=job,
            total_items=1,
            created_by=request.user,
        )
        bulk_job.save()

        item = BulkJobItem(
            bulk_job=bulk_job,
            file_name=f"{candidate.first_name} {candidate.last_name}",
            status='queued',
            candidate=candidate,
        )
        item.save()

        # Start background processing
        BulkProcessingService.start_analysis_bulk(
            bulk_job.id,
            [{'item_id': item.id, 'candidate_id': candidate.id}],
            job.id,
            str(request.user.id),
        )

        return JsonResponse({
            'status': 'success',
            'data': {
                'bulk_job_id': str(bulk_job.id),
                'job_code': bulk_job.job_code,
                'message': 'Analysis started in background. Track progress on the Import page.',
            }
        })

    except Exception as e:
        print(f"Analysis error: {repr(e)}")
        traceback.print_exc()
        return JsonResponse({'error': str(e)}, status=500)


@csrf_exempt
@login_required
@require_http_methods(["POST"])
def generate_questions(request):
    """Generate interview questions for an analysis."""
    try:
        data = json.loads(request.body)
        analysis_id_str = data.get('analysis_id')

        if not analysis_id_str:
            return JsonResponse({'error': 'Missing analysis_id'}, status=400)

        try:
            analysis = Analysis.objects.select_related('job').get(pk=str(analysis_id_str))
        except Analysis.DoesNotExist:
            return JsonResponse({'error': 'Analysis not found'}, status=404)

        job = analysis.job

        claude = ClaudeService()

        # Use enhanced JD if available, else original
        jd_text = str(job.enhanced_jd_json) if job.enhanced_jd_json else job.original_jd_text

        # Construct synthesis payload
        analysis_data = {
            'role': job.title,
            'scores': {
                'overall': float(analysis.overall_score),
                'tech': float(analysis.technical_skills_score or 0),
            },
            'strengths': analysis.strengths,
            'gaps': analysis.gaps,
        }

        questions_data = claude.generate_interview_questions(
            analysis_data, jd_text,
            user_id=str(request.user.id), analysis_id=str(analysis.id)
        )

        iq = InterviewQuestion(
            analysis=analysis,
            customized_by=request.user,
            questions_json=questions_data,
            total_questions=questions_data.get('metadata', {}).get('total_questions', 0),
            estimated_time_minutes=questions_data.get('metadata', {}).get('estimated_time_minutes', 60),
        )
        iq.save()

        return JsonResponse({
            'status': 'success',
            'data': {'id': str(iq.id), 'questions': questions_data}
        })

    except Exception as e:
        print(f"Error in generate_questions: {repr(e)}")
        traceback.print_exc()
        return JsonResponse({'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET"])
def get_analysis(request, analysis_id):
    """Get analysis details."""
    try:
        analysis = Analysis.objects.select_related(
            'candidate', 'job', 'analyzed_by'
        ).prefetch_related('questions').get(pk=analysis_id)
    except Analysis.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)

    candidate = analysis.candidate
    job = analysis.job

    analyzer_name = None
    if analysis.analyzed_by:
        analyzer_name = f"{analysis.analyzed_by.first_name} {analysis.analyzed_by.last_name}"

    questions = getattr(analysis, 'questions', None)

    return JsonResponse({
        'status': 'success',
        'data': {
            'id': str(analysis.id),
            'job_id': str(analysis.job_id),
            'candidate_id': str(analysis.candidate_id),
            'candidate_name': f"{candidate.first_name} {candidate.last_name}" if candidate else "Unknown",
            'candidate_email': candidate.email if candidate else None,
            'job_title': job.title if job else "Unknown",
            'job_company': job.company if job else None,
            'analyzed_by_name': analyzer_name,
            'created_at': analysis.created_at.strftime('%Y-%m-%dT%H:%M:%SZ') if analysis.created_at else None,
            'overall_score': float(analysis.overall_score),
            'is_suitable': analysis.is_suitable,
            'technical_skills_score': round(float(analysis.technical_skills_score) * 10, 1) if analysis.technical_skills_score else 0,
            'soft_skills_score': round(float(analysis.soft_skills_score) * 10, 1) if analysis.soft_skills_score else 0,
            'experience_score': round(float(analysis.experience_score) * 10, 1) if analysis.experience_score else 0,
            'education_score': round(float(analysis.education_score) * 10, 1) if analysis.education_score else 0,
            'domain_knowledge_score': round(float(analysis.domain_knowledge_score) * 10, 1) if analysis.domain_knowledge_score else 0,
            'project_relevance_score': round(float(analysis.project_relevance_score) * 10, 1) if analysis.project_relevance_score else 0,
            'skill_matches': analysis.skill_matches,
            'strengths': analysis.strengths,
            'gaps': analysis.gaps,
            'talking_points': analysis.talking_points,
            'recommendation': analysis.recommendation_summary,
            'email_drafts': analysis.analytics_data.get('email_drafts') if analysis.analytics_data else None,
            'questions_id': str(questions.id) if questions else None,
            'enhanced_jd': job.enhanced_jd_json if job else None,
            'original_jd': job.original_jd_text if job else None,
        }
    })


@login_required
@require_http_methods(["GET"])
def get_questions(request, questions_id):
    """Get interview questions."""
    try:
        iq = InterviewQuestion.objects.select_related(
            'analysis__candidate', 'analysis__job'
        ).get(pk=questions_id)
    except InterviewQuestion.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)

    analysis = iq.analysis
    candidate = analysis.candidate if analysis else None
    job = analysis.job if analysis else None

    return JsonResponse({
        'status': 'success',
        'data': {
            'questions': iq.questions_json,
            'context': {
                'candidate_name': f"{candidate.first_name} {candidate.last_name}" if candidate else "Unknown",
                'job_title': job.title if job else "Unknown",
                'company': job.company if job else "Unknown",
            }
        }
    })


@login_required
@require_http_methods(["GET"])
def get_token_audit(request):
    """Get token audit records with optional user filter."""
    try:
        user_id_filter = request.GET.get('user_id')

        audits = TokenAudit.objects.all().order_by('-created_at')

        if user_id_filter:
            audits = audits.filter(user_id=str(user_id_filter))

        # Calculate summary
        total_cost = sum(float(a.cost_usd or 0) for a in audits)
        total_tokens = sum(a.total_tokens or 0 for a in audits)
        total_input = sum(a.input_tokens or 0 for a in audits)
        total_output = sum(a.output_tokens or 0 for a in audits)

        data = []
        for a in audits:
            user_email = None
            if a.user_id:
                try:
                    user_email = User.objects.get(pk=a.user_id).email
                except User.DoesNotExist:
                    pass

            job_title = None
            if a.job_id:
                try:
                    job_title = Job.objects.get(pk=a.job_id).title
                except Job.DoesNotExist:
                    pass

            candidate_name = None
            if a.candidate_id:
                try:
                    c = Candidate.objects.get(pk=a.candidate_id)
                    candidate_name = f"{c.first_name} {c.last_name}"
                except Candidate.DoesNotExist:
                    pass

            data.append({
                'id': str(a.id),
                'operation': a.operation,
                'model': a.model,
                'input_tokens': a.input_tokens,
                'output_tokens': a.output_tokens,
                'total_tokens': a.total_tokens,
                'response_time_ms': a.response_time_ms,
                'cost_usd': float(a.cost_usd or 0),
                'status': a.status,
                'error_message': a.error_message,
                'user_email': user_email,
                'job_title': job_title,
                'candidate_name': candidate_name,
                'created_at': a.created_at.strftime('%Y-%m-%dT%H:%M:%SZ') if a.created_at else None,
            })

        return JsonResponse({
            'status': 'success',
            'summary': {
                'total_records': len(data),
                'total_cost_usd': round(total_cost, 6),
                'total_tokens': total_tokens,
                'total_input_tokens': total_input,
                'total_output_tokens': total_output,
            },
            'data': data,
        })

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET"])
def get_audit_users(request):
    """Get list of users who have token audit records."""
    try:
        user_ids = TokenAudit.objects.exclude(
            user_id__isnull=True
        ).values_list('user_id', flat=True).distinct()

        users = []
        for uid in user_ids:
            try:
                user = User.objects.get(pk=uid)
                users.append({
                    'id': str(user.id),
                    'email': user.email,
                    'name': f"{user.first_name} {user.last_name}",
                })
            except User.DoesNotExist:
                pass

        return JsonResponse({'status': 'success', 'data': users})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)
