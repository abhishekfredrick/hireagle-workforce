from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import Http404

from jobs.models import Job
from accounts.models import Organization


@login_required
def job_create(request):
    return render(request, 'jobs/job_create.html')


@login_required
def job_detail(request, job_id):
    # Verify the job exists AND belongs to the user's organisation
    job = get_object_or_404(Job, pk=job_id, organization=request.user.organization)
    return render(request, 'jobs/job_detail.html', {'job_id': job_id})


@login_required
def requirements_view(request):
    # Interviewers cannot access requirements — redirect them to 404
    if request.user.role == 'interviewer':
        raise Http404
    return render(request, 'jobs/requirements.html')
