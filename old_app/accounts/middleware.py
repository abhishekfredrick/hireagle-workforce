"""Onboarding middleware — blocks all app pages until onboarding is complete."""
from django.shortcuts import redirect


# Paths allowed before onboarding is complete (prefix matches)
_ALLOWED_PREFIXES = (
    '/onboarding',
    '/signup',
    '/login',
    '/logout',
    '/accept-invite',
    '/api/v1/onboarding',
    '/api/v1/signup',
    '/static',
    '/favicon.ico',
    '/admin',   # allow Django admin for superusers
)


class OnboardingMiddleware:
    """
    Enforces onboarding completion server-side.
    Cannot be bypassed via direct URL navigation.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)

        if (
            user is not None
            and user.is_authenticated
            and not user.is_superuser
        ):
            org = getattr(user, 'organization', None)
            # Redirect to onboarding if:
            #   - user has no organization yet, OR
            #   - the organization exists but onboarding hasn't been completed
            needs_onboarding = (org is None) or (not org.onboarding_completed)
            if needs_onboarding:
                path = request.path
                if not any(path.startswith(prefix) for prefix in _ALLOWED_PREFIXES):
                    return redirect('/onboarding/')

        return self.get_response(request)
