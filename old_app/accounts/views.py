from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_http_methods
from django.http import JsonResponse
from django.utils import timezone
from django.db.models import Sum, Count, Q
from accounts.models import User, Role, JobInterviewerAssignment, Organization, OrganizationInvite
from accounts.permissions import require_role
import json
from services import email_service


# ─── Login / Logout ──────────────────────────────────────────────────────────

@ensure_csrf_cookie
def login_view(request):
    """Handle user login."""
    if request.user.is_authenticated:
        return redirect('dashboard')

    error = None
    if request.method == 'POST':
        email = request.POST.get('email', '').strip()
        password = request.POST.get('password', '')
        remember = request.POST.get('remember') == 'on'

        user = authenticate(request, email=email, password=password)

        if user is not None:
            login(request, user)
            if not remember:
                request.session.set_expiry(0)
            user.last_login = timezone.now()
            user.save(update_fields=['last_login'])

            next_page = request.GET.get('next')
            return redirect(next_page or 'dashboard')
        else:
            error = 'Invalid email or password. Please try again.'

    return render(request, 'accounts/login.html', {'error': error})


@login_required
def logout_view(request):
    """Log the user out."""
    logout(request)
    return redirect('login')


# ─── Signup ──────────────────────────────────────────────────────────────────

@ensure_csrf_cookie
def signup_view(request):
    """Public signup — creates Organization + Admin user."""
    if request.user.is_authenticated:
        return redirect('dashboard')

    error = None
    if request.method == 'POST':
        first_name = request.POST.get('first_name', '').strip()
        last_name  = request.POST.get('last_name', '').strip()
        email      = request.POST.get('email', '').strip()
        password   = request.POST.get('password', '')
        confirm_pw = request.POST.get('confirm_password', '')

        if not all([first_name, email, password]):
            error = 'First name, email and password are required.'
        elif len(password) < 8:
            error = 'Password must be at least 8 characters.'
        elif password != confirm_pw:
            error = 'Passwords do not match.'
        elif User.objects.filter(email=email).exists():
            error = 'An account with this email already exists.'
        else:
            # Create org (placeholder name — filled in during onboarding)
            org = Organization.objects.create(
                name=f"{first_name}'s Organization",
                plan='free',
                subscription_status='active',
                onboarding_completed=False,
                max_users=5,
                max_jobs=10,
            )
            user = User.objects.create_user(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
                role=Role.ADMIN,
                organization=org,
                onboarding_step=0,
                is_active=True,
                is_verified=False,
            )
            login(request, user)
            return redirect('/onboarding/')

    return render(request, 'accounts/signup.html', {'error': error})


# ─── Onboarding ──────────────────────────────────────────────────────────────

@login_required
@ensure_csrf_cookie
def onboarding_view(request):
    """Onboarding wizard page."""
    # If already done, skip to dashboard
    if request.user.organization and request.user.organization.onboarding_completed:
        return redirect('dashboard')
    return render(request, 'accounts/onboarding.html')


