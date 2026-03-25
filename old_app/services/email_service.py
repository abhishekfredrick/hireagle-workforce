"""
Email service for HireAgle transactional emails.

Uses Django's built-in email backend pointed at SendGrid's SMTP relay.
No extra packages required — works with django.core.mail out of the box.

All email sending is fire-and-forget: errors are logged but never raised
to the caller so a failed mail never breaks the main request flow.
"""
import logging
from typing import Optional

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string

logger = logging.getLogger('accounts')


# ─── Public API ──────────────────────────────────────────────────────────────

def send_invite_email(
    *,
    to_email: str,
    invite_url: str,
    org_name: str,
    role_display: str,
    invited_by_name: str,
    expires_at,                 # datetime
) -> bool:
    """
    Send a team-invite email to a newly invited user.

    Returns True on success, False on failure.  Never raises.
    """
    subject = f"You've been invited to join {org_name} on HireAgle"

    context = {
        'invite_url': invite_url,
        'org_name': org_name,
        'role_display': role_display,
        'invited_by_name': invited_by_name,
        'expires_at': expires_at,
        'support_email': settings.DEFAULT_SUPPORT_EMAIL,
        'logo_url': "https://hireagle-nest.s3.amazonaws.com/static/hireagle_logo_white.png",
    }

    return _send(
        subject=subject,
        to_email=to_email,
        text_template='emails/invite_email.txt',
        html_template='emails/invite_email.html',
        context=context,
    )


def send_email_changed_invite(
    *,
    to_email: str,
    invite_url: str,
    org_name: str,
    role_display: str,
    invited_by_name: str,
    expires_at,
) -> bool:
    """
    Send an invite email after an admin updates a user's email address.
    The message clarifies this is because their login email was changed.
    """
    subject = f"Your HireAgle login email has been updated — {org_name}"

    context = {
        'invite_url': invite_url,
        'org_name': org_name,
        'role_display': role_display,
        'invited_by_name': invited_by_name,
        'expires_at': expires_at,
        'email_changed': True,
        'support_email': settings.DEFAULT_SUPPORT_EMAIL,
        'logo_url': "https://hireagle-nest.s3.amazonaws.com/static/hireagle_logo_white.png",
    }

    return _send(
        subject=subject,
        to_email=to_email,
        text_template='emails/invite_email.txt',
        html_template='emails/invite_email.html',
        context=context,
    )


# ─── Internal helpers ─────────────────────────────────────────────────────────

def _send(
    *,
    subject: str,
    to_email: str,
    text_template: str,
    html_template: str,
    context: dict,
) -> bool:
    """
    Render templates and send a multipart email via Django's email backend.
    Logs the error and returns False instead of raising on failure.
    """
    try:
        text_body = render_to_string(text_template, context)
        html_body = render_to_string(html_template, context)

        msg = EmailMultiAlternatives(
            subject=subject,
            body=text_body,
            from_email=f'HireAgle <{settings.DEFAULT_FROM_EMAIL}>',
            to=[to_email],
        )
        msg.attach_alternative(html_body, 'text/html')
        msg.send(fail_silently=False)

        logger.info("✅ Email sent: '%s' → %s", subject, to_email)
        return True

    except Exception as exc:
        logger.error(
            "❌ Failed to send email '%s' → %s: %s: %s",
            subject, to_email, type(exc).__name__, exc,
            exc_info=True,
        )
        return False
