"""
Data migration: create per-user organizations and seed all existing data.

- lucy.chen@recruitai.com → Organization: Elverve (all Jobs/Candidates linked here)
- All other users → individual placeholder orgs
- All users marked onboarding_step=5 (already onboarded)
- All orgs: onboarding_completed=True, plan='free', subscription_status='active'
"""
from django.db import migrations
from django.utils.text import slugify
import uuid


ORG_MAP = {
    'lucy.chen@recruitai.com':  ('Elverve', 'elverve'),
    'john.nolan@recruitai.com': ('Nolan Ventures', 'nolan-ventures'),
    'angela@recruitai.com':     ('Angela & Co', 'angela-co'),
    'nyla@recruitai.com':       ('Nyla Group', 'nyla-group'),
    'tim@recruitai.com':        ('Tim Solutions', 'tim-solutions'),
    'wesley@recruitai.com':     ('Wesley Corp', 'wesley-corp'),
    'wade@recruitai.com':       ('Wade Partners', 'wade-partners'),
}

LUCY_EMAIL = 'lucy.chen@recruitai.com'


def forwards(apps, schema_editor):
    Organization = apps.get_model('accounts', 'Organization')
    User = apps.get_model('accounts', 'User')
    Job = apps.get_model('jobs', 'Job')
    Candidate = apps.get_model('candidates', 'Candidate')

    from services.utils import generate_uuid

    created_orgs = {}

    # Create one org per known user
    for email, (name, slug) in ORG_MAP.items():
        # Ensure unique slug
        final_slug = slug
        n = 1
        while Organization.objects.filter(slug=final_slug).exists():
            final_slug = f'{slug}-{n}'
            n += 1

        org = Organization.objects.create(
            id=generate_uuid(),
            name=name,
            slug=final_slug,
            plan='free',
            subscription_status='active',
            onboarding_completed=True,
            max_users=5,
            max_jobs=10,
        )
        created_orgs[email] = org

    # Assign orgs to users & mark everyone as onboarded
    for user in User.objects.all():
        org = created_orgs.get(user.email)
        if org is None:
            # Unknown user — create their own org
            base = f'{user.first_name or "user"}-{user.last_name or "org"}'.lower().replace(' ', '-') or 'user-org'
            slug = base
            nn = 1
            while Organization.objects.filter(slug=slug).exists():
                slug = f'{base}-{nn}'
                nn += 1
            org = Organization.objects.create(
                id=generate_uuid(),
                name=f'{user.first_name or user.email.split("@")[0].title()} Org',
                slug=slug,
                plan='free',
                subscription_status='active',
                onboarding_completed=True,
                max_users=5,
                max_jobs=10,
            )
        user.organization = org
        user.onboarding_step = 5
        user.save(update_fields=['organization', 'onboarding_step'])

    # Find Elverve org and link all existing Jobs/Candidates to it
    elverve_org = created_orgs.get(LUCY_EMAIL)
    if elverve_org:
        Job.objects.filter(organization__isnull=True).update(organization=elverve_org)
        Candidate.objects.filter(organization__isnull=True).update(organization=elverve_org)


def backwards(apps, schema_editor):
    Organization = apps.get_model('accounts', 'Organization')
    User = apps.get_model('accounts', 'User')
    User.objects.all().update(organization=None, onboarding_step=5)
    Organization.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0004_organization_user_onboarding_step_user_organization_and_more'),
        ('jobs', '0003_job_organization'),
        ('candidates', '0003_candidate_organization'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