@login_required
@require_http_methods(['POST'])
def onboarding_complete_api(request):
    """Save onboarding data and mark org as onboarded."""
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)

    org = request.user.organization
    if not org:
        # User reached onboarding without an org (e.g. seeded/migrated account) — create one now
        org = Organization.objects.create(
            name=body.get('company_name') or f"{request.user.first_name or request.user.email}'s Organization",
            plan='free',
            subscription_status='active',
            onboarding_completed=False,
            max_users=5,
            max_jobs=10,
        )
        request.user.organization = org
        request.user.save(update_fields=['organization'])

    # Step 1 — company info
    org.name             = body.get('company_name', org.name)
    org.website          = body.get('website', org.website)
    # Step 2 — team info
    org.industry         = body.get('industry', org.industry)
    org.company_size     = body.get('company_size', org.company_size)
    # Step 3 — use case
    org.primary_use_case = body.get('primary_use_case', org.primary_use_case)
    # Step 4 — discovery
    org.how_did_you_hear  = body.get('how_did_you_hear', org.how_did_you_hear)
    # Mark complete
    org.onboarding_completed = True
    org.save()

    request.user.onboarding_step = 5
    request.user.save(update_fields=['onboarding_step'])

    # Step 5 — invite teammates (create invite records)
    invites_created = []
    for inv in body.get('invites', []):
        inv_email = inv.get('email', '').strip()
        inv_role  = inv.get('role', Role.HR)
        if inv_email and inv_role in [r[0] for r in Role.choices]:
            # Check if user with that email already exists in org
            existing = User.objects.filter(email=inv_email, organization=org).first()
            if not existing:
                # Create a pre-created user or just an invite record
                invite = _create_invite(org, request.user, inv_email, inv_role)
                invites_created.append({'email': inv_email, 'invite_url': _invite_url(request, invite.token)})

    return JsonResponse({
        'status': 'success',
        'invites': invites_created,
    })


# ─── Dashboard / Pages ───────────────────────────────────────────────────────

@login_required
@ensure_csrf_cookie
def dashboard(request):
    """Dashboard page."""
    return render(request, 'accounts/dashboard.html')


@login_required
@ensure_csrf_cookie
def profile_view(request):
    """Profile page — all roles can access."""
    return render(request, 'accounts/profile.html')


@login_required
@ensure_csrf_cookie
@require_role('admin')
def settings_view(request):
    """Settings page — admin only."""
    return render(request, 'accounts/settings.html')


@login_required
@ensure_csrf_cookie
def interviewer_dashboard_view(request):
    """Interviewer dashboard — shows assigned candidates."""
    return render(request, 'pipeline/interviewer_dashboard.html')


# ─── Invite System ───────────────────────────────────────────────────────────

def accept_invite_view(request, token):
    """GitHub-style invite acceptance page."""
    invite = get_object_or_404(OrganizationInvite, token=token)

    context = {
        'invite': invite,
        'org': invite.organization,
        'is_valid': invite.is_valid,
    }

    if request.method == 'POST' and invite.is_valid:
        # Find the user with this email
        user = User.objects.filter(email=invite.email).first()
        if user:
            user.organization = invite.organization
            user.role = invite.role
            user.save(update_fields=['organization', 'role'])
            invite.status = OrganizationInvite.Status.ACCEPTED
            invite.accepted_at = timezone.now()
            invite.accepted_by = user
            invite.save(update_fields=['status', 'accepted_at', 'accepted_by'])
            login(request, user)
            return redirect('dashboard')
        else:
            context['error'] = 'No account found for this email. Please ask your admin to create your account first.'

    return render(request, 'accounts/accept_invite.html', context)


@login_required
@require_role('admin')
@require_http_methods(['POST'])
def create_invite_api(request):
    """Create an invite link for a new team member."""
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)

    email = body.get('email', '').strip()
    role  = body.get('role', Role.HR)

    if not email:
        return JsonResponse({'status': 'error', 'error': 'Email is required'}, status=400)
    if role not in [r[0] for r in Role.choices]:
        return JsonResponse({'status': 'error', 'error': 'Invalid role'}, status=400)

    org = request.user.organization
    invite = _create_invite(org, request.user, email, role)
    invite_url = _invite_url(request, invite.token)

    return JsonResponse({
        'status': 'success',
        'data': {
            'invite_id': invite.id,
            'email': invite.email,
            'role': invite.role,
            'invite_url': invite_url,
            'expires_at': invite.expires_at.isoformat(),
        }
    }, status=201)


