"""
ZipService — Safe ZIP archive extraction for bulk resume uploads.

Security measures implemented:
  1. Zip-bomb guard: reject if total uncompressed size > MAX_UNZIPPED_MB
  2. File count guard: reject if archive contains > MAX_FILES_IN_ZIP files
  3. Directory traversal guard: reject entries with '..' in their path
  4. Extension filter: only extract PDF / DOC / DOCX files
"""

import io
import logging
import os
import uuid
import zipfile

from django.conf import settings

logger = logging.getLogger(__name__)


class ZipService:
    MAX_UNZIPPED_MB = 200          # zip-bomb guard (200 MB total uncompressed)
    MAX_FILES_IN_ZIP = 10          # file count guard
    ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx'}

    @staticmethod
    def is_zip(file) -> bool:
        """Return True if the uploaded file is a ZIP archive."""
        name = getattr(file, 'name', '') or ''
        return name.lower().endswith('.zip')

    @staticmethod
    def extract(zip_file) -> list[dict]:
        """
        Validate and extract resumes from a ZIP upload.

        Args:
            zip_file: Django UploadedFile with a .zip extension.

        Returns:
            List of dicts, one per extracted file:
              {
                'file_path': str,     # absolute path on disk
                'filename': str,      # original filename
                'ext': str,           # lowercase extension (pdf / doc / docx)
              }

        Raises:
            ValueError: on any security violation or unsupported content.
        """
        # Read the uploaded file into memory so zipfile can seek it
        raw = zip_file.read()
        buf = io.BytesIO(raw)

        if not zipfile.is_zipfile(buf):
            raise ValueError("Uploaded file is not a valid ZIP archive.")

        buf.seek(0)
        results = []

        with zipfile.ZipFile(buf, 'r') as zf:
            members = zf.infolist()

            # ── Security check 1: zip-bomb guard ─────────────────────────
            total_uncompressed = sum(m.file_size for m in members)
            max_bytes = ZipService.MAX_UNZIPPED_MB * 1024 * 1024
            if total_uncompressed > max_bytes:
                raise ValueError(
                    f"ZIP file would extract to "
                    f"{total_uncompressed / 1024 / 1024:.1f} MB, "
                    f"which exceeds the {ZipService.MAX_UNZIPPED_MB} MB limit."
                )

            # ── Security check 2: file count guard ───────────────────────
            if len(members) > ZipService.MAX_FILES_IN_ZIP:
                raise ValueError(
                    f"ZIP contains {len(members)} files; "
                    f"maximum allowed is {ZipService.MAX_FILES_IN_ZIP}."
                )

            # ── Filter to allowed extensions ──────────────────────────────
            valid_members = []
            for member in members:
                # Skip directories
                if member.is_dir():
                    continue

                # Security check 3: directory traversal guard
                if '..' in member.filename or member.filename.startswith('/'):
                    logger.warning("ZIP traversal attempt blocked: %s", member.filename)
                    continue

                # Get the base filename (strip any sub-folders inside the ZIP)
                base_name = os.path.basename(member.filename)
                if not base_name:
                    continue

                ext = base_name.rsplit('.', 1)[-1].lower() if '.' in base_name else ''
                if ext not in ZipService.ALLOWED_EXTENSIONS:
                    logger.debug("Skipping unsupported file in ZIP: %s", member.filename)
                    continue

                # Per-file size check (honour BULK_MAX_FILE_SIZE_MB)
                max_file_bytes = int(settings.BULK_MAX_FILE_SIZE_MB * 1024 * 1024)
                if member.file_size > max_file_bytes:
                    raise ValueError(
                        f"File '{base_name}' inside ZIP is "
                        f"{member.file_size / 1024 / 1024:.1f} MB, "
                        f"which exceeds the {settings.BULK_MAX_FILE_SIZE_MB} MB per-file limit."
                    )

                valid_members.append((member, base_name, ext))

            if not valid_members:
                raise ValueError(
                    "ZIP contains no supported resume files (PDF, DOC, DOCX)."
                )

            if len(valid_members) > settings.BULK_MAX_FILES:
                raise ValueError(
                    f"ZIP contains {len(valid_members)} valid files; "
                    f"maximum allowed is {settings.BULK_MAX_FILES}."
                )

            # ── Extract to disk ───────────────────────────────────────────
            upload_dir = os.path.join(str(settings.MEDIA_ROOT), 'resumes')
            os.makedirs(upload_dir, exist_ok=True)

            for member, base_name, ext in valid_members:
                unique_name = f"{uuid.uuid4().hex}_{base_name}"
                dest_path = os.path.join(upload_dir, unique_name)

                with zf.open(member) as src, open(dest_path, 'wb') as dst:
                    dst.write(src.read())

                results.append({
                    'file_path': dest_path,
                    'filename': base_name,
                    'ext': ext,
                })
                logger.debug("Extracted from ZIP: %s → %s", base_name, dest_path)

        logger.info(
            "ZIP extraction complete: %d files extracted from %s",
            len(results),
            getattr(zip_file, 'name', 'archive'),
        )
        return results
