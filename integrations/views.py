"""
integrations/views.py — Settings Hub views for managing external connections.
"""
import logging

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from integrations.models import IntegrationConfig, SyncLog
from services.sharepoint_service import SharePointAuthError, SharePointService

logger = logging.getLogger('integrations')


# ─────────────────────────────────────────────────────────────────────────────
# Settings Hub  (GET /settings/)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def settings_hub(request):
    """
    Renders the main Settings page with tabs.
    The Integrations tab shows tiles for all available external sources.
    """
    sp_config, _ = IntegrationConfig.objects.get_or_create(
        provider=IntegrationConfig.Provider.SHAREPOINT
    )
    gd_config, _ = IntegrationConfig.objects.get_or_create(
        provider=IntegrationConfig.Provider.GOOGLE_DRIVE
    )

    return render(request, 'integrations/settings_hub.html', {
        'sp_config':  sp_config,
        'gd_config':  gd_config,
        'page_title': 'Settings',
        'active_tab': 'integrations',
    })


# ─────────────────────────────────────────────────────────────────────────────
# SharePoint Configuration  (GET /settings/integrations/sharepoint/)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def sharepoint_config(request):
    """
    Renders the dedicated SharePoint configuration and sync status page.
    Decrypts credentials and passes a safe display dict to the template —
    the client_secret is never sent to the browser.
    """
    sp_config, _ = IntegrationConfig.objects.get_or_create(
        provider=IntegrationConfig.Provider.SHAREPOINT
    )
    sp_latest_log = SyncLog.objects.filter(integration=sp_config).first()

    # Decrypt credentials for pre-filling the form (omit client_secret)
    raw_creds = sp_config.get_credentials()
    sp_creds = {
        'tenant_id':   raw_creds.get('tenant_id', ''),
        'client_id':   raw_creds.get('client_id', ''),
        'has_secret':  bool(raw_creds.get('client_secret')),
        'source_url':  raw_creds.get('source_url', ''),
        'folder_name': raw_creds.get('folder_name', ''),
        'folder_path': raw_creds.get('folder_path', ''),
        'site_name':   raw_creds.get('site_name', ''),
        'file_count':  raw_creds.get('file_count', 0),
    }

    return render(request, 'integrations/sharepoint_config.html', {
        'sp_config':     sp_config,
        'sp_creds':      sp_creds,
        'sp_latest_log': sp_latest_log,
        'page_title':    'SharePoint Integration',
    })


# ─────────────────────────────────────────────────────────────────────────────
# Connect to SharePoint  (POST /settings/integrations/sharepoint/connect/)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def connect_sharepoint(request):
    """
    Validates Azure credentials + resolves the SharePoint folder URL via Graph API.
    On success, saves all credentials encrypted in the DB and marks CONNECTED.
    Does NOT trigger any file download.

    Accepts:
        tenant_id, client_id, client_secret, folder_url
    """
    if not request.user.is_admin:
        messages.error(request, 'Only administrators can configure integrations.')
        return redirect('integrations:sharepoint_config')

    tenant_id     = request.POST.get('tenant_id', '').strip()
    client_id     = request.POST.get('client_id', '').strip()
    client_secret = request.POST.get('client_secret', '').strip()
    folder_url    = request.POST.get('folder_url', '').strip()

    if not all([tenant_id, client_id, client_secret, folder_url]):
        messages.error(request, 'All four fields are required.')
        return redirect('integrations:sharepoint_config')

    config, _ = IntegrationConfig.objects.get_or_create(
        provider=IntegrationConfig.Provider.SHAREPOINT
    )

    # Build partial credentials — drive_id is empty until resolve_folder_url fills it
    partial_creds = {
        'tenant_id':     tenant_id,
        'client_id':     client_id,
        'client_secret': client_secret,
        'drive_id':      '',
    }

    try:
        svc         = SharePointService(partial_creds)
        folder_info = svc.resolve_folder_url(folder_url)
        # folder_info = {drive_id, folder_id, folder_name, folder_path, site_name, file_count, source_url}

        full_credentials = {**partial_creds, **folder_info}
        config.set_credentials(full_credentials)   # encrypts and saves
        config.mark_connected()

        messages.success(
            request,
            f'Connected to "{folder_info["folder_name"]}" on {folder_info["site_name"]} '
            f'— {folder_info["file_count"]:,} items found.'
        )
        logger.info(
            'SharePoint connected by user %s — folder: %s (drive=%s)',
            request.user.pk, folder_info['folder_name'], folder_info['drive_id'],
        )

    except SharePointAuthError as exc:
        config.mark_error(str(exc))
        messages.error(request, f'Connection failed: {exc}')
        logger.warning('SharePoint connect failed for user %s: %s', request.user.pk, exc)

    return redirect('integrations:sharepoint_config')