@login_required
@require_role('admin')
@require_http_methods(['GET'])
def invites_list_api(request):
    """List all active invites for this org."""
    org = request.user.organization
    invites = OrganizationInvite.objects.filter(organization=org).order_by('-created_at')
    data = [
        {
            'id': i.id,
            'email': i.email,
            'role': i.role,
            'status': i.status,
            'expires_at': i.expires_at.isoformat(),
            'invite_url': _invite_url(request, i.token),
        }
        for i in invites
    ]
    return JsonResponse({'status': 'success', 'data': data})


# ─── Profile & Password APIs ─────────────────────────────────────────────────

@login_required
@require_http_methods(['GET', 'PUT'])
def profile_api(request):
    """GET/PUT own profile."""
    user = request.user
    if request.method == 'GET':
        data = _serialize_user(user)
        if user.organization:
            data['organization'] = {
                'id': user.organization.id,
                'name': user.organization.name,
                'slug': user.organization.slug,
                'plan': user.organization.plan,
                'company_size': user.organization.company_size,
                'industry': user.organization.industry,
            }
        return JsonResponse({'status': 'success', 'data': data})

    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)

    for field in ('first_name', 'last_name', 'email'):
        if field in body:
            setattr(user, field, body[field])
    user.save()
    return JsonResponse({'status': 'success', 'data': _serialize_user(user)})


@login_required
@require_http_methods(['PUT'])
def change_password_api(request):
    """Change own password."""
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)

    current = body.get('current_password', '')
    new_pw  = body.get('new_password', '')
    if not current or not new_pw:
        return JsonResponse({'status': 'error', 'error': 'Both current and new password are required'}, status=400)
    if not request.user.check_password(current):
        return JsonResponse({'status': 'error', 'error': 'Current password is incorrect'}, status=400)
    if len(new_pw) < 6:
        return JsonResponse({'status': 'error', 'error': 'New password must be at least 6 characters'}, status=400)

    request.user.set_password(new_pw)
    request.user.save(update_fields=['password'])
    return JsonResponse({'status': 'success', 'message': 'Password changed successfully'})


# ─── User Management APIs (org-scoped) ───────────────────────────────────────

@login_required
@require_role('admin')
@require_http_methods(['GET'])
def users_list_api(request):
    """List all users in current org — admin only."""
    org = request.user.organization
    users = User.objects.filter(organization=org).order_by('-created_at')
    data = []
    for u in users:
        d = _serialize_user(u)
        if u.role == Role.INTERVIEWER:
            d['assigned_jobs'] = list(
                JobInterviewerAssignment.objects.filter(interviewer=u)
                .select_related('job')
                .values_list('job__id', 'job__title')
            )
        data.append(d)
    return JsonResponse({'status': 'success', 'data': data})


@login_required
@require_role('admin')
@require_http_methods(['POST'])
def user_create_api(request):
    """Create a new user in current org — admin only."""
    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)

    email = body.get('email', '').strip()
    if not email:
        return JsonResponse({'status': 'error', 'error': 'Email is required'}, status=400)
    if User.objects.filter(email=email).exists():
        return JsonResponse({'status': 'error', 'error': 'User with this email already exists'}, status=400)

    role = body.get('role', Role.HR)
    if role not in [r[0] for r in Role.choices]:
        return JsonResponse({'status': 'error', 'error': f'Invalid role: {role}'}, status=400)

    password = body.get('password', 'changeme123')
    org = request.user.organization

    user = User.objects.create_user(
        email=email,
        password=password,
        first_name=body.get('first_name', ''),
        last_name=body.get('last_name', ''),
        role=role,
        organization=org,
        onboarding_step=0,
        is_active=False,
        is_verified=False,
    )

    # Assign jobs to interviewer
    if role == Role.INTERVIEWER:
        for jid in body.get('assigned_job_ids', []):
            JobInterviewerAssignment.objects.get_or_create(
                job_id=jid, interviewer=user,
                defaults={'assigned_by': request.user}
            )

    # Auto-create invite link
    invite = _create_invite(org, request.user, email, role)
    invite_url = _invite_url(request, invite.token)

    data = _serialize_user(user)
    data['invite_url'] = invite_url

    return JsonResponse({'status': 'success', 'data': data}, status=201)


