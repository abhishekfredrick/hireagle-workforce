"""Bulk Jobs API endpoints."""
import json
import logging
import os
import traceback

from django.http import JsonResponse
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.utils.text import get_valid_filename

from bulk_ops.models import BulkJob, BulkJobItem
from candidates.models import Candidate
from jobs.models import Job
from services.file_service import FileService
from services.bulk_service import BulkProcessingService, BrokerUnavailableError, WorkerUnavailableError
from services.zip_service import ZipService
from services.utils import format_dt

logger = logging.getLogger(__name__)


@csrf_exempt
@login_required
@require_http_methods(["POST"])
def bulk_upload_candidates(request):
    """Upload multiple resume files (or a single ZIP) for background candidate creation."""
    if 'files' not in request.FILES:
        return JsonResponse({'error': 'No files provided'}, status=400)

    uploaded = request.FILES.getlist('files')
    if not uploaded:
        return JsonResponse({'error': 'No files selected'}, status=400)

    # ── Worker health check BEFORE touching the DB ───────────────────────
    try:
        BulkProcessingService.check_worker()
    except (BrokerUnavailableError, WorkerUnavailableError) as e:
        return JsonResponse({'error': str(e)}, status=503)

    max_bytes = int(settings.BULK_MAX_FILE_SIZE_MB * 1024 * 1024)

    # ── ZIP path: single .zip file uploaded ──────────────────────────────────
    if len(uploaded) == 1 and ZipService.is_zip(uploaded[0]):
        try:
            extracted = ZipService.extract(uploaded[0])
        except ValueError as e:
            return JsonResponse({'error': str(e)}, status=400)

        # extracted = [{'file_path', 'filename', 'ext'}, ...]
        validated_files = [(item['file_path'], item['filename'], item['ext']) for item in extracted]

    # ── Multi-file path: individual PDF/DOCX files ───────────────────────────
    else:
        if len(uploaded) > settings.BULK_MAX_FILES:
            return JsonResponse(
                {'error': f'Maximum {settings.BULK_MAX_FILES} files allowed per upload.'},
                status=400,
            )

        validated_files = []
        for f in uploaded:
            if not f.name:
                continue
            filename = get_valid_filename(f.name)
            ext = filename.rsplit('.', 1)[1].lower() if '.' in filename else ''

            if ext not in settings.ALLOWED_EXTENSIONS:
                return JsonResponse(
                    {'error': f"'{f.name}' has unsupported format. Only PDF, DOC, DOCX allowed."},
                    status=400,
                )
            if f.size > max_bytes:
                return JsonResponse(
                    {'error': f"'{f.name}' exceeds the {settings.BULK_MAX_FILE_SIZE_MB} MB limit "
                              f"({f.size / 1024 / 1024:.1f} MB)."},
                    status=400,
                )

            file_path, saved_name, saved_ext = FileService.save_file(f, subfolder='resumes')
            validated_files.append((file_path, saved_name, saved_ext))

    if not validated_files:
        return JsonResponse({'error': 'No valid files found'}, status=400)

    # ── Optional job_id → Upload & Analyze mode ───────────────────────────────
    job_id = request.POST.get('job_id', '')
    job = None
    is_upload_and_analyze = bool(job_id)

    if is_upload_and_analyze:
        try:
            job = Job.objects.get(pk=str(job_id))
        except Job.DoesNotExist:
            return JsonResponse({'error': 'Job not found'}, status=404)

    try:
        # Create BulkJob record
        bulk_job = BulkJob(
            job_code=BulkJob.generate_job_code(),
            type='upload_and_analyze' if is_upload_and_analyze else 'candidate_creation',
            context=(
                f'Upload & Analyze for "{job.title}" ({len(validated_files)} files)'
                if is_upload_and_analyze
                else f'Bulk Resume Upload ({len(validated_files)} files)'
            ),
            job=job,
            total_items=len(validated_files),
            created_by=request.user,
        )
        bulk_job.save()

        # Create BulkJobItems and collect dispatch data
        files_data = []
        for file_path, filename, ext in validated_files:
            item = BulkJobItem(
                bulk_job=bulk_job,
                file_name=filename,
                file_path=file_path,
                status='queued',
            )
            item.save()
            files_data.append({
                'item_id': item.id,
                'file_path': file_path,
                'filename': filename,
            })

        # Dispatch Celery chord
        if is_upload_and_analyze:
            BulkProcessingService.start_upload_and_analyze_bulk(
                bulk_job.id, files_data, str(job.id), str(request.user.id)
            )
            action_msg = f'{len(validated_files)} files queued for upload & analysis'
        else:
            BulkProcessingService.start_candidate_bulk(
                bulk_job.id, files_data, str(request.user.id)
            )
            action_msg = f'{len(validated_files)} files queued for processing'

        logger.info(
            "BulkJob %s created: %s — %d files",
            bulk_job.job_code, bulk_job.type, len(validated_files),
        )

        return JsonResponse({
            'status': 'success',
            'data': {
                'bulk_job_id': str(bulk_job.id),
                'job_code': bulk_job.job_code,
                'total_files': len(validated_files),
                'message': action_msg,
            }
        }, status=201)

    except (BrokerUnavailableError, WorkerUnavailableError) as e:
        logger.error("bulk_upload_candidates: broker unavailable — %s", e)
        return JsonResponse({'error': str(e)}, status=503)
    except Exception as e:
        logger.exception("bulk_upload_candidates failed: %s", e)
        return JsonResponse({'error': str(e)}, status=500)


