"""
workforce app — views for listing requirements, employees, and the
analysis trigger entry-point (find candidates).
"""
import json
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_POST

from workforce.models import Employee, Requirement, Skill, EmployeeSkill

logger = logging.getLogger('workforce')


# ──────────────────────────────────────────
# Dashboard
# ──────────────────────────────────────────

@login_required
def dashboard(request):
    """High-level workforce overview."""
    total_employees   = Employee.objects.filter(status='active').count()
    available         = Employee.objects.filter(status='active', is_allocated=False).count()
    open_requirements = Requirement.objects.filter(status='active').count()
    context = {
        'total_employees':   total_employees,
        'available':         available,
        'open_requirements': open_requirements,
    }
    return render(request, 'workforce/dashboard.html', context)


# ──────────────────────────────────────────
# Requirements
# ──────────────────────────────────────────

@login_required
def requirement_list(request):
    reqs = Requirement.objects.filter(status='active').order_by('-created_at')
    return render(request, 'workforce/requirement_list.html', {'requirements': reqs})


@login_required
def requirement_detail(request, pk):
    from django.db.models import Avg
    from engine.models import MatchAnalysis

    req = get_object_or_404(Requirement, pk=pk)

    # All completed analyses for this requirement (ordered by score)
    analyses = (
        MatchAnalysis.objects
        .filter(requirement=req, status=MatchAnalysis.Status.DONE)
        .select_related('employee', 'requested_by')
        .order_by('-overall_score')
    )

    total_analyzed = analyses.count()
    avg_score = None
    top_candidate = None

    if total_analyzed > 0:
        agg = analyses.aggregate(avg=Avg('overall_score'))
        avg_score = round(agg['avg']) if agg['avg'] else 0
        top_candidate = analyses.first()

    # Smart default tab: go straight to Analysis if data exists
    default_tab = 'analysis' if total_analyzed > 0 else 'job_description'

    context = {
        'requirement':     req,
        'analyses':        analyses,
        'total_analyzed':  total_analyzed,
        'avg_score':       avg_score,
        'top_candidate':   top_candidate,
        'default_tab':     default_tab,
        'available_count': Employee.objects.filter(status='active', is_allocated=False).count(),
    }
    return render(request, 'workforce/requirement_detail.html', context)


@login_required
def requirement_create(request):
    """Create a new Requirement and trigger JD enhancement in background."""
    if request.method == 'POST':
        title   = request.POST.get('title', '').strip()
        jd_text = request.POST.get('raw_jd_text', '').strip()
        dept    = request.POST.get('department', '').strip()
        loc     = request.POST.get('location', '').strip()
        min_e   = request.POST.get('experience_min', '').strip()
        max_e   = request.POST.get('experience_max', '').strip()

        if not title or not jd_text:
            return render(request, 'workforce/requirement_form.html', {'error': 'Title and JD text are required'})

        req = Requirement.objects.create(
            title=title,
            jd_text=jd_text,
            department=dept,
            location=loc,
            experience_min=int(min_e) if min_e else None,
            experience_max=int(max_e) if max_e else None,
            created_by=request.user,
            status=Requirement.Status.ACTIVE,
        )

        # ————————————————————————————————————————————————
        # Synchronously enhance JD with AI then populate RequirementSkill rows.
        # All DB writes happen atomically so we never have a half-inserted state.
        # ————————————————————————————————————————————————
        try:
            from django.db import transaction
            from services.workforce_ai_service import WorkforceAIService
            from workforce.models import RequirementSkill, Skill

            svc = WorkforceAIService()
            enhanced = svc.enhance_requirement(
                jd_text=jd_text,
                requirement_id=req.pk,
                user_id=str(request.user.pk),
            )

            with transaction.atomic():
                req.enhanced_jd_json = enhanced
                req.skills_extracted = True
                req.save(update_fields=['enhanced_jd_json', 'skills_extracted'])

                # Parse structured_skills list and upsert RequirementSkill rows
                for item in enhanced.get('structured_skills', []):
                    skill_name = str(item.get('name', '')).strip()
                    priority   = item.get('priority', 'medium').lower()
                    if not skill_name:
                        continue
                    # Normalise to existing taxonomy — avoids "React" vs "React.js" duplication
                    skill, _ = Skill.objects.get_or_create(
                        normalized_name=skill_name.lower(),
                        defaults={'name': skill_name, 'category': item.get('category', 'technical')},
                    )
                    # Upsert — safe for re-runs or edits
                    RequirementSkill.objects.update_or_create(
                        requirement=req,
                        skill=skill,
                        defaults={'priority': priority},  # weight auto-set by model.save()
                    )
            logger.info(
                'Requirement %s enhanced — %d skills inserted with weights.',
                req.pk, len(enhanced.get('structured_skills', []))
            )
        except Exception as exc:
            logger.warning('AI enhancement failed for requirement %s: %s', req.pk, exc)
            # Non-fatal: role is saved; skill matching simply falls back to unfiltered list

        return redirect('workforce:requirement_detail', pk=req.pk)

    # GET request: render the empty form
    return render(request, 'workforce/requirement_form.html')


