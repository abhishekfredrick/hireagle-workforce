"""Main URL configuration."""
from django.contrib import admin
from django.urls import path, include
from django.http import JsonResponse
from django.utils import timezone
from django.shortcuts import render
from django.conf import settings


def health_check(request):
    return JsonResponse({'status': 'healthy', 'timestamp': timezone.now().isoformat()})


def custom_404_view(request, exception=None):
    """Render the branded 404 page for any not-found error."""
    return render(request, '404.html', status=404)


urlpatterns = [
    path('admin/', admin.site.urls),
    path('health', health_check, name='health'),
    path('', include('accounts.urls')),
    path('', include('jobs.urls')),
    path('', include('candidates.urls')),
    path('', include('analytics.urls')),
    path('', include('bulk_ops.urls')),
    path('', include('feedback.urls')),
    path('', include('agent.urls')),
    path('', include('pipeline.urls')),
]

# Preview the 404 page in development at /404/
if settings.DEBUG:
    urlpatterns += [path('404/', custom_404_view)]

# Custom error handlers — picked up by Django automatically (active when DEBUG=False)
handler404 = custom_404_view
