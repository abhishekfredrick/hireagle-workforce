"""Feedback API endpoint."""
from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from feedback.models import Feedback


@csrf_exempt
@login_required
@require_http_methods(["POST"])
def submit_feedback(request):
    """Submit text feedback."""
    try:
        message = request.POST.get('message', '').strip()
        page_url = request.POST.get('page_url', '')

        if not message:
            return JsonResponse({'error': 'Feedback message is required'}, status=400)

        feedback = Feedback(
            user=request.user,
            message=message,
            page_url=page_url,
        )
        feedback.save()

        return JsonResponse({
            'status': 'success',
            'message': 'Feedback submitted successfully'
        }, status=201)

    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)