@login_required
@require_role('admin')
@require_http_methods(['PUT', 'DELETE'])
def user_detail_api(request, user_id):
    """Update or deactivate a user — admin only. Org-scoped."""
    org = request.user.organization
    try:
        target = User.objects.get(id=user_id, organization=org)
    except User.DoesNotExist:
        return JsonResponse({'status': 'error', 'error': 'User not found'}, status=404)

    if request.method == 'DELETE':
        if target.id == request.user.id:
            return JsonResponse({'status': 'error', 'error': 'Cannot delete yourself'}, status=400)
            
        if request.GET.get('hard') == 'true':
            target.delete()
        else:
            target.is_active = False
            target.save(update_fields=['is_active'])
            
        return JsonResponse({'status': 'success'})

    try:
        body = json.loads(request.body)
    except json.JSONDecodeError:
        return JsonResponse({'status': 'error', 'error': 'Invalid JSON'}, status=400)

    # Email is editable only if the user has never logged in
    email_changed = False
    if 'email' in body:
        if target.last_login is not None:
            return JsonResponse(
                {'status': 'error', 'error': 'Email cannot be changed after the user has logged in'},
                status=400
            )
        new_email = body['email'].strip().lower()
        if not new_email:
            return JsonResponse({'status': 'error', 'error': 'Email cannot be blank'}, status=400)
        if User.objects.filter(email=new_email).exclude(id=target.id).exists():
            return JsonResponse({'status': 'error', 'error': 'A user with this email already exists'}, status=400)
        if new_email != target.email:
            email_changed = True
        target.email = new_email

    for field in ('first_name', 'last_name', 'role', 'is_active'):
        if field in body:
            setattr(target, field, body[field])
    target.save()

    if target.role == Role.INTERVIEWER and 'assigned_job_ids' in body:
        JobInterviewerAssignment.objects.filter(interviewer=target).delete()
        for jid in body['assigned_job_ids']:
            JobInterviewerAssignment.objects.create(
                job_id=jid, interviewer=target, assigned_by=request.user
            )

    # Send a new invite email when the admin changes the user's email address
    print(email_changed)
    if email_changed and target.is_active:
        new_invite = _create_invite(org, request.user, target.email, target.role)
        invite_url  = _invite_url(request, new_invite.token)
        email_service.send_email_changed_invite(
            to_email=target.email,
            invite_url=invite_url,
            org_name=org.name,
            role_display=target.get_role_display(),
            invited_by_name=request.user.full_name,
            expires_at=new_invite.expires_at,
        )

    return JsonResponse({'status': 'success', 'data': _serialize_user(target)})


@login_required
@require_http_methods(['GET'])
def interviewers_list_api(request):
    """List Interviewers in current org — for dropdowns (admin/hr)."""
    if request.user.role not in (Role.ADMIN, Role.HR):
        return JsonResponse({'status': 'error', 'error': 'Permission denied'}, status=403)
    org = request.user.organization
    print(Role.INTERVIEWER, org, org.id)
    interviewers = User.objects.filter(role=Role.INTERVIEWER, is_active=True, organization_id=org.id).order_by('first_name')
    print(f"interviewers: {interviewers}")
    data = [{'id': u.id, 'name': u.full_name, 'email': u.email} for u in interviewers]
    return JsonResponse({'status': 'success', 'data': data})


# ─── Subscription Info API ────────────────────────────────────────────────────

