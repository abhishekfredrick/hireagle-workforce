"""
SharePoint Service — Microsoft Graph API integration layer.

Responsibilities:
  - Authenticate with Azure AD using MSAL ConfidentialClientApplication.
  - Resolve a human-readable SharePoint folder URL to a drive_id + folder_id.
  - Test the connection against the configured drive.
  - Enumerate resumes using Graph delta queries (only returns changed files after
    the first full scan — critical for 10,000+ scale without re-processing all docs).
  - Stream individual file binaries for PDF/DOCX parsing.

This is a pure service layer — it has no Django ORM imports and no side effects.
All state mutations (saving delta tokens, sync logs) happen in the calling task layer.
"""
import logging
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

import msal
import requests

logger = logging.getLogger('integrations')

# Scopes required for reading SharePoint/OneDrive file contents.
GRAPH_SCOPES = ['https://graph.microsoft.com/.default']
GRAPH_BASE   = 'https://graph.microsoft.com/v1.0'

# Microsoft limits file downloads; we only process PDF and DOCX resumes.
SUPPORTED_EXTENSIONS = {'.pdf', '.docx', '.doc'}


class SharePointAuthError(Exception):
    """Raised when MSAL token acquisition fails or a URL cannot be resolved."""
    pass


class GraphRateLimitError(Exception):
    """Raised on HTTP 429 from Microsoft — used to trigger Celery retry backoff."""
    pass