# ──────────────────────────────────────────
# Employees
# ──────────────────────────────────────────

@login_required
def employee_list(request):
    employees = (
        Employee.objects
        .filter(status='active')
        .prefetch_related('employee_skills__skill')
        .order_by('last_name', 'first_name')
    )
    return render(request, 'workforce/employee_list.html', {'employees': employees})


@login_required
def employee_detail(request, pk):
    employee = get_object_or_404(
        Employee.objects.prefetch_related('employee_skills__skill'),
        pk=pk,
    )
    return render(request, 'workforce/employee_detail.html', {'employee': employee})


@login_required
@require_POST
def employee_delete(request, pk):
    """
    Delete an employee from the system.
    Matches and skills are CASCADE deleted. Background job audit history (BulkJobItem) 
    retains the record but SET_NULLs the employee reference.
    """
    employee = get_object_or_404(Employee, pk=pk)
    name = employee.full_name
    employee.delete()
    messages.success(request, f"Candidate '{name}' and their analysis records have been permanently deleted.")
    return redirect('workforce:employee_list')


@login_required
@require_POST
def employee_reprocess(request, pk):
    """
    Re-populate individual Employee fields from already-extracted data,
    or re-trigger AI extraction if extracted_data is missing.
    """
    employee = get_object_or_404(Employee, pk=pk)

    if employee.extracted_data:
        # Fields already extracted — just populate individual columns
        extracted = employee.extracted_data
        update_fields = ['updated_at']

        if extracted.get('first_name'):
            employee.first_name = extracted['first_name']
            update_fields.append('first_name')
        if extracted.get('last_name'):
            employee.last_name = extracted['last_name']
            update_fields.append('last_name')
        if extracted.get('email'):
            employee.email = extracted['email']
            update_fields.append('email')
        if extracted.get('phone'):
            employee.phone = extracted['phone']
            update_fields.append('phone')
        if extracted.get('current_title'):
            employee.current_title = extracted['current_title']
            update_fields.append('current_title')
        if extracted.get('department'):
            employee.department = extracted['department']
            update_fields.append('department')
        if extracted.get('location'):
            employee.location = extracted['location']
            update_fields.append('location')
        if extracted.get('experience_years') is not None:
            employee.experience_years = float(extracted['experience_years'] or 0)
            update_fields.append('experience_years')
        if extracted.get('ai_summary'):
            employee.ai_summary = extracted['ai_summary']
            update_fields.append('ai_summary')

        employee.save(update_fields=update_fields)

        # Also re-sync skills in case they're missing
        from engine.tasks import _sync_skills_from_extracted
        _sync_skills_from_extracted(employee, extracted)

        messages.success(request, 'Profile fields updated from extracted data.')
    else:
        # No extracted data — trigger full AI extraction
        try:
            from engine.tasks import sync_employee_skills
            sync_employee_skills.delay(str(employee.pk))
            messages.success(request, 'AI extraction re-triggered. Refresh in a moment.')
        except Exception as exc:
            logger.warning('Failed to dispatch re-process task: %s', exc)
            messages.error(request, 'Could not trigger AI extraction (Celery may be offline).')

    return redirect('workforce:employee_detail', pk=pk)


# ──────────────────────────────────────────
# Employee Creation (upload / manual)
# ──────────────────────────────────────────

@login_required
def employee_create_form(request):
    """Renders the employee creation page — upload + OR + SharePoint sync."""
    from integrations.models import IntegrationConfig
    sp_config = IntegrationConfig.objects.filter(
        provider=IntegrationConfig.Provider.SHAREPOINT,
        status=IntegrationConfig.Status.CONNECTED,
    ).exists()
    return render(request, 'workforce/employee_form.html', {'sp_connected': sp_config})