@login_required
@require_role('admin')
@require_http_methods(['GET'])
def subscription_info_api(request):
    """Return org subscription details — admin only."""
    org = request.user.organization
    if not org:
        return JsonResponse({'status': 'error', 'error': 'No organization found'}, status=400)

    from analytics.models import Analysis
    from django.utils import timezone
    import datetime

    # Analyses this billing cycle (from subscription start date or 30 days)
    # We use the org created_at as the billing anchor if no stripe data
    now = timezone.now()
    # Calculate the billing period start: same day-of-month as org creation
    org_day = org.created_at.day
    # Find this month's billing date
    try:
        cycle_start = now.replace(day=org_day, hour=0, minute=0, second=0, microsecond=0)
    except ValueError:
        # Day doesn't exist in this month (e.g. org created on 31st)
        import calendar
        last_day = calendar.monthrange(now.year, now.month)[1]
        cycle_start = now.replace(day=last_day, hour=0, minute=0, second=0, microsecond=0)

    if cycle_start > now:
        # Billing date is in the future this month → use last month's billing date
        if now.month == 1:
            cycle_start = cycle_start.replace(year=now.year - 1, month=12)
        else:
            cycle_start = cycle_start.replace(month=now.month - 1)
    
    first_analysis_date = Analysis.objects.filter(job__organization=org).order_by('created_at').first()
    if first_analysis_date:
        first_analysis_date = first_analysis_date.created_at

    total_analyses = Analysis.objects.filter(job__organization=org).count()
    total_analyses_current_cycle = Analysis.objects.filter(
        job__organization=org,
        created_at__gte=cycle_start,
    ).count()

    return JsonResponse({
        'status': 'success',
        'data': {
            'plan': org.plan,
            'plan_display': org.get_plan_display(),
            'subscription_status': org.subscription_status,
            'subscription_status_display': org.get_subscription_status_display(),
            'trial_ends_at': org.trial_ends_at.isoformat() if org.trial_ends_at else None,
            'billing_email': org.billing_email,
            'max_users': org.max_users,
            'max_jobs': org.max_jobs,
            'member_count': org.member_count,
            'stripe_customer_id': org.stripe_customer_id,
            'stripe_subscription_id': org.stripe_subscription_id,
            'analyses_this_cycle': total_analyses_current_cycle,
            'total_analyses': total_analyses,
            'first_analysis_date': first_analysis_date.isoformat() if first_analysis_date else None,
            'cycle_start': cycle_start.isoformat(),
            'org_name': org.name,
            'org_created_at': org.created_at.isoformat(),
        }
    })


# ─── AI Audit Log API ─────────────────────────────────────────────────────────

@login_required
@require_role('admin')
@require_http_methods(['GET'])
def ai_audit_log_api(request):
    """Return AI token usage audit log — admin only."""
    from analytics.models import TokenAudit

    org = request.user.organization
    page = int(request.GET.get('page', 1))
    per_page = int(request.GET.get('per_page', 50))
    offset = (page - 1) * per_page

    qs = TokenAudit.objects.filter(
        user__organization=org
    ).select_related('user', 'job', 'candidate').order_by('-created_at')

    total = qs.count()
    records = qs[offset:offset + per_page]

    # Aggregate totals
    agg = qs.aggregate(
        total_input=Sum('input_tokens'),
        total_output=Sum('output_tokens'),
        total_tokens=Sum('total_tokens'),
        total_cost=Sum('cost_usd'),
        total_calls=Count('id'),
    )

    data = []
    for r in records:
        data.append({
            'id': r.id,
            'operation': r.operation,
            'model': r.model,
            'input_tokens': r.input_tokens,
            'output_tokens': r.output_tokens,
            'total_tokens': r.total_tokens,
            'cost_usd': float(r.cost_usd),
            'response_time_ms': r.response_time_ms,
            'status': r.status,
            'error_message': r.error_message,
            'user_name': r.user.full_name if r.user else '—',
            'job_id': r.job_id,
            'candidate_id': r.candidate_id,
            'created_at': r.created_at.isoformat(),
        })

    return JsonResponse({
        'status': 'success',
        'data': {
            'records': data,
            'total': total,
            'page': page,
            'per_page': per_page,
            'aggregates': {
                'total_input_tokens': agg['total_input'] or 0,
                'total_output_tokens': agg['total_output'] or 0,
                'total_tokens': agg['total_tokens'] or 0,
                'total_cost_usd': float(agg['total_cost'] or 0),
                'total_calls': agg['total_calls'] or 0,
            }
        }
    })