# ─────────────────────────────────────────────────────────────────────────────
# Validate Folder URL  (POST /settings/integrations/sharepoint/validate-folder/)
# AJAX — resolves a URL without saving, used by the "Check" button in the form
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def validate_sharepoint_folder(request):
    """
    AJAX endpoint: resolves a SharePoint folder URL and returns metadata
    (folder name, site name, file count) without saving anything to the DB.
    Used by the live "Check Folder" button in the config form.

    Requires the integration to already be connected (credentials saved).
    """
    if not request.user.is_admin:
        return JsonResponse({'ok': False, 'error': 'Only administrators can validate folders.'}, status=403)

    folder_url = request.POST.get('folder_url', '').strip()
    if not folder_url:
        return JsonResponse({'ok': False, 'error': 'folder_url is required.'}, status=400)

    config = IntegrationConfig.objects.filter(
        provider=IntegrationConfig.Provider.SHAREPOINT,
        status=IntegrationConfig.Status.CONNECTED,
    ).first()

    if not config:
        return JsonResponse(
            {'ok': False, 'error': 'SharePoint is not connected. Verify credentials first.'},
            status=400,
        )

    try:
        svc  = SharePointService(config.get_credentials())
        info = svc.resolve_folder_url(folder_url)
        return JsonResponse({'ok': True, **info})
    except SharePointAuthError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)


# ─────────────────────────────────────────────────────────────────────────────
# Disconnect SharePoint  (POST /settings/integrations/sharepoint/disconnect/)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def disconnect_sharepoint(request):
    """Clears all SharePoint credentials (encrypted + legacy) and resets state."""
    if not request.user.is_admin:
        messages.error(request, 'Only administrators can disconnect integrations.')
        return redirect('integrations:sharepoint_config')

    config, _ = IntegrationConfig.objects.get_or_create(
        provider=IntegrationConfig.Provider.SHAREPOINT
    )
    config.credentials_encrypted = ''
    config.credentials_json      = {}
    config.sync_metadata         = {}
    config.status                = IntegrationConfig.Status.DISCONNECTED
    config.error_message         = ''
    config.save(update_fields=[
        'credentials_encrypted', 'credentials_json', 'sync_metadata',
        'status', 'error_message', 'updated_at',
    ])
    messages.info(request, 'SharePoint integration has been disconnected and credentials cleared.')
    logger.info('SharePoint disconnected by user %s', request.user.pk)
    return redirect('integrations:sharepoint_config')


# ─────────────────────────────────────────────────────────────────────────────
# Trigger Sync  (POST /settings/integrations/sharepoint/sync/ — AJAX)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
@require_POST
def trigger_sharepoint_sync(request):
    """
    Called by the 'Sync Now' button on the SharePoint config page and the
    Employee Creation page. Fires the master Celery task and returns JSON
    so the frontend can show live progress.

    Accessible by admins and HR users.
    """
    if not (request.user.is_admin or request.user.is_hr):
        return JsonResponse({'ok': False, 'error': 'Insufficient permissions.'}, status=403)

    config = IntegrationConfig.objects.filter(
        provider=IntegrationConfig.Provider.SHAREPOINT,
        status=IntegrationConfig.Status.CONNECTED,
    ).first()

    if not config:
        return JsonResponse({'ok': False, 'error': 'SharePoint is not connected.'}, status=400)

    # Late import to avoid startup issues if broker not running
    from engine.tasks import sync_sharepoint_main_task
    task = sync_sharepoint_main_task.delay(str(config.pk))
    logger.info('SharePoint sync triggered by user %s — task %s', request.user.pk, task.id)
    return JsonResponse({'ok': True, 'task_id': task.id, 'message': 'Sync started in background.'})


# ─────────────────────────────────────────────────────────────────────────────
# Sync Status  (GET /settings/integrations/sharepoint/sync/status/)
# ─────────────────────────────────────────────────────────────────────────────

@login_required
def sync_status(request):
    """Returns the latest SyncLog entry as JSON for live progress polling."""
    config = IntegrationConfig.objects.filter(
        provider=IntegrationConfig.Provider.SHAREPOINT,
    ).first()

    if not config:
        return JsonResponse({'connected': False})

    log = SyncLog.objects.filter(integration=config).first()
    return JsonResponse({
        'connected': config.is_connected,
        'status':    config.status,
        'last_sync': {
            'result':       log.result if log else None,
            'files_found':  log.files_found if log else 0,
            'files_ok':     log.files_ok if log else 0,
            'files_failed': log.files_failed if log else 0,
            'started_at':   log.started_at.isoformat() if log else None,
            'finished_at':  log.finished_at.isoformat() if (log and log.finished_at) else None,
        },
    })
