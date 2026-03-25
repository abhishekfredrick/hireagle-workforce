"""
accounts app — Custom User model for Workforce Intelligence Platform.
"""
from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """
    Extended User model with workforce-specific fields.
    AbstractUser provides: username, email, first_name, last_name,
    is_staff, is_active, date_joined, password handling, etc.
    """
    class Role(models.TextChoices):
        ADMIN   = 'admin',   'Admin'
        HR      = 'hr',      'HR Manager'
        MANAGER = 'manager', 'People Manager'
        VIEWER  = 'viewer',  'Viewer'

    email = models.EmailField(unique=True)

    # Org fields
    organization_name = models.CharField(max_length=255, blank=True)
    department        = models.CharField(max_length=150, blank=True)
    job_title         = models.CharField(max_length=150, blank=True)
    role              = models.CharField(max_length=20, choices=Role.choices, default=Role.VIEWER)

    # Manager relationship (self-referential, nullable for top-level managers)
    manager = models.ForeignKey(
        'self',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='direct_reports',
    )

    USERNAME_FIELD  = 'email'
    REQUIRED_FIELDS = ['username']

    class Meta:
        db_table   = 'wf_users'
        verbose_name       = 'User'
        verbose_name_plural = 'Users'

    def __str__(self):
        return f"{self.get_full_name()} <{self.email}>"

    @property
    def is_admin(self):
        return self.role == self.Role.ADMIN or self.is_superuser

    @property
    def is_hr(self):
        return self.role in (self.Role.HR, self.Role.ADMIN) or self.is_superuser

    @property
    def is_manager(self):
        return self.role in (self.Role.MANAGER, self.Role.HR, self.Role.ADMIN) or self.is_superuser
