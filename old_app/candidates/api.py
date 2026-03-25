"""Candidates API endpoints."""
import json
import os
import traceback
from datetime import datetime

from django.http import JsonResponse, FileResponse
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from candidates.models import Candidate
from analytics.models import Analysis
from services.file_service import FileService
from services.utils import format_dt
from services.ai_service import ClaudeService


@login_required
@require_http_methods(["GET", "POST"])
@csrf_exempt
def candidates_list_api(request):
    """GET: list candidates, POST: create candidate."""
    if request.method == 'POST':
        content_type = request.content_type or ''
        if 'multipart/form-data' in content_type:
            return _upload_resume(request)
        return _create_candidate(request)
    return _get_candidates(request)


def _upload_resume(request):
    """Upload resume file, extract data, create/update candidate."""
    if 'resume_file' not in request.FILES:
        return JsonResponse({'error': 'No file part'}, status=400)

    file = request.FILES['resume_file']
    email = request.POST.get('candidate_email', '')

    if file.name == '':
        return JsonResponse({'error': 'No selected file'}, status=400)

    try:
        # 1. Save File
        file_path, filename, ext = FileService.save_file(file, subfolder='resumes')

        # 2. Extract Text
        extracted_text = FileService.extract_text(file_path)

        # 3. Extract Data via AI
        claude = ClaudeService()
        extracted_data = claude.extract_resume_data(
            extracted_text, user_id=str(request.user.id)
        )

        # 4. Create/Update Candidate
        candidate = None
        if email:
            candidate = Candidate.objects.filter(email=email).first()

        if not candidate:
            candidate = Candidate(created_by=request.user, organization=request.user.organization)
            if email:
                candidate.email = email

        # Update fields from extracted data
        candidate.first_name = extracted_data.get('first_name') or candidate.first_name
        candidate.last_name = extracted_data.get('last_name') or candidate.last_name
        candidate.email = extracted_data.get('email') or candidate.email or email
        candidate.phone = extracted_data.get('phone') or candidate.phone
        candidate.location = extracted_data.get('location') or candidate.location
        candidate.linkedin_url = extracted_data.get('linkedin_url') or candidate.linkedin_url
        candidate.github_url = extracted_data.get('github_url') or candidate.github_url
        candidate.portfolio_url = extracted_data.get('portfolio_url') or candidate.portfolio_url

        candidate.resume_file_path = file_path
        candidate.resume_file_name = filename
        candidate.resume_text = extracted_text
        candidate.extracted_data = extracted_data
        candidate.resume_upload_date = datetime.utcnow()

        candidate.save()

        return JsonResponse({
            'status': 'success',
            'data': {
                'candidate_id': str(candidate.id),
                'name': f"{candidate.first_name} {candidate.last_name}",
                'extracted_data': candidate.extracted_data,
            }
        }, status=201)

    except Exception as e:
        print(f"Resume upload failed: {repr(e)}")
        traceback.print_exc()
        return JsonResponse({'error': str(e)}, status=500)


def _get_candidates(request):
    try:
        org = request.user.organization
        if org:
            candidates = Candidate.objects.filter(
                organization=org
            ).order_by('-created_at')
        else:
            candidates = Candidate.objects.filter(
                created_by=request.user
            ).order_by('-created_at')

        rows = list(candidates)

        # ── Duplicate detection ──────────────────────────────────────────────
        # Flag candidates whose (normalised name, email, phone) match another
        # candidate. Each field is optional; we require at least name to match
        # plus one of email OR phone (if present) to avoid false positives when
        # only the name matches.
        dup_ids = _find_duplicate_ids(rows)

        data = [{
            'id': str(c.id),
            'first_name': c.first_name,
            'last_name': c.last_name,
            'email': c.email,
            'phone': c.phone,
            'role': c.extracted_data.get('work_experience')[0].get('title') if c.extracted_data and c.extracted_data.get('work_experience') else None,
            'location': c.location or (c.extracted_data.get('location') if c.extracted_data else None),
            'experience_years': c.extracted_data.get('experience_years') if c.extracted_data else None,
            'created_at': format_dt(c.created_at),
            'updated_at': format_dt(c.updated_at) or format_dt(c.created_at),
            'is_duplicate': c.id in dup_ids,
        } for c in rows]

        return JsonResponse({'status': 'success', 'data': data})
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


def _find_duplicate_ids(candidates):
    """Return a set of candidate IDs that are potential duplicates.

    Logic:
      - Normalise name = (first_name.lower().strip(), last_name.lower().strip())
      - A candidate is a duplicate if another candidate shares the same normalised
        name AND at least one of:
          * same non-empty email
          * same non-empty phone (digits only)
    """
    from collections import defaultdict
    import re

    def norm_phone(p):
        return re.sub(r'\D', '', p or '')[-10:]  # last 10 digits

    # Group by (norm_name, email) and (norm_name, phone)
    by_name_email = defaultdict(list)
    by_name_phone = defaultdict(list)

    for c in candidates:
        norm_name = (c.first_name.lower().strip(), c.last_name.lower().strip())
        if c.email and c.email.strip():
            by_name_email[(norm_name, c.email.lower().strip())].append(c.id)
        if c.phone and c.phone.strip():
            ph = norm_phone(c.phone)
            if ph:
                by_name_phone[(norm_name, ph)].append(c.id)

    dup_ids = set()
    for ids in by_name_email.values():
        if len(ids) > 1:
            dup_ids.update(ids)
    for ids in by_name_phone.values():
        if len(ids) > 1:
            dup_ids.update(ids)

    return dup_ids


