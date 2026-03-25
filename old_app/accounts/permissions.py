"""
Role-based access control decorators — Django Pro pattern.

Usage:
    @require_role('admin')           # admin only
    @require_role('admin', 'hr')     # admin or hr
    @require_job_access              # interviewer must be assigned to the job
"""
from functools import wraps
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import redirect
from accounts.models import Role, JobInterviewerAssignment


def require_role(*allowed_roles):
    """
    Decorator that restricts view access to users with one of the given roles.
    Works for both page views (returns 403 HTML) and API views (returns JSON).
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('login')
            if request.user.role not in allowed_roles:
                # If the request expects JSON, return JSON 403
                if request.content_type == 'application/json' or request.headers.get('Accept') == 'application/json':
                    return JsonResponse({'status': 'error', 'error': 'Permission denied'}, status=403)
                return HttpResponseForbidden(
                    '<h2 style="font-family:Inter,sans-serif;padding:2rem;">403 — You do not have permission to access this page.</h2>'
                )
            return view_func(request, *args, **kwargs)
        return _wrapped
    return decorator


def require_job_access(view_func):
    """
    Decorator for views that take a job_id parameter.
    Admins and HR pass through. Interviewers must be assigned to the job.
    """
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        # Admin / HR — always allowed
        if request.user.role in (Role.ADMIN, Role.HR):
            return view_func(request, *args, **kwargs)
        # Interviewer — check job assignment
        job_id = kwargs.get('job_id') or kwargs.get('pk')
        if job_id and JobInterviewerAssignment.objects.filter(
            job_id=job_id, interviewer=request.user
        ).exists():
            return view_func(request, *args, **kwargs)
        return JsonResponse({'status': 'error', 'error': 'You are not assigned to this job'}, status=403)
    return _wrapped