# ─── Analysis Count API (navbar badge) ───────────────────────────────────────

@login_required
@require_http_methods(['GET'])
def analysis_count_api(request):
    """Return the total analysis count for the current org member (for navbar badge)."""
    from analytics.models import Analysis
    from django.utils import timezone

    org = request.user.organization
    if not org:
        return JsonResponse({'status': 'success', 'data': {'count': 0, 'cycle_start': None}})

    # Billing cycle start (same logic as subscription_info_api)
    now = timezone.now()
    org_day = org.created_at.day
    try:
        cycle_start = now.replace(day=org_day, hour=0, minute=0, second=0, microsecond=0)
    except ValueError:
        import calendar
        last_day = calendar.monthrange(now.year, now.month)[1]
        cycle_start = now.replace(day=last_day, hour=0, minute=0, second=0, microsecond=0)

    if cycle_start > now:
        if now.month == 1:
            cycle_start = cycle_start.replace(year=now.year - 1, month=12)
        else:
            cycle_start = cycle_start.replace(month=now.month - 1)

    count = Analysis.objects.filter(
        job__organization=org,
        created_at__gte=cycle_start,
    ).count()

    return JsonResponse({
        'status': 'success',
        'data': {
            'count': count,
            'cycle_start': cycle_start.strftime('%d %b %Y'),
        }
    })


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _serialize_user(user):
    return {
        'id': user.id,
        'email': user.email,
        'first_name': user.first_name,
        'last_name': user.last_name,
        'full_name': user.full_name,
        'role': user.role,
        'role_display': user.get_role_display(),
        'is_active': user.is_active,
        'is_verified': user.is_verified,
        'onboarding_step': user.onboarding_step,
        'last_login': user.last_login.isoformat() if user.last_login else None,
        'created_at': user.created_at.isoformat() if user.created_at else None,
    }


def _create_invite(org, invited_by, email, role, send_email: bool = True):
    """
    Create or re-create an OrganizationInvite record.

    Automatically sends an invite email to the recipient unless
    send_email=False is explicitly passed (e.g. for internal re-invites
    where a separate email type is used by the caller).
    """
    from datetime import timedelta
    # Revoke any previous pending invite for same email+org
    OrganizationInvite.objects.filter(
        organization=org, email=email, status=OrganizationInvite.Status.PENDING
    ).update(status=OrganizationInvite.Status.REVOKED)

    invite = OrganizationInvite.objects.create(
        organization=org,
        invited_by=invited_by,
        email=email,
        role=role,
        token=OrganizationInvite.generate_token(),
        expires_at=timezone.now() + timedelta(days=7),
    )

    if send_email:
        # Build the absolute invite URL — we need a request object for this,
        # but _create_invite doesn't receive one.  We use the site domain from
        # settings if available, falling back to a relative path.
        from django.conf import settings as _settings
        base = getattr(_settings, 'SITE_URL', None)
        if base:
            invite_url = f"{base.rstrip('/')}/accept-invite/{invite.token}/"
        else:
            invite_url = f"/accept-invite/{invite.token}/"

        inviter_name = invited_by.full_name if invited_by else 'Your Admin'
        from accounts.models import Role as _Role
        role_display = dict(_Role.choices).get(role, role.capitalize())

        email_service.send_invite_email(
            to_email=email,
            invite_url=invite_url,
            org_name=org.name,
            role_display=role_display,
            invited_by_name=inviter_name,
            expires_at=invite.expires_at,
        )

    return invite


def _invite_url(request, token):
    return request.build_absolute_uri(f'/accept-invite/{token}/')


