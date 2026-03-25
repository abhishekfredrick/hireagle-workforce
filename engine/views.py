"""
engine app — API views for the Redeployment Engine flow.

/engine/api/find-candidates/<requirement_pk>/    → Alpine.js polling endpoint (Step 1)
/engine/api/filtered-candidates/<req_pk>/        → apply filters (Step 2)
/engine/api/run-analysis/                        → trigger bulk AI (Step 3)
/engine/api/analysis-status/<requirement_pk>/   → poll analysis results (Step 4)
/engine/results/<requirement_pk>/               → final scored list page
"""
import json
import logging

from django.contrib.auth.decorators import login_required
from django.db.models import (
    Case, Count, IntegerField, Q, Sum, Value, When
)
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST

from engine.models import MatchAnalysis
from workforce.models import Employee, EmployeeSkill, Requirement, RequirementSkill, Skill

logger = logging.getLogger('engine')


# ──────────────────────────────────────────────────────────
# Step 1 & 2: Find and filter matching candidates
# ──────────────────────────────────────────────────────────

@login_required
@require_GET
def api_find_candidates(request, requirement_pk):
    """
    Returns unallocated employees ranked by their weighted skill match score
    against the requirement's RequirementSkill priority table.

    Ranking uses a pure DB-side SUM of weight values (High=3/Med=2/Low=1)
    across every matching EmployeeSkill → RequirementSkill pair.
    Zero-score candidates are excluded.
    Falls back to showing all active, unallocated employees if the requirement
    has no linked RequirementSkill rows yet (e.g. mock/draft data).
    Supports sidebar filter params: skills[], min_exp, max_exp, location.
    """
    req = get_object_or_404(Requirement, pk=requirement_pk)

    # ── Base queryset: active, unallocated employees ──────────────────────────
    base_qs = (
        Employee.objects
        .filter(status='active', is_allocated=False)
        .prefetch_related('employee_skills__skill')
    )

    # ── check if this requirement has weighted skills populated ───────────────
    req_skill_weights = (
        RequirementSkill.objects
        .filter(requirement=req)
        .values('skill_id', 'weight')
    )
    has_weighted_skills = req_skill_weights.exists()

    if has_weighted_skills:
        # ── Priority-weighted annotation (core logic) ─────────────────────────
        # Build Case/When clauses for each required skill × its weight.
        # SUM() aggregates across all matching pairs; order_by '-match_score'
        # sorts the full employee pool at the database level.
        weight_cases = [
            When(
                employee_skills__skill_id=row['skill_id'],
                then=row['weight'],
            )
            for row in req_skill_weights
        ]
        qs = (
            base_qs
            .annotate(
                match_score=Sum(
                    Case(*weight_cases, default=Value(0), output_field=IntegerField())
                )
            )
            .filter(match_score__gt=0)   # only candidates with ≥1 matching skill
            .order_by('-match_score')    # highest total weight first
        )
    else:
        # Fallback: no requirement skills linked yet — return all unallocated
        qs = base_qs

    # ── Sidebar filters (applied AFTER priority ordering) ─────────────────────
    skill_ids = request.GET.getlist('skills[]')
    if skill_ids:
        for sid in skill_ids:
            qs = qs.filter(employee_skills__skill_id=sid)
        qs = qs.distinct()

    min_exp = request.GET.get('min_exp')
    max_exp = request.GET.get('max_exp')
    if min_exp:
        qs = qs.filter(experience_years__gte=float(min_exp))
    if max_exp:
        qs = qs.filter(experience_years__lte=float(max_exp))

    location = request.GET.get('location', '').strip()
    if location:
        qs = qs.filter(location__icontains=location)

    # ── Skill density aggregation (for the stat bar in the header) ────────────
    employee_ids = list(qs.values_list('pk', flat=True)[:200])
    total = len(employee_ids)

    skill_density = []
    if total > 0 and has_weighted_skills:
        # Count how many filtered employees hold each required skill,
        # ordered by the requirement skill's weight (most critical first)
        density_qs = (
            EmployeeSkill.objects
            .filter(employee_id__in=employee_ids, skill__requirement_skills__requirement=req)
            .values('skill__name', 'skill__requirement_skills__weight', 'skill__requirement_skills__priority')
            .annotate(count=Count('employee_id'))
            .order_by('-skill__requirement_skills__weight', '-count')
        )
        skill_density = [
            {
                'name':       row['skill__name'],
                'count':      row['count'],
                'percentage': round(row['count'] / total * 100),
                'priority':   row['skill__requirement_skills__priority'],
                'weight':     row['skill__requirement_skills__weight'],
            }
            for row in density_qs
        ]

    # ── Serialise employee list for frontend ──────────────────────────────────
    employees_data = [
        {
            'id':               emp.pk,
            'name':             emp.full_name,
            'title':            emp.current_title,
            'department':       emp.department,
            'location':         emp.location,
            'experience_years': float(emp.experience_years),
            'skills':           [es.skill.name for es in emp.employee_skills.all()[:8]],
            'match_score':      getattr(emp, 'match_score', None),
        }
        for emp in qs[:100]  # hard cap at 100 for JSON payload size
    ]

    return JsonResponse({
        'total':        total,
        'employees':    employees_data,
        'skill_density': skill_density,
    })


