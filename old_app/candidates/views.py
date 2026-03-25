from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import Http404

from candidates.models import Candidate


@login_required
def candidates_list(request):
    # Interviewers cannot see the candidates list
    if request.user.role == 'interviewer':
        raise Http404
    return render(request, 'candidates/candidates_list.html')


@login_required
def candidate_detail(request, candidate_id):
    # Verify candidate exists and belongs to the user's organisation
    candidate = get_object_or_404(
        Candidate,
        pk=candidate_id,
        organization=request.user.organization,
    )
    return render(request, 'candidates/candidate_detail.html', {'candidate_id': candidate_id})
