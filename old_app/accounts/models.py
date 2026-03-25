import secrets
import uuid
from django.db import models
from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.utils.text import slugify
from services.utils import generate_uuid


class Role(models.TextChoices):
    """Application roles."""
    ADMIN = 'admin', 'Admin'
    HR = 'hr', 'HR'
    INTERVIEWER = 'interviewer', 'Interviewer'


# ─── Organization ───────────────────────────────────────────────────────────

class CompanySize(models.TextChoices):
    XS = '1-10', '1–10 employees'
    S  = '11-50', '11–50 employees'
    M  = '51-200', '51–200 employees'
    L  = '201-500', '201–500 employees'
    XL = '500+', '500+ employees'


class Plan(models.TextChoices):
    FREE       = 'free', 'Free'
    STARTER    = 'starter', 'Starter'
    PRO        = 'pro', 'Pro'
    ENTERPRISE = 'enterprise', 'Enterprise'
    CUSTOM     = 'custom', 'Early Access Program'


class SubscriptionStatus(models.TextChoices):
    ACTIVE    = 'active', 'Active'
    TRIALING  = 'trialing', 'Trialing'
    PAST_DUE  = 'past_due', 'Past Due'
    CANCELED  = 'canceled', 'Canceled'
    UNPAID    = 'unpaid', 'Unpaid'
    INCOMPLETE = 'incomplete', 'Incomplete'


class Organization(models.Model):
    """Tenant root — every user, job, candidate belongs to one org."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=200, unique=True, db_index=True)
    industry = models.CharField(max_length=100, blank=True, default='')
    company_size = models.CharField(max_length=20, choices=CompanySize.choices, blank=True, default='')
    website = models.URLField(blank=True, default='')
    logo_url = models.CharField(max_length=500, blank=True, default='')

    # Onboarding context
    primary_use_case = models.CharField(max_length=100, blank=True, default='')
    how_did_you_hear = models.CharField(max_length=100, blank=True, default='')
    onboarding_completed = models.BooleanField(default=False)

    # ── Stripe / Billing ─────────────────────────────────────────────────────
    plan = models.CharField(max_length=20, choices=Plan.choices, default=Plan.FREE)
    stripe_customer_id = models.CharField(max_length=100, blank=True, null=True, db_index=True)
    stripe_subscription_id = models.CharField(max_length=100, blank=True, null=True)
    subscription_status = models.CharField(
        max_length=20, choices=SubscriptionStatus.choices,
        default=SubscriptionStatus.ACTIVE,
    )
    trial_ends_at = models.DateTimeField(null=True, blank=True)
    billing_email = models.EmailField(blank=True, default='')

    # ── Seats & Limits ────────────────────────────────────────────────────────
    max_users = models.IntegerField(default=5)
    max_jobs  = models.IntegerField(default=10)

    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'organizations'
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.name) or 'org'
            slug = base
            n = 1
            while Organization.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug = f'{base}-{n}'
                n += 1
            self.slug = slug
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    @property
    def is_on_paid_plan(self):
        return self.plan in (Plan.STARTER, Plan.PRO, Plan.ENTERPRISE)

    @property
    def member_count(self):
        return self.members.filter(is_active=True).count()


# ─── User Manager ────────────────────────────────────────────────────────────

class UserManager(BaseUserManager):
    """Custom manager for email-based authentication."""

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError('Email is required')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('is_active', True)
        extra_fields.setdefault('role', Role.ADMIN)
        extra_fields.setdefault('onboarding_step', 5)
        return self.create_user(email, password, **extra_fields)


# ─── User ──────────────────────────────────────────────────────────────────

class User(AbstractBaseUser):
    """Custom user model with email-based authentication."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    email = models.EmailField(max_length=255, unique=True)

    # Override AbstractBaseUser's `password` field to map to the existing `password_hash` column
    password = models.CharField(max_length=255, db_column='password_hash')

    first_name = models.CharField(max_length=100, blank=True, default='')
    last_name = models.CharField(max_length=100, blank=True, default='')
    role = models.CharField(max_length=50, choices=Role.choices, default=Role.HR)

    # ── Organization ───────────────────────────────────────────────────────
    organization = models.ForeignKey(
        Organization, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='members', db_column='organization_id',
    )

    # ── Onboarding ────────────────────────────────────────────────────────
    # 5 = fully onboarded (use for existing/seeded users)
    onboarding_step = models.IntegerField(default=5)

    is_active = models.BooleanField(default=True)
    is_verified = models.BooleanField(default=False)
    is_staff = models.BooleanField(default=False)
    is_superuser = models.BooleanField(default=False)
    last_login = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = UserManager()

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = []

    class Meta:
        db_table = 'users'

    def set_password(self, raw_password):
        """Hash password using werkzeug (compatible with existing Flask data)."""
        from werkzeug.security import generate_password_hash
        self.password = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        """Verify password using werkzeug (compatible with existing Flask data)."""
        from werkzeug.security import check_password_hash
        return check_password_hash(self.password, raw_password)

    def __str__(self):
        return self.email

    def has_perm(self, perm, obj=None):
        return self.is_admin_role or self.is_superuser

    def has_module_perms(self, app_label):
        return True

    @property
    def full_name(self):
        return f'{self.first_name} {self.last_name}'.strip() or self.email

    @property
    def is_admin_role(self):
        return self.role == Role.ADMIN

    @property
    def is_hr_role(self):
        return self.role == Role.HR

    @property
    def is_interviewer_role(self):
        return self.role == Role.INTERVIEWER

    @property
    def onboarding_complete(self):
        return self.onboarding_step >= 5


# ─── Organization Invite ──────────────────────────────────────────────────

class OrganizationInvite(models.Model):
    """Invite-link based team joining — no email required."""

    class Status(models.TextChoices):
        PENDING  = 'pending', 'Pending'
        ACCEPTED = 'accepted', 'Accepted'
        EXPIRED  = 'expired', 'Expired'
        REVOKED  = 'revoked', 'Revoked'

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='invites')
    invited_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='sent_invites'
    )
    email = models.EmailField()
    role = models.CharField(max_length=50, choices=Role.choices, default=Role.HR)
    token = models.CharField(max_length=64, unique=True, db_index=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    accepted_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name='accepted_invites'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'organization_invites'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['token']),
            models.Index(fields=['organization', 'status']),
        ]

    @staticmethod
    def generate_token():
        return secrets.token_urlsafe(48)

    def __str__(self):
        return f'Invite {self.email} → {self.organization.name} ({self.status})'

    @property
    def is_valid(self):
        from django.utils import timezone
        return self.status == self.Status.PENDING and self.expires_at > timezone.now()


# ─── Job Interviewer Assignment ───────────────────────────────────────────

class JobInterviewerAssignment(models.Model):
    """Links an interviewer to a job they are allowed to access."""

    id = models.CharField(max_length=36, primary_key=True, default=generate_uuid, editable=False)
    job = models.ForeignKey('jobs.Job', on_delete=models.CASCADE, related_name='interviewer_assignments')
    interviewer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='job_assignments')
    assigned_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='interviewer_assignments_made')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'job_interviewer_assignments'
        unique_together = [('job', 'interviewer')]
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.interviewer.email} → {self.job_id}'
