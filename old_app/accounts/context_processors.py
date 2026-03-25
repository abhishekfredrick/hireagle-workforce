"""
Template context processors for the accounts app.
"""


def user_role_context(request):
    """Inject the user's role into every template context as 'user_role'."""
    if request.user.is_authenticated:
        return {'user_role': request.user.role or ''}
    return {'user_role': ''}