# ──────────────────────────────────────────────────────────
# Step 3: Trigger bulk AI analysis
# ──────────────────────────────────────────────────────────

@login_required
@require_POST
def api_run_analysis(request):
    """
    Accepts a JSON body: { requirement_id, employee_ids: [] }
    Dispatches the Celery bulk task and returns the task group result.
    """
    from engine.tasks import run_bulk_match_analysis

    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, AttributeError):
        return JsonResponse({'error': 'Invalid JSON body'}, status=400)

    requirement_id = data.get('requirement_id')
    employee_ids   = data.get('employee_ids', [])

    if not requirement_id or not employee_ids:
        return JsonResponse({'error': 'requirement_id and employee_ids are required'}, status=400)

    req = get_object_or_404(Requirement, pk=requirement_id)

    result = run_bulk_match_analysis.delay(
        requirement_id=requirement_id,
        employee_ids=employee_ids,
        user_id=str(request.user.pk),
    )

    return JsonResponse({'dispatched': len(employee_ids), 'task_id': result.id})


# ──────────────────────────────────────────────────────────
# Step 4: Poll analysis progress
# ──────────────────────────────────────────────────────────

@login_required
@require_GET
def api_analysis_status(request, requirement_pk):
    """
    Returns the count of done/pending/running/failed analyses for a requirement.
    Alpine.js polls this until all are done then navigates to results page.
    """
    analyses = MatchAnalysis.objects.filter(requirement_id=requirement_pk)
    
    ids_param = request.GET.get('ids')
    expected_total = 0
    if ids_param:
        emp_ids = [eid for eid in ids_param.split(',') if eid.strip()]
        analyses = analyses.filter(employee_id__in=emp_ids)
        expected_total = len(emp_ids)

    total_found = analyses.count()
    done        = analyses.filter(status=MatchAnalysis.Status.DONE).count()
    running     = analyses.filter(status=MatchAnalysis.Status.RUNNING).count()
    pending     = analyses.filter(status=MatchAnalysis.Status.PENDING).count()
    failed      = analyses.filter(status=MatchAnalysis.Status.FAILED).count()

    is_complete = False
    if expected_total > 0:
        # Complete if DB has actually created the rows and they're all done/failed
        if total_found == expected_total and (done + failed) == expected_total:
            is_complete = True
    else:
        if total_found > 0 and (done + failed) == total_found:
            is_complete = True

    counts = {
        'total':   expected_total if expected_total > 0 else total_found,
        'done':    done,
        'running': running,
        'pending': pending,
        'failed':  failed,
        'complete': is_complete,
    }
    return JsonResponse(counts)


# ──────────────────────────────────────────────────────────
# Results page
# ──────────────────────────────────────────────────────────

@login_required
def analysis_results(request, requirement_pk):
    """
    Renders the final scored candidate list for a requirement.
    Queries MatchAnalysis ordered by overall_score desc.
    Uses select_related to avoid N+1 on employee data.
    """
    req = get_object_or_404(Requirement, pk=requirement_pk)
    analyses = (
        MatchAnalysis.objects
        .filter(requirement=req, status=MatchAnalysis.Status.DONE)
    )

    ids_param = request.GET.get('ids')
    if ids_param:
        emp_ids = [eid for eid in ids_param.split(',') if eid.strip()]
        analyses = analyses.filter(employee_id__in=emp_ids)

    analyses = analyses.select_related('employee').order_by('-overall_score')

    return render(request, 'engine/analysis_results.html', {
        'requirement': req,
        'analyses':    analyses,
    })


# ──────────────────────────────────────────────────────────
# Individual candidate analysis deep-dive
# ──────────────────────────────────────────────────────────

@login_required
def analysis_detail(request, match_id):
    """
    Deep-dive page for a single MatchAnalysis result.
    Shows the SVG ring chart, all 6 sub-scores, strengths/gaps, and recommendations.
    """
    analysis = get_object_or_404(
        MatchAnalysis.objects.select_related('employee', 'requirement', 'requested_by'),
        pk=match_id,
    )
    return render(request, 'engine/analysis_detail.html', {'analysis': analysis})


# ──────────────────────────────────────────────────────────
# Bulk Job Admin Dashboard
# ──────────────────────────────────────────────────────────

@login_required
def bulk_job_list(request):
    """
    Admin-facing page listing all historical background batch jobs.
    Allows HR to monitor processing state and error summaries.
    """
    from engine.models import BulkJob
    jobs = (
        BulkJob.objects
        .select_related('requirement', 'requested_by')
        .prefetch_related('items')
        .order_by('-created_at')[:50]          # Cap at 50 most recent
    )
    return render(request, 'engine/bulk_job_list.html', {'jobs': jobs})


@login_required
def bulk_job_detail(request, job_id):
    """Detail view for a single BulkJob with its individual item states."""
    from engine.models import BulkJob
    job = get_object_or_404(
        BulkJob.objects.select_related('requirement', 'requested_by').prefetch_related(
            'items__employee', 'items__analysis',
        ),
        pk=job_id,
    )
    return render(request, 'engine/bulk_job_detail.html', {'job': job})
