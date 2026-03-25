"""
Bulk Processing Service — dispatches background Celery tasks for bulk uploads and analyses.

This module is the public interface for kicking off bulk jobs.
The actual per-item processing logic now lives in bulk_ops/tasks.py as Celery tasks.
"""

import logging
import re

from celery import group, chord
from django.conf import settings

logger = logging.getLogger(__name__)


class WorkerUnavailableError(RuntimeError):
    """Raised when no Celery worker is active and ready to process tasks."""
    pass

# Keep old name as alias so existing imports don't break
BrokerUnavailableError = WorkerUnavailableError


class BulkProcessingService:
    """Dispatches Celery task groups for bulk candidate uploads and analyses."""

    # ── Broker connectivity check ─────────────────────────────────────────────

    @staticmethod
    def check_worker():
        """
        Verify the Redis broker is reachable before dispatching tasks.

        Uses a daemon thread so the timeout is truly enforced — the thread is
        abandoned after 2 seconds and never blocks the request, even if Redis
        is a zombie process that accepts TCP but never responds.

        Raises WorkerUnavailableError only if Redis is completely unreachable.
        If Redis is up (even without a Celery worker running), tasks are queued
        and will be processed whenever a worker next connects.

        Call this BEFORE creating any DB records to fail fast.
        """
        import socket
        import urllib.parse
        import concurrent.futures

        broker_url = settings.CELERY_BROKER_URL
        try:
            parsed = urllib.parse.urlparse(broker_url)
            host = parsed.hostname or 'localhost'
            port = parsed.port or 6379
        except Exception:
            host, port = 'localhost', 6379

        def _ping():
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            sock.connect((host, port))
            # Send a raw Redis PING and wait for "+PONG\r\n"
            sock.sendall(b"*1\r\n$4\r\nPING\r\n")
            resp = sock.recv(64)
            sock.close()
            if b'PONG' not in resp and b'+' not in resp:
                raise ConnectionError(f"Unexpected Redis response: {resp!r}")

        executor = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        future = executor.submit(_ping)
        executor.shutdown(wait=False)   # don't block on thread cleanup

        try:
            future.result(timeout=2)
            logger.debug("✅ Broker check passed — Redis at %s:%s is reachable", host, port)
        except concurrent.futures.TimeoutError:
            logger.error(
                "❌ Broker check TIMED OUT — Redis at %s:%s is not responding (zombie process?).",
                host, port,
            )
            raise WorkerUnavailableError(
                "Background processing service is currently unavailable. "
                "Please try again in a moment or contact support."
            )
        except Exception as e:
            logger.error(
                "❌ Broker check FAILED — Redis at %s:%s is unreachable (%s: %s). "
                "Start Redis, then start the Celery worker.",
                host, port, type(e).__name__, e,
            )
            raise WorkerUnavailableError(
                "Background processing service is currently unavailable. "
                "Please try again in a moment or contact support."
            ) from e


    # ── Public dispatch methods ───────────────────────────────────────────────

    @staticmethod
    def start_candidate_bulk(bulk_job_id: str, files_data: list[dict], user_id: str):
        """
        Dispatch a Celery group to create candidates from uploaded files.
        files_data: list of {'item_id', 'file_path', 'filename'}
        """
        from bulk_ops.tasks import process_single_candidate, finalize_bulk_job
        from bulk_ops.models import BulkJob, BulkJobItem
        from datetime import datetime

        BulkJob.objects.filter(pk=bulk_job_id).update(
            status='in_progress',
            started_at=datetime.utcnow(),
        )

        task_group = group(
            process_single_candidate.s(
                str(item['item_id']),
                item['file_path'],
                item['filename'],
                str(user_id),
            )
            for item in files_data
        )

        try:
            chord(task_group)(finalize_bulk_job.s(str(bulk_job_id)))
            logger.info(
                "Dispatched candidate_bulk chord: %d tasks for BulkJob %s",
                len(files_data), bulk_job_id,
            )
        except Exception as e:
            logger.error(
                "❌ chord dispatch failed for BulkJob %s: %s",
                bulk_job_id, e, exc_info=True,
            )
            BulkJob.objects.filter(pk=bulk_job_id).update(status='failed', completed_at=datetime.utcnow())
            BulkJobItem.objects.filter(bulk_job_id=bulk_job_id, status='queued').update(
                status='failed',
                message='Task dispatch failed — background service was unavailable at submission time.',
            )
            raise BrokerUnavailableError(
                "Background processing service is currently unavailable. "
                "Please try again in a moment or contact support."
            ) from e

    @staticmethod
    def start_analysis_bulk(bulk_job_id: str, items_data: list[dict], job_id, user_id: str):
        """
        Dispatch a Celery group to analyse candidates against a job.
        items_data: list of {'item_id', 'candidate_id'}
        """
        from bulk_ops.tasks import process_single_analysis, finalize_bulk_job
        from bulk_ops.models import BulkJob, BulkJobItem
        from datetime import datetime

        BulkJob.objects.filter(pk=bulk_job_id).update(
            status='in_progress',
            started_at=datetime.utcnow(),
        )

        task_group = group(
            process_single_analysis.s(
                str(item['item_id']),
                str(item['candidate_id']),
                str(job_id),
                str(user_id),
            )
            for item in items_data
        )

        try:
            chord(task_group)(finalize_bulk_job.s(str(bulk_job_id)))
            logger.info(
                "Dispatched analysis_bulk chord: %d tasks for BulkJob %s",
                len(items_data), bulk_job_id,
            )
        except Exception as e:
            logger.error(
                "❌ chord dispatch failed for BulkJob %s: %s",
                bulk_job_id, e, exc_info=True,
            )
            BulkJob.objects.filter(pk=bulk_job_id).update(status='failed', completed_at=datetime.utcnow())
            BulkJobItem.objects.filter(bulk_job_id=bulk_job_id, status='queued').update(
                status='failed',
                message='Task dispatch failed — background service was unavailable at submission time.',
            )
            raise BrokerUnavailableError(
                "Background processing service is currently unavailable. "
                "Please try again in a moment or contact support."
            ) from e

    @staticmethod
    def start_upload_and_analyze_bulk(bulk_job_id: str, files_data: list[dict], job_id: str, user_id: str):
        """
        Dispatch a Celery group for the combined upload + analyze pipeline.
        files_data: list of {'item_id', 'file_path', 'filename'}
        """
        from bulk_ops.tasks import process_upload_and_analyze, finalize_bulk_job
        from bulk_ops.models import BulkJob, BulkJobItem
        from datetime import datetime

        BulkJob.objects.filter(pk=bulk_job_id).update(
            status='in_progress',
            started_at=datetime.utcnow(),
        )

        task_group = group(
            process_upload_and_analyze.s(
                str(item['item_id']),
                item['file_path'],
                item['filename'],
                str(job_id),
                str(user_id),
            )
            for item in files_data
        )

        try:
            chord(task_group)(finalize_bulk_job.s(str(bulk_job_id)))
            logger.info(
                "Dispatched upload_and_analyze chord: %d tasks for BulkJob %s",
                len(files_data), bulk_job_id,
            )
        except Exception as e:
            logger.error(
                "❌ chord dispatch failed for BulkJob %s: %s",
                bulk_job_id, e, exc_info=True,
            )
            BulkJob.objects.filter(pk=bulk_job_id).update(status='failed', completed_at=datetime.utcnow())
            BulkJobItem.objects.filter(bulk_job_id=bulk_job_id, status='queued').update(
                status='failed',
                message='Task dispatch failed — background service was unavailable at submission time.',
            )
            raise BrokerUnavailableError(
                "Background processing service is currently unavailable. "
                "Please try again in a moment or contact support."
            ) from e

    # ── Shared utility (still used by tasks.py) ───────────────────────────────

    @staticmethod
    def _check_raw_duplicate(extracted_text: str, user_id: str):
        """
        Scan raw resume text for email/phone via regex and check if a matching
        candidate already exists for this user's organisation.

        Returns an existing Candidate if a definitive duplicate is found, else None.
        """
        from accounts.models import User
        from candidates.models import Candidate

        text = extracted_text or ''

        emails = re.findall(
            r'[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}',
            text,
        )

        raw_phones = re.findall(r'(?:\+?\d[\s\-\(\)]{0,2}){9,14}', text)
        phones = list(set(
            re.sub(r'\D', '', p)[-10:]
            for p in raw_phones
            if len(re.sub(r'\D', '', p)) >= 10
        ))

        if not emails and not phones:
            return None

        try:
            user = User.objects.get(pk=user_id)
            org = user.organization
        except User.DoesNotExist:
            return None

        qs = Candidate.objects.filter(organization=org)

        for email in emails:
            candidate = qs.filter(email__iexact=email.strip()).first()
            if candidate:
                return candidate

        for phone in phones:
            if not phone:
                continue
            for c in qs.exclude(phone=''):
                existing_digits = re.sub(r'\D', '', c.phone or '')[-10:]
                if existing_digits and existing_digits == phone:
                    return c

        return None
