from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.http import Http404

from analytics.models import Analysis, InterviewQuestion


@login_required
def analysis_detail(request, analysis_id):
    # Verify analysis exists and belongs to the user's organisation
    analysis = get_object_or_404(
        Analysis,
        pk=analysis_id,
        job__organization=request.user.organization,
    )
    return render(request, 'analytics/analysis_detail.html', {'analysis_id': analysis_id})


@login_required
def interview_questions(request, questions_id):
    # Verify interview question set exists and belongs to the user's organisation
    iq = get_object_or_404(
        InterviewQuestion,
        pk=questions_id,
        analysis__job__organization=request.user.organization,
    )
    return render(request, 'analytics/interview_questions.html', {'questions_id': questions_id})


@login_required
def token_audit(request):
    # Only admins can access the token audit page
    if request.user.role != 'admin':
        raise Http404
    return render(request, 'analytics/token_audit.html')
