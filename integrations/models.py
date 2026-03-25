"""
integrations app — Models for managing external SaaS data source connections.

Designed to be extensible: adding Workday, Google Drive, HRIS etc. later
requires only a new `provider` choice and its credentials JSON shape.
"""
import json
import uuid
from django.db import models
from django.utils import timezone


def _uuid():
    return uuid.uuid4().hex


class IntegrationConfig(models.Model):
    """
    Stores the configuration and live state of a single external integration.

    One row per provider per organisation. The `credentials_json` field holds
    provider-specific auth data (tenant_id, client_id, etc.) as encrypted JSON
    so we never add separate model fields for each provider's variables.

    The `sync_metadata` field stores the Microsoft Graph `@odata.deltaLink`
    so that subsequent syncs only retrieve changed/new files, not the full corpus.
    """

    class Provider(models.TextChoices):
        SHAREPOINT  = 'sharepoint',   'Microsoft SharePoint'
        GOOGLE_DRIVE = 'google_drive', 'Google Drive'
        WORKDAY     = 'workday',      'Workday HCM'

    class Status(models.TextChoices):
        DISCONNECTED = 'disconnected', 'Disconnected'
        CONNECTED    = 'connected',    'Connected'
        ERROR        = 'error',        'Error'

    id               = models.CharField(primary_key=True, max_length=32, default=_uuid, editable=False)
    provider         = models.CharField(max_length=30, choices=Provider.choices, unique=True, db_index=True)
    status           = models.CharField(max_length=20, choices=Status.choices, default=Status.DISCONNECTED, db_index=True)
    credentials_json = models.JSONField(
        default=dict,
        blank=True,
        help_text='Legacy plaintext credentials. New writes go to credentials_encrypted.',
    )
    credentials_encrypted = models.TextField(
        blank=True,
        default='',
        help_text='Fernet-encrypted JSON blob of all provider credentials. Always preferred over credentials_json.',
    )
    sync_metadata    = models.JSONField(
        default=dict,
        blank=True,
        help_text='Runtime sync state — stores Graph API delta token, last sync timestamp, counts, etc.',
    )
    last_connected_at = models.DateTimeField(null=True, blank=True)
    error_message     = models.TextField(blank=True, default='')
    created_at        = models.DateTimeField(auto_now_add=True)
    updated_at        = models.DateTimeField(auto_now=True)

    class Meta:
        db_table  = 'wf_integration_configs'
        ordering  = ['provider']
        verbose_name        = 'Integration Config'
        verbose_name_plural = 'Integration Configs'

    def mark_connected(self) -> None:
        """Convenience method — call after a successful test_connection()."""
        self.status = self.Status.CONNECTED
        self.error_message = ''
        self.last_connected_at = timezone.now()
        self.save(update_fields=['status', 'error_message', 'last_connected_at', 'updated_at'])

    def mark_error(self, message: str) -> None:
        self.status = self.Status.ERROR
        self.error_message = message
        self.save(update_fields=['status', 'error_message', 'updated_at'])

    @property
    def is_connected(self) -> bool:
        return self.status == self.Status.CONNECTED

    @property
    def delta_token(self) -> str | None:
        return self.sync_metadata.get('delta_token')

    def save_delta_token(self, token: str) -> None:
        self.sync_metadata['delta_token'] = token
        self.sync_metadata['last_sync_at'] = timezone.now().isoformat()
        self.save(update_fields=['sync_metadata', 'updated_at'])

    def set_credentials(self, creds: dict) -> None:
        """
        Encrypt and persist credentials to the DB.
        Clears the legacy plaintext field so nothing sensitive is stored in plain JSON.
        Requires CREDENTIALS_ENCRYPTION_KEY in Django settings.
        """
        from cryptography.fernet import Fernet
        from django.conf import settings
        f = Fernet(settings.CREDENTIALS_ENCRYPTION_KEY.encode())
        self.credentials_encrypted = f.encrypt(json.dumps(creds).encode()).decode()
        self.credentials_json = {}  # wipe legacy plaintext
        self.save(update_fields=['credentials_encrypted', 'credentials_json', 'updated_at'])

    def get_credentials(self) -> dict:
        """
        Decrypt and return credentials dict.
        Falls back to the legacy plaintext field for rows created before encryption was added.
        """
        import logging
        _log = logging.getLogger('integrations')
        if self.credentials_encrypted:
            from cryptography.fernet import Fernet
            from django.conf import settings
            key = settings.CREDENTIALS_ENCRYPTION_KEY
            if not key:
                _log.error('get_credentials: CREDENTIALS_ENCRYPTION_KEY is not set — cannot decrypt.')
                return {}
            f = Fernet(key.encode())
            return json.loads(f.decrypt(self.credentials_encrypted.encode()).decode())
        # Fallback: legacy plaintext credentials_json (pre-encryption rows)
        if self.credentials_json:
            _log.warning(
                'get_credentials: falling back to plaintext credentials_json for %s. '
                'Reconnect SharePoint to migrate to encrypted storage.',
                self.provider,
            )
        return self.credentials_json

    def __str__(self):
        return f"{self.get_provider_display()} [{self.status}]"


class SyncLog(models.Model):
    """
    Audit log for each sync run — tracks file totals and error counts.
    This powers the Audit Trail in the Integrations Settings Hub.
    """

    class Result(models.TextChoices):
        SUCCESS   = 'success',   'Success'
        PARTIAL   = 'partial',   'Partial (some errors)'
        FAILED    = 'failed',    'Failed'
        RUNNING   = 'running',   'In Progress'

    integration  = models.ForeignKey(IntegrationConfig, on_delete=models.CASCADE, related_name='sync_logs')
    result       = models.CharField(max_length=20, choices=Result.choices, default=Result.RUNNING)
    files_found  = models.PositiveIntegerField(default=0)
    files_ok     = models.PositiveIntegerField(default=0)
    files_failed = models.PositiveIntegerField(default=0)
    error_summary = models.TextField(blank=True, default='')
    started_at   = models.DateTimeField(default=timezone.now)
    finished_at  = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'wf_sync_logs'
        ordering = ['-started_at']

    @property
    def duration_seconds(self) -> int | None:
        if self.finished_at:
            return int((self.finished_at - self.started_at).total_seconds())
        return None

    def __str__(self):
        return f"[{self.integration.provider}] {self.started_at:%Y-%m-%d %H:%M} – {self.result}"