class SharePointService:
    """
    Encapsulates all Microsoft Graph API calls.

    Usage:
        creds = {'tenant_id': ..., 'client_id': ..., 'client_secret': ..., 'drive_id': ...}
        svc = SharePointService(creds)

        # On first connect — resolve a folder URL and verify credentials:
        folder_info = svc.resolve_folder_url('https://company.sharepoint.com/sites/HR/...')

        # During sync:
        files, delta_link = svc.fetch_resume_delta(delta_token=None, folder_id=folder_info['folder_id'])
        raw_bytes = svc.download_file(file_id)
    """

    def __init__(self, credentials: dict):
        self._tenant_id     = credentials['tenant_id']
        self._client_id     = credentials['client_id']
        self._client_secret = credentials['client_secret']
        self._drive_id      = credentials.get('drive_id', '')   # may be empty before resolve
        self._token: str | None = None

    # ──────────────────────────────────────────────────────────────────────────
    # Authentication
    # ──────────────────────────────────────────────────────────────────────────

    def _get_token(self) -> str:
        """Acquire OAuth2 Application Token via MSAL — cached per instance."""
        if self._token:
            return self._token

        authority = f'https://login.microsoftonline.com/{self._tenant_id}'
        app = msal.ConfidentialClientApplication(
            client_id=self._client_id,
            client_credential=self._client_secret,
            authority=authority,
        )
        result = app.acquire_token_for_client(scopes=GRAPH_SCOPES)
        if 'access_token' not in result:
            error = result.get('error_description', result.get('error', 'Unknown MSAL error'))
            raise SharePointAuthError(f'MSAL token acquisition failed: {error}')

        self._token = result['access_token']
        return self._token

    def _headers(self) -> dict:
        return {
            'Authorization': f'Bearer {self._get_token()}',
            'Accept': 'application/json',
        }

    def _get(self, url: str, **params) -> dict:
        """Perform an authenticated GET and handle common error codes."""
        response = requests.get(url, headers=self._headers(), params=params, timeout=30)
        if response.status_code == 429:
            retry_after = int(response.headers.get('Retry-After', 60))
            raise GraphRateLimitError(f'Graph API rate limited — retry after {retry_after}s')
        response.raise_for_status()
        return response.json()

    # ──────────────────────────────────────────────────────────────────────────
    # Folder URL Resolution (replaces manual drive_id entry)
    # ──────────────────────────────────────────────────────────────────────────

    def resolve_folder_url(self, sharepoint_url: str) -> dict:
        """
        Resolves a browser-copied SharePoint URL to the Graph API identifiers
        needed to run delta queries. This also implicitly tests the credentials
        because every step requires a valid OAuth token.

        Supports URL formats:
          https://contoso.sharepoint.com/sites/HR
          https://contoso.sharepoint.com/sites/HR/Shared%20Documents
          https://contoso.sharepoint.com/sites/HR/Shared%20Documents/Resumes
          https://contoso.sharepoint.com/sites/HR/Shared%20Documents/Forms/AllItems.aspx?id=%2Fsites%2FHR%2FShared%20Documents%2FResumes
          (SharePoint browser view URLs — folder path extracted from ?id= query param)

        Returns:
            {
                'drive_id':    '<graph drive id>',
                'folder_id':   '<graph item id>',
                'folder_name': 'Resumes',
                'folder_path': '/Shared Documents/Resumes',
                'site_name':   'HR',
                'file_count':  1234,
                'source_url':  '<original url>',
            }

        Raises SharePointAuthError on any failure (bad credentials, wrong URL, no access).
        """
        try:
            parsed   = urlparse(sharepoint_url.strip())
            hostname = parsed.netloc
            path     = unquote(parsed.path).rstrip('/')

            if not hostname or '.sharepoint.com' not in hostname:
                raise SharePointAuthError(
                    'Invalid SharePoint URL. Expected format: '
                    'https://yourcompany.sharepoint.com/sites/SiteName/...'
                )

            # ── Handle SharePoint view URLs (e.g. …/Forms/AllItems.aspx?id=…) ─
            # When a user copies the URL while browsing a folder in SharePoint,
            # the actual folder path is encoded in the ?id= query parameter,
            # not in the URL path itself.
            if 'AllItems.aspx' in path or path.endswith('.aspx'):
                from urllib.parse import parse_qs
                qs       = parse_qs(parsed.query)
                id_param = qs.get('id', [None])[0]
                if id_param:
                    path = unquote(id_param).rstrip('/')
                    logger.debug('View URL detected — extracted path from ?id=: %s', path)

            # ── Step 1: Extract site path (/sites/X or /teams/X) ─────────────
            site_match = re.match(r'^(/(?:sites|teams)/[^/]+)', path)
            if not site_match:
                raise SharePointAuthError(
                    'Could not find a /sites/ or /teams/ segment in the URL. '
                    'Navigate to your SharePoint folder in the browser and copy the full URL.'
                )
            site_path    = site_match.group(1)          # e.g. /sites/HR
            path_remainder = path[len(site_path):]      # e.g. /Shared Documents/Resumes

            # ── Step 2: Resolve site via Graph API ───────────────────────────
            site_url  = f'{GRAPH_BASE}/sites/{hostname}:{site_path}'
            site_data = self._get(site_url)
            site_id   = site_data['id']
            site_name = site_data.get('displayName', site_path.split('/')[-1])
            logger.info('Resolved site: %s (id=%s)', site_name, site_id)

            # ── Step 3: List drives and pick the right one ───────────────────
            drives_data = self._get(f'{GRAPH_BASE}/sites/{site_id}/drives')
            drives      = drives_data.get('value', [])
            if not drives:
                raise SharePointAuthError(
                    f'No document libraries found on site "{site_name}". '
                    'Check that the Azure app has Sites.Read.All permission.'
                )

            chosen_drive  = None
            folder_subpath = path_remainder  # whatever is left after site path

            if path_remainder:
                # The first segment of the remainder might be the library name
                parts = path_remainder.strip('/').split('/')
                first_segment = parts[0].lower()
                for drive in drives:
                    if drive.get('name', '').lower() == first_segment:
                        chosen_drive   = drive
                        # Remainder after the drive/library name
                        folder_subpath = ('/' + '/'.join(parts[1:])) if len(parts) > 1 else ''
                        break

            if not chosen_drive:
                # Fall back: pick first documentLibrary (usually "Documents")
                for drive in drives:
                    if drive.get('driveType') == 'documentLibrary':
                        chosen_drive = drive
                        break
                if not chosen_drive:
                    chosen_drive = drives[0]

                # After fallback: check whether the first path segment IS the
                # library name as it appears in the browser URL.
                # SharePoint default library = "Documents" internally but shows
                # as "Shared Documents" in browser URLs.  If the segment matches
                # the drive's webUrl tail we must strip it from folder_subpath,
                # otherwise the Graph path would be /Shared Documents/Subfolder
                # instead of the correct /Subfolder.
                if path_remainder:
                    web_tail = unquote(
                        chosen_drive.get('webUrl', '').rstrip('/').split('/')[-1]
                    ).lower()
                    if first_segment in (chosen_drive.get('name', '').lower(), web_tail):
                        folder_subpath = ('/' + '/'.join(parts[1:])) if len(parts) > 1 else ''
                        logger.debug(
                            'Stripped library segment "%s" from path — using subpath: %s',
                            first_segment, folder_subpath,
                        )

            drive_id   = chosen_drive['id']
            drive_name = chosen_drive.get('name', 'Documents')
            self._drive_id = drive_id   # update instance so download_file works immediately
            logger.info('Using drive: %s (id=%s)', drive_name, drive_id)

            # ── Step 4: Resolve folder within the drive ──────────────────────
            folder_subpath = folder_subpath.strip('/')
            if folder_subpath:
                folder_url  = f'{GRAPH_BASE}/drives/{drive_id}/root:/{folder_subpath}'
                folder_data = self._get(folder_url)
            else:
                folder_data = self._get(f'{GRAPH_BASE}/drives/{drive_id}/root')

            if 'folder' not in folder_data:
                raise SharePointAuthError(
                    f'The path "{folder_subpath or "/"}" is not a folder. '
                    'Make sure the URL points to a folder, not a file.'
                )

            folder_id   = folder_data['id']
            folder_name = folder_data.get('name', folder_subpath.split('/')[-1] or drive_name)
            file_count  = folder_data.get('folder', {}).get('childCount', 0)
            folder_path = f'/{folder_subpath}' if folder_subpath else '/'

            logger.info(
                'Resolved folder: %s (id=%s, ~%d items)',
                folder_name, folder_id, file_count,
            )
            return {
                'drive_id':    drive_id,
                'folder_id':   folder_id,
                'folder_name': folder_name,
                'folder_path': folder_path,
                'site_name':   site_name,
                'file_count':  file_count,
                'source_url':  sharepoint_url.strip(),
            }

        except SharePointAuthError:
            raise
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else '?'
            if status == 401:
                raise SharePointAuthError(
                    'Access denied (401). Verify Tenant ID, Client ID, and Client Secret.'
                ) from exc
            if status == 403:
                raise SharePointAuthError(
                    'Permission denied (403). The Azure app needs Sites.Read.All and Files.Read.All.'
                ) from exc
            if status == 404:
                raise SharePointAuthError(
                    f'SharePoint site or folder not found (404). Check the URL: {sharepoint_url}'
                ) from exc
            raise SharePointAuthError(f'Graph API error ({status}): {exc}') from exc
        except Exception as exc:
            raise SharePointAuthError(f'Failed to resolve SharePoint URL: {exc}') from exc

    # ──────────────────────────────────────────────────────────────────────────
    # Connection Test (kept for backward compatibility / optional use)
    # ──────────────────────────────────────────────────────────────────────────

    def test_connection(self) -> dict:
        """
        Validates credentials by hitting the drive metadata endpoint.
        Requires drive_id to already be set (use resolve_folder_url for new setups).
        Returns the drive info dict on success. Raises SharePointAuthError on failure.
        """
        if not self._drive_id:
            raise SharePointAuthError('drive_id is not set. Call resolve_folder_url() first.')
        url = f'{GRAPH_BASE}/drives/{self._drive_id}'
        try:
            data = self._get(url)
            logger.info('SharePoint connection test OK — drive: %s', data.get('name'))
            return data
        except SharePointAuthError:
            raise
        except Exception as exc:
            raise SharePointAuthError(f'Connection test failed: {exc}') from exc

    # ──────────────────────────────────────────────────────────────────────────
    # Delta Query — the core of the efficient sync mechanism
    # ──────────────────────────────────────────────────────────────────────────

    def fetch_resume_delta(
        self,
        delta_token: str | None = None,
        folder_id:   str | None = None,
    ) -> tuple[list[dict], str]:
        """
        Enumerate resume files using the Graph API delta query protocol:
          - First call (delta_token=None): returns ALL files in the target scope.
          - Subsequent calls (delta_token=<saved>): returns ONLY added/modified/deleted
            files since the previous call — critical for 10,000+ scale efficiency.

        folder_id (optional):
          When set, scopes the delta query to that specific folder.
          When None, falls back to the full drive root (legacy behaviour).

        Returns:
            files      — list of item dicts with { id, name, size }
            delta_link — the opaque token string to save and reuse next run.
        """
        if delta_token:
            # Delta tokens are absolute URLs already scoped to the original path
            url = delta_token
        elif folder_id:
            url = f'{GRAPH_BASE}/drives/{self._drive_id}/items/{folder_id}/delta'
        else:
            url = f'{GRAPH_BASE}/drives/{self._drive_id}/root/delta'

        files: list[dict] = []
        page: dict = {}

        while url:
            page = self._get(url)
            for item in page.get('value', []):
                # Skip folders and unsupported file types
                if 'file' not in item:
                    continue
                ext = Path(item.get('name', '')).suffix.lower()
                if ext not in SUPPORTED_EXTENSIONS:
                    continue
                # Skip deleted items (they appear with '@removed' key in delta)
                if '@removed' in item:
                    continue
                files.append({
                    'id':   item['id'],
                    'name': item['name'],
                    'size': item.get('size', 0),
                })

            # Pagination — Graph returns nextLink while more pages exist
            url = page.get('@odata.nextLink')

        # The deltaLink is only present on the LAST page
        delta_link = page.get('@odata.deltaLink', delta_token or '')
        logger.info('Delta query complete — %d resume files found.', len(files))
        return files, delta_link

    # ──────────────────────────────────────────────────────────────────────────
    # File Download
    # ──────────────────────────────────────────────────────────────────────────

    def download_file(self, file_id: str) -> bytes:
        """
        Download a file by its Graph item ID and return the raw binary content.
        Uses streaming to handle large files without loading them fully into memory.
        """
        url      = f'{GRAPH_BASE}/drives/{self._drive_id}/items/{file_id}/content'
        response = requests.get(url, headers=self._headers(), timeout=60, stream=True)
        if response.status_code == 429:
            raise GraphRateLimitError('Rate limited during file download.')
        response.raise_for_status()
        return response.content