@csrf_exempt
@login_required
@require_http_methods(["POST"])
def bulk_analyze(request):
    """Start bulk analysis of multiple candidates against a job."""
    try:
        data = json.loads(request.body)
        job_id_str = data.get('job_id')
        candidate_ids = data.get('candidate_ids', [])

        if not job_id_str:
            return JsonResponse({'error': 'Missing job_id'}, status=400)
        if not candidate_ids:
            return JsonResponse({'error': 'No candidates selected'}, status=400)
        if len(candidate_ids) > settings.BULK_MAX_FILES:
            return JsonResponse({'error': f'Maximum {settings.BULK_MAX_FILES} candidates at a time'}, status=400)

        # ── Worker health check BEFORE touching the DB ───────────────
        try:
            BulkProcessingService.check_worker()
        except (BrokerUnavailableError, WorkerUnavailableError) as e:
            return JsonResponse({'error': str(e)}, status=503)

        try:
            job = Job.objects.get(pk=str(job_id_str))
        except Job.DoesNotExist:
            return JsonResponse({'error': 'Job not found'}, status=404)

        # Create BulkJob
        bulk_job = BulkJob(
            job_code=BulkJob.generate_job_code(),
            type='jd_analysis',
            context=f'Bulk Analysis for "{job.title}" ({len(candidate_ids)} resumes)',
            job=job,
            total_items=len(candidate_ids),
            created_by=request.user,
        )
        bulk_job.save()

        # Create BulkJobItems
        items_data = []
        for cid_str in candidate_ids:
            try:
                candidate = Candidate.objects.get(pk=str(cid_str))
            except Candidate.DoesNotExist:
                continue

            item = BulkJobItem(
                bulk_job=bulk_job,
                file_name=f"{candidate.first_name} {candidate.last_name}",
                status='queued',
                candidate=candidate,
            )
            item.save()

            items_data.append({'item_id': item.id, 'candidate_id': candidate.id})

        bulk_job.total_items = len(items_data)
        bulk_job.save(update_fields=['total_items'])

        if not items_data:
            return JsonResponse({'error': 'No valid candidates found'}, status=400)

        # Start background processing
        BulkProcessingService.start_analysis_bulk(
            bulk_job.id, items_data, job.id, str(request.user.id)
        )

        return JsonResponse({
            'status': 'success',
            'data': {
                'bulk_job_id': str(bulk_job.id),
                'job_code': bulk_job.job_code,
                'total_candidates': len(items_data),
                'message': f'{len(items_data)} analyses queued for processing',
            }
        }, status=201)

    except Exception as e:
        traceback.print_exc()
        return JsonResponse({'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET"])
def bulk_jobs_list_api(request):
    """List all bulk jobs for the current user."""
    try:
        jobs = BulkJob.objects.filter(
            created_by=request.user
        ).order_by('-created_at')

        data = []
        for bj in jobs:
            progress = 0
            if bj.total_items > 0:
                progress = round((bj.processed_items / bj.total_items) * 100)

            data.append({
                'id': str(bj.id),
                'job_code': bj.job_code,
                'type': bj.type,
                'context': bj.context,
                'status': bj.status,
                'total_items': bj.total_items,
                'processed_items': bj.processed_items,
                'failed_items': bj.failed_items,
                'progress': progress,
                'job_id': str(bj.job_id) if bj.job_id else None,
                'started_at': bj.started_at.strftime('%Y-%m-%dT%H:%M:%SZ') if bj.started_at else None,
                'completed_at': bj.completed_at.strftime('%Y-%m-%dT%H:%M:%SZ') if bj.completed_at else None,
                'created_at': bj.created_at.strftime('%Y-%m-%dT%H:%M:%SZ') if bj.created_at else None,
            })

        return JsonResponse({'status': 'success', 'data': data})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=500)


@login_required
@require_http_methods(["GET"])
def bulk_job_detail_api(request, bulk_job_id):
    """Get bulk job details with all items."""
    try:
        bj = BulkJob.objects.get(pk=bulk_job_id)
    except BulkJob.DoesNotExist:
        return JsonResponse({'error': 'Not found'}, status=404)

    progress = 0
    if bj.total_items > 0:
        progress = round((bj.processed_items / bj.total_items) * 100)

    items = []
    for item in bj.items.all():
        items.append({
            'id': str(item.id),
            'file_name': item.file_name,
            'status': item.status,
            'message': item.message,
            'candidate_id': str(item.candidate_id) if item.candidate_id else None,
            'analysis_id': str(item.analysis_id) if item.analysis_id else None,
            'processed_at': item.processed_at.strftime('%Y-%m-%dT%H:%M:%SZ') if item.processed_at else None,
        })

    return JsonResponse({
        'status': 'success',
        'data': {
            'id': str(bj.id),
            'job_code': bj.job_code,
            'type': bj.type,
            'context': bj.context,
            'status': bj.status,
            'total_items': bj.total_items,
            'processed_items': bj.processed_items,
            'failed_items': bj.failed_items,
            'progress': progress,
            'job_id': str(bj.job_id) if bj.job_id else None,
            'started_at': bj.started_at.strftime('%Y-%m-%dT%H:%M:%SZ') if bj.started_at else None,
            'completed_at': bj.completed_at.strftime('%Y-%m-%dT%H:%M:%SZ') if bj.completed_at else None,
            'created_at': bj.created_at.strftime('%Y-%m-%dT%H:%M:%SZ') if bj.created_at else None,
            'items': items,
        }
    })


@csrf_exempt
@login_required
@require_http_methods(["POST"])
def retry_failed_items(request, bulk_job_id):
    """Re-queue and retry failed items in a bulk job."""
    try:
        bj = BulkJob.objects.get(pk=bulk_job_id)
    except BulkJob.DoesNotExist:
        return JsonResponse({'error': 'Not found'}, status=404)

    if str(bj.created_by_id) != str(request.user.id):
        return JsonResponse({'error': 'Unauthorized'}, status=403)

    failed_items = BulkJobItem.objects.filter(bulk_job=bj, status='failed')

    if not failed_items.exists():
        return JsonResponse({'error': 'No failed items to retry'}, status=400)

    failed_list = list(failed_items)

    # Reset failed items
    for item in failed_list:
        item.status = 'queued'
        item.message = None
        item.processed_at = None
        item.save()

    bj.status = 'in_progress'
    bj.failed_items = 0
    bj.completed_at = None
    bj.save()

    # Restart processing based on type
    if bj.type == 'candidate_creation':
        files_data = [{
            'item_id': item.id,
            'file_path': item.file_path,
            'filename': item.file_name,
        } for item in failed_list]

        BulkProcessingService.start_candidate_bulk(
            bj.id, files_data, str(request.user.id)
        )
    elif bj.type in ('jd_analysis', 'single_analysis'):
        items_data = [{
            'item_id': item.id,
            'candidate_id': item.candidate_id,
        } for item in failed_list if item.candidate_id]

        BulkProcessingService.start_analysis_bulk(
            bj.id, items_data, bj.job_id, str(request.user.id)
        )

    return JsonResponse({
        'status': 'success',
        'message': f'{len(failed_list)} items re-queued for processing',
    })
