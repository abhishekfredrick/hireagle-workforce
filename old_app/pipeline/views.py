"""Pipeline views — page rendering."""
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import Http404

from jobs.models import Job


@login_required
def pipeline_board_view(request, job_id):
    """Render the Kanban pipeline board page for a single job."""
    # Verify the job exists and belongs to the user's organisation
    job = get_object_or_404(Job, pk=job_id, organization=request.user.organization)
    return render(request, 'pipeline/pipeline_board.html', {'job_id': job_id})


@login_required
def global_pipeline_view(request):
    """Render the global pipeline page showing all jobs' pipelines."""
    return render(request, 'pipeline/global_pipeline.html')
