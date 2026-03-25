"""
Custom middleware for the HireAgle application.
"""
from django.shortcuts import render


class Custom404Middleware:
    """
    Intercepts all HTTP 404 responses and renders the branded 404 page.

    Django's handler404 is only active when DEBUG=False. This middleware
    ensures our custom 404.html is shown in BOTH development and production,
    for every type of 404 — missing URLs, get_object_or_404, Http404, etc.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)

        # Only intercept HTML 404 responses (not API JSON 404s)
        if response.status_code == 404:
            content_type = response.get('Content-Type', '')
            if 'text/html' in content_type or not content_type:
                return render(request, '404.html', status=404)

        return response