def _create_candidate(request):
    try:
        data = json.loads(request.body)

        candidate = Candidate(
            created_by=request.user,
            organization=request.user.organization,
            first_name=data.get('first_name', ''),
            last_name=data.get('last_name', ''),
            email=data.get('email', ''),
            phone=data.get('phone', ''),
            location=data.get('location', ''),
            resume_text=data.get('resume_text', ''),
        )
        candidate.save()

        return JsonResponse({
            'status': 'success',
            'data': {
                'id': str(candidate.id),
                'first_name': candidate.first_name,
                'last_name': candidate.last_name,
            }
        }, status=201)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET", "PUT", "PATCH", "DELETE"])
@csrf_exempt
def candidate_detail_api(request, candidate_id):
    """GET: candidate details, PUT/PATCH: update candidate, DELETE: remove candidate."""
    if request.method == 'DELETE':
        return _delete_candidate(request, candidate_id)
    if request.method in ('PUT', 'PATCH'):
        return _update_candidate(request, candidate_id)
    return _get_candidate(request, candidate_id)


def _update_candidate(request, candidate_id):
    """Update editable fields of a candidate profile."""
    try:
        candidate = Candidate.objects.get(pk=candidate_id)
        data = json.loads(request.body)

        # Update only the fields that are sent
        editable_fields = [
            'first_name', 'last_name', 'email', 'phone',
            'location', 'linkedin_url', 'github_url', 'portfolio_url',
        ]
        for field in editable_fields:
            if field in data:
                setattr(candidate, field, data[field] or '')

        # Also sync location into extracted_data so the profile tab reflects it
        if 'location' in data and candidate.extracted_data:
            candidate.extracted_data['location'] = data.get('location', '')

        candidate.save()

        return JsonResponse({
            'status': 'success',
            'data': {
                'id': str(candidate.id),
                'first_name': candidate.first_name,
                'last_name': candidate.last_name,
                'email': candidate.email,
                'phone': candidate.phone,
                'location': candidate.location,
                'linkedin_url': candidate.linkedin_url,
                'github_url': candidate.github_url,
                'portfolio_url': candidate.portfolio_url,
            }
        })
    except Candidate.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)

def _get_candidate(request, candidate_id):
    try:
        candidate = Candidate.objects.get(pk=candidate_id)

        analyses = Analysis.objects.filter(
            candidate=candidate
        ).select_related('job')
        print(f"role: {candidate.extracted_data.get('work_experience')[0].get('title') if candidate.extracted_data.get('work_experience') else None}")
        return JsonResponse({
            'status': 'success',
            'data': {
                'id': str(candidate.id),
                'first_name': candidate.first_name,
                'last_name': candidate.last_name,
                'email': candidate.email,
                'phone': candidate.phone,
                'location': candidate.extracted_data.get('location'),
                'role': candidate.extracted_data.get('work_experience')[0].get('title') if candidate.extracted_data.get('work_experience') else None,
                'resume_text': candidate.resume_text,
                'extracted_data': candidate.extracted_data,
                'created_at': format_dt(candidate.created_at),
                'analyses': [{
                    'id': str(a.id),
                    'job_id': str(a.job_id),
                    'job_title': a.job.title if a.job else 'Unknown Job',
                    'overall_score': float(a.overall_score),
                    'created_at': format_dt(a.created_at),
                } for a in analyses],
            }
        })
    except Candidate.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


def _delete_candidate(request, candidate_id):
    try:
        candidate = Candidate.objects.get(pk=candidate_id)

        from accounts.models import Role
        user = request.user

        # Admins and HR can delete any candidate in their org
        if user.role in (Role.ADMIN, Role.HR):
            # Optionally verify the candidate belongs to the same org
            if candidate.organization and user.organization and candidate.organization_id != user.organization_id:
                return JsonResponse({'status': 'error', 'error': 'Unauthorized'}, status=403)
        else:
            # Other roles can only delete candidates they personally created
            if str(candidate.created_by_id) != str(user.id):
                return JsonResponse({'status': 'error', 'error': 'Unauthorized'}, status=403)

        candidate.delete()
        return JsonResponse({'status': 'success', 'message': 'Candidate deleted'})
    except Candidate.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET"])
def get_resume(request, candidate_id):
    """Serve the resume PDF file."""
    try:
        candidate = Candidate.objects.get(pk=candidate_id)

        if not candidate.resume_file_path:
            return JsonResponse({'status': 'error', 'error': 'No resume file found'}, status=404)

        file_path = candidate.resume_file_path
        if not os.path.isabs(file_path):
            file_path = os.path.join(str(settings.MEDIA_ROOT), file_path)

        if not os.path.exists(file_path):
            return JsonResponse({'status': 'error', 'error': 'Resume file not found on disk'}, status=404)

        return FileResponse(
            open(file_path, 'rb'),
            content_type='application/pdf',
            filename=candidate.resume_file_name or 'resume.pdf',
        )
    except Candidate.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'Not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'error': str(e)}, status=500)