@login_required
@require_POST
def employee_upload(request):
    """
    Accepts up to 10 resume files (PDF/DOCX, each ≤ 1 MB), creates one Employee
    stub per file, pre-parses the text, and dispatches async AI extraction tasks.
    """
    MAX_FILES = 10
    MAX_SIZE = 1 * 1024 * 1024  # 1 MB

    resume_files = request.FILES.getlist('resume_file')
    if not resume_files:
        messages.error(request, 'Please select at least one resume file to upload.')
        return redirect('workforce:employee_create')

    if len(resume_files) > MAX_FILES:
        messages.error(request, f'Too many files — please upload a maximum of {MAX_FILES} resumes at a time.')
        return redirect('workforce:employee_create')

    # Validate all files before creating any records
    for f in resume_files:
        ext = f.name.rsplit('.', 1)[-1].lower()
        if ext not in ('pdf', 'docx', 'doc'):
            messages.error(request, f'"{f.name}" is not supported. Only PDF and DOCX files are accepted.')
            return redirect('workforce:employee_create')
        if f.size > MAX_SIZE:
            messages.error(request, f'"{f.name}" exceeds 1 MB. Please reduce the file size and try again.')
            return redirect('workforce:employee_create')

    from engine.tasks import _parse_binary_to_text, sync_employee_skills

    created_count = 0
    failed_names = []

    for resume_file in resume_files:
        ext = resume_file.name.rsplit('.', 1)[-1].lower()
        try:
            employee = Employee.objects.create(
                first_name='Processing',
                last_name='Resume',
                email=f'pending+{Employee.objects.count()}@internal',
                resume_file=resume_file,
                source='upload',
                created_by=request.user,
            )

            # Pre-parse text for the AI task
            try:
                resume_file.seek(0)
                binary = resume_file.read()
                raw_text = _parse_binary_to_text(binary, f'.{ext}')
                employee.profile_text = raw_text
                employee.save(update_fields=['profile_text'])
            except Exception as exc:
                logger.warning('Failed to pre-parse resume %s: %s', resume_file.name, exc)

            # Dispatch async AI extraction
            try:
                sync_employee_skills.delay(str(employee.pk))
            except Exception as exc:
                logger.warning('Failed to dispatch skill sync task for %s: %s', resume_file.name, exc)

            created_count += 1
        except Exception as exc:
            logger.error('Failed to create employee from %s: %s', resume_file.name, exc)
            failed_names.append(resume_file.name)

    if created_count:
        messages.success(
            request,
            f'✅ {created_count} resume{"s" if created_count > 1 else ""} uploaded! '
            'AI is extracting skills and building profiles in the background.'
        )
    if failed_names:
        messages.error(request, f'Failed to process: {", ".join(failed_names)}')

    return redirect('workforce:employee_list')


@login_required
@require_POST
def employee_create_manual(request):
    """Create an Employee from pasted resume text and dispatch AI extraction."""
    profile_text = request.POST.get('profile_text', '').strip()
    if not profile_text:
        messages.error(request, 'Please paste resume text before submitting.')
        return redirect('workforce:employee_create')

    employee = Employee.objects.create(
        first_name='Processing',
        last_name='Profile',
        email=f'pending+manual+{Employee.objects.count()}@internal',
        profile_text=profile_text,
        source='manual',
        created_by=request.user,
    )

    try:
        from engine.tasks import sync_employee_skills
        sync_employee_skills.delay(str(employee.pk))
        messages.success(request, '✅ Profile saved! AI extraction is running in the background.')
    except Exception as exc:
        logger.warning('Failed to dispatch skill sync task: %s', exc)
        messages.warning(request, 'Profile saved, but AI extraction needs Celery to be running.')

    return redirect('workforce:employee_detail', pk=employee.pk)


# ──────────────────────────────────────────
# Find Candidates — entry point for analysis
# ──────────────────────────────────────────

@login_required
def find_candidates(request, requirement_pk):
    """
    Renders the animated analysis page.
    Alpine.js polls /engine/api/find-candidates/<pk>/ for live progress.
    """
    req = get_object_or_404(Requirement, pk=requirement_pk)
    return render(request, 'engine/find_candidates.html', {'requirement': req})


# ──────────────────────────────────────────
# AJAX: Skill filter autocomplete
# ──────────────────────────────────────────

@login_required
@require_GET
def skill_autocomplete(request):
    """Return skill names matching ?q= for the filter sidebar."""
    q = request.GET.get('q', '').strip()
    skills = Skill.objects.filter(normalized_name__icontains=q.lower())[:20]
    return JsonResponse({'results': [{'id': s.pk, 'name': s.name} for s in skills]})
