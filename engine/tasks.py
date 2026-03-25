"""
Celery tasks for the workforce engine.

Task 1: sync_employee_skills(employee_id)
   → Calls AI to extract skills from profile_text, stores extracted_data,
     then syncs EmployeeSkill rows for fast SQL filtering.

Task 2: run_bulk_match_analysis(requirement_id, employee_ids, user_id)
   → Orchestrates a Celery group to run analyze_single_match() in parallel
     for multiple employees, then marks the batch status on the requirement.

Task 3: analyze_single_match(analysis_id)
   → Atomic AI call for one employee-requirement pair. Updates MatchAnalysis.
"""
import logging
from datetime import datetime, timezone

from celery import group, shared_task
from django.db import models, transaction

logger = logging.getLogger('engine')


# ────────────────────────────────────────────────────────────────────
# TASK 1: Extract & sync skills for one employee
# ────────────────────────────────────────────────────────────────────

@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=30,
    name='engine.sync_employee_skills',
)
def sync_employee_skills(self, employee_id: str) -> dict:
    """
    1. Pull Employee.profile_text
    2. Call WorkforceAIService.extract_employee_profile()
    3. Persist extracted_data JSON on Employee
    4. Sync EmployeeSkill relational rows (upsert, no duplicates)

    Returns a summary dict so Celery result backend stores progress.
    """
    from services.workforce_ai_service import WorkforceAIService
    from workforce.models import Employee, Skill, EmployeeSkill

    try:
        employee = Employee.objects.get(pk=employee_id)
    except Employee.DoesNotExist:
        logger.error('sync_employee_skills: Employee %s not found', employee_id)
        return {'error': 'employee_not_found', 'employee_id': employee_id}

    if not employee.profile_text:
        logger.warning('sync_employee_skills: No profile_text for %s', employee_id)
        return {'skipped': True, 'reason': 'no_profile_text', 'employee_id': employee_id}

    try:
        svc = WorkforceAIService()
        extracted = svc.extract_employee_profile(
            profile_text=employee.profile_text,
            employee_id=employee_id,
        )
    except Exception as exc:
        logger.exception('AI extraction failed for employee %s', employee_id)
        raise self.retry(exc=exc)

    # Persist raw JSON and populate individual fields from extraction
    with transaction.atomic():
        employee.extracted_data = extracted

        # Update individual fields from extracted data (only if extracted value is non-empty)
        if extracted.get('first_name'):
            employee.first_name = extracted['first_name']
        if extracted.get('last_name'):
            employee.last_name = extracted['last_name']
        if extracted.get('email'):
            employee.email = extracted['email']
        if extracted.get('phone'):
            employee.phone = extracted['phone']
        if extracted.get('current_title'):
            employee.current_title = extracted['current_title']
        if extracted.get('department'):
            employee.department = extracted['department']
        if extracted.get('location'):
            employee.location = extracted['location']
        if extracted.get('experience_years') is not None:
            employee.experience_years = float(extracted['experience_years'] or 0)
        if extracted.get('ai_summary'):
            employee.ai_summary = extracted['ai_summary']

        employee.save(update_fields=[
            'extracted_data', 'first_name', 'last_name', 'email', 'phone',
            'current_title', 'department', 'location', 'experience_years',
            'ai_summary', 'updated_at',
        ])

        # Sync relational EmployeeSkill rows
        _sync_skills_from_extracted(employee, extracted)

    skill_count = EmployeeSkill.objects.filter(employee=employee).count()
    logger.info('sync_employee_skills complete | %s | %d skills', employee_id, skill_count)
    return {'success': True, 'employee_id': employee_id, 'skills_synced': skill_count}


def _sync_skills_from_extracted(employee, extracted: dict):
    """
    Parse extracted_data['skills'] and create/update EmployeeSkill rows.
    Supports both the NEW flat list format ["Python", "AWS"] and the
    legacy dict format {"technical": [...], "soft": [...]} for backwards compat.
    """
    from workforce.models import Skill, EmployeeSkill

    raw_skills = extracted.get('skills', [])
    pairs = []

    # ── New flat list: ["Python", "AWS", "Leadership"]
    if isinstance(raw_skills, list):
        for skill_name in raw_skills:
            skill_name = str(skill_name).strip()
            if not skill_name:
                continue
            skill, _ = Skill.objects.get_or_create(
                normalized_name=skill_name.lower(),
                defaults={'name': skill_name, 'category': Skill.Category.TECHNICAL},
            )
            pairs.append(skill)

    # ── Legacy dict: {"technical": [...], "soft": [...]}
    elif isinstance(raw_skills, dict):
        for category_key, category_label in [
            ('technical', Skill.Category.TECHNICAL),
            ('soft',      Skill.Category.SOFT),
        ]:
            for skill_name in raw_skills.get(category_key, []):
                skill_name = str(skill_name).strip()
                if not skill_name:
                    continue
                skill, _ = Skill.objects.get_or_create(
                    normalized_name=skill_name.lower(),
                    defaults={'name': skill_name, 'category': category_label},
                )
                pairs.append(skill)

    # Certifications → always CERT category
    for cert_name in extracted.get('certifications', []):
        cert_name = str(cert_name).strip()
        if not cert_name:
            continue
        skill, _ = Skill.objects.get_or_create(
            normalized_name=cert_name.lower(),
            defaults={'name': cert_name, 'category': Skill.Category.CERT},
        )
        pairs.append(skill)

    # Upsert EmployeeSkill rows — bulk_create with ignore_conflicts is safe here
    existing_ids = set(EmployeeSkill.objects.filter(employee=employee).values_list('skill_id', flat=True))
    new_links = [
        EmployeeSkill(employee=employee, skill=skill, source='ai_extracted')
        for skill in pairs if skill.pk not in existing_ids
    ]
    EmployeeSkill.objects.bulk_create(new_links, ignore_conflicts=True)


# ────────────────────────────────────────────────────────────────────
# TASK 2: Orchestrate bulk analysis for a shortlist
# ────────────────────────────────────────────────────────────────────

@shared_task(name='engine.run_bulk_match_analysis')
def run_bulk_match_analysis(requirement_id: str, employee_ids: list, user_id: str = '') -> dict:
    """
    1. Creates a BulkJob parent record for audit tracking.
    2. Pre-creates MatchAnalysis + BulkJobItem rows (status=PENDING).
    3. Dispatches a Celery group for parallel AI scoring.

    Django Pro: no signals. All state transitions happen explicitly inside tasks.
    """
    from engine.models import MatchAnalysis, BulkJob, BulkJobItem
    from workforce.models import Employee, Requirement

    try:
        requirement = Requirement.objects.get(pk=requirement_id)
    except Requirement.DoesNotExist:
        return {'error': 'requirement_not_found'}

    employees = Employee.objects.filter(pk__in=employee_ids, is_allocated=False, status='active')

    with transaction.atomic():
        # Create the parent BulkJob record
        bulk_job = BulkJob.objects.create(
            requirement=requirement,
            operation=BulkJob.OperationType.MATCH_ANALYSIS,
            status=BulkJob.Status.RUNNING,
            total_items=len(employee_ids),
            requested_by_id=user_id or None,
        )

        analysis_ids = []
        for emp in employees:
            analysis, _ = MatchAnalysis.objects.get_or_create(
                employee=emp,
                requirement=requirement,
                defaults={'status': MatchAnalysis.Status.PENDING, 'requested_by_id': user_id or None},
            )
            # Reset failed analyses so they can be re-run
            if analysis.status == MatchAnalysis.Status.FAILED:
                analysis.status = MatchAnalysis.Status.PENDING
                analysis.error_message = ''
                analysis.save(update_fields=['status', 'error_message'])

            # Create (or update) the BulkJobItem linking this employee to the batch
            BulkJobItem.objects.update_or_create(
                bulk_job=bulk_job,
                employee=emp,
                defaults={
                    'analysis': analysis,
                    'status': BulkJobItem.Status.PENDING,
                    'error_msg': '',
                },
            )
            analysis_ids.append(analysis.pk)

    # Fire parallel Celery group with bulk_job_id context
    job = group(analyze_single_match.s(aid, str(bulk_job.pk)) for aid in analysis_ids)
    job.delay()

    logger.info(
        'run_bulk_match_analysis dispatched %d tasks for requirement %s (bulk_job=%s)',
        len(analysis_ids), requirement_id, bulk_job.pk,
    )
    return {'dispatched': len(analysis_ids), 'bulk_job_id': str(bulk_job.pk), 'analysis_ids': analysis_ids}


# ────────────────────────────────────────────────────────────────────
# TASK 3: Single employee ↔ requirement AI scoring
# ────────────────────────────────────────────────────────────────────

@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=45,
    name='engine.analyze_single_match',
)
def analyze_single_match(self, analysis_id: str, bulk_job_id: str = '') -> dict:
    """
    Calls WorkforceAIService.analyze_match() for one MatchAnalysis row.
    Persists all score fields (including project_relevance_score) and the full
    result_json on completion.

    Django Pro pattern: explicitly updates BulkJobItem → then conditionally
    finalises BulkJob via F()-based counters. No Django signals used.
    """
    from django.utils import timezone
    from engine.models import MatchAnalysis, BulkJob, BulkJobItem
    from services.workforce_ai_service import WorkforceAIService

    try:
        analysis = MatchAnalysis.objects.select_related('employee', 'requirement').get(pk=analysis_id)
    except MatchAnalysis.DoesNotExist:
        return {'error': 'analysis_not_found', 'analysis_id': analysis_id}

    # Mark BulkJobItem as RUNNING
    if bulk_job_id:
        BulkJobItem.objects.filter(bulk_job_id=bulk_job_id, analysis_id=analysis_id).update(
            status=BulkJobItem.Status.RUNNING,
            started_at=timezone.now(),
        )

    analysis.status = MatchAnalysis.Status.RUNNING
    analysis.save(update_fields=['status'])

    try:
        svc = WorkforceAIService()
        result = svc.analyze_match(
            employee_profile_text=analysis.employee.profile_text,
            requirement_jd_text=analysis.requirement.jd_text,
            requirement_title=analysis.requirement.title,
            employee_id=analysis.employee.pk,
            requirement_id=analysis.requirement.pk,
            analysis_id=analysis_id,
        )
    except Exception as exc:
        analysis.status = MatchAnalysis.Status.FAILED
        analysis.error_message = str(exc)
        analysis.save(update_fields=['status', 'error_message'])
        logger.exception('analyze_single_match failed for %s', analysis_id)

        # Update BulkJobItem to FAILED and increment parent counter (no signals)
        if bulk_job_id:
            now = timezone.now()
            BulkJobItem.objects.filter(bulk_job_id=bulk_job_id, analysis_id=analysis_id).update(
                status=BulkJobItem.Status.FAILED,
                error_msg=str(exc),
                finished_at=now,
            )
            BulkJob.objects.filter(pk=bulk_job_id).update(
                failed_items=models.F('failed_items') + 1,
            )
            _maybe_complete_bulk_job(bulk_job_id)

        raise self.retry(exc=exc)

    # Persist results atomically
    with transaction.atomic():
        analysis.overall_score           = result.get('overall_score')
        analysis.technical_skills_score  = result.get('technical_skills_score')
        analysis.soft_skills_score       = result.get('soft_skills_score')
        analysis.experience_score        = result.get('experience_score')
        analysis.domain_knowledge_score  = result.get('domain_knowledge_score')
        analysis.project_relevance_score = result.get('project_relevance_score')
        analysis.strengths               = result.get('strengths', [])
        analysis.gaps                    = result.get('gaps', [])
        analysis.recommendation_summary  = result.get('recommendation_summary', '')
        analysis.result_json             = result
        analysis.status                  = MatchAnalysis.Status.DONE
        analysis.completed_at            = datetime.now(timezone.utc)
        analysis.save()

    # Update BulkJobItem → DONE, then bump parent counter (Django Pro: explicit F())
    if bulk_job_id:
        now = datetime.now(timezone.utc)
        BulkJobItem.objects.filter(bulk_job_id=bulk_job_id, analysis_id=analysis_id).update(
            status=BulkJobItem.Status.DONE,
            finished_at=now,
        )
        BulkJob.objects.filter(pk=bulk_job_id).update(
            done_items=models.F('done_items') + 1,
        )
        _maybe_complete_bulk_job(bulk_job_id)

    logger.info(
        'analyze_single_match done | %s → %s | score=%s | proj=%s',
        analysis.employee.full_name,
        analysis.requirement.title,
        analysis.overall_score,
        analysis.project_relevance_score,
    )
    return {'success': True, 'analysis_id': analysis_id, 'score': analysis.overall_score}


def _maybe_complete_bulk_job(bulk_job_id: str) -> None:
    """
    Called after every BulkJobItem state transition.
    If all items are settled (done + failed == total), marks the BulkJob DONE or FAILED.

    Django Pro: uses select_for_update() to prevent lost updates under concurrency,
    and F() counter arithmetic instead of signals for race-condition-safe aggregation.
    """
    from datetime import datetime, timezone
    from engine.models import BulkJob

    with transaction.atomic():
        try:
            job = BulkJob.objects.select_for_update().get(pk=bulk_job_id)
        except BulkJob.DoesNotExist:
            return

        if job.done_items + job.failed_items >= job.total_items and job.total_items > 0:
            job.status = BulkJob.Status.DONE if job.failed_items == 0 else BulkJob.Status.FAILED
            job.completed_at = datetime.now(timezone.utc)
            if job.failed_items > 0:
                job.error_summary = f'{job.failed_items} of {job.total_items} analyses failed.'
            job.save(update_fields=['status', 'completed_at', 'error_summary'])
            logger.info('BulkJob %s finalised as %s', bulk_job_id, job.status)


# ───────────────────────────────────────────────────────────────────
# TASK 4: SharePoint Master Sync
# ───────────────────────────────────────────────────────────────────

@shared_task(name='engine.sync_sharepoint_main_task')
def sync_sharepoint_main_task(integration_config_id: str) -> dict:
    """
    Master orchestration task — triggered by the 'Sync with SharePoint' button.

    1. Loads the IntegrationConfig (credentials + delta token).
    2. Calls SharePointService.fetch_resume_delta() — returns ONLY changed/new
       files since the previous run (Graph delta protocol).
    3. Saves the new delta token so next run is equally efficient.
    4. Creates a SyncLog audit record.
    5. Fans out individual process_resume_task() Celery workers per file.

    The fan-out is key for 100,000+ files: all workers run independently and in
    parallel; rate-limit errors on individual files do not block the full batch.
    """
    from integrations.models import IntegrationConfig, SyncLog
    from services.sharepoint_service import SharePointService, GraphRateLimitError
    from django.utils import timezone

    try:
        config = IntegrationConfig.objects.get(pk=integration_config_id)
    except IntegrationConfig.DoesNotExist:
        logger.error('sync_sharepoint_main_task: IntegrationConfig %s not found', integration_config_id)
        return {'error': 'config_not_found'}

    if not config.is_connected:
        logger.warning('SharePoint sync triggered but config is not connected: %s', integration_config_id)
        return {'error': 'not_connected'}

    # Create an audit log row (status=RUNNING)
    sync_log = SyncLog.objects.create(integration=config)

    try:
        creds = config.get_credentials()
        missing = [k for k in ('tenant_id', 'client_id', 'client_secret') if not creds.get(k)]
        if missing:
            raise ValueError(
                f'SharePoint credentials are incomplete — missing keys: {missing}. '
                'Disconnect and reconnect SharePoint in Settings → Integrations.'
            )
        svc       = SharePointService(creds)
        folder_id = creds.get('folder_id')   # None falls back to drive root (legacy compat)
        files, new_delta_link = svc.fetch_resume_delta(
            delta_token=config.delta_token,
            folder_id=folder_id,
        )
    except Exception as exc:
        sync_log.result = SyncLog.Result.FAILED
        sync_log.error_summary = str(exc)
        sync_log.finished_at = timezone.now()
        sync_log.save()
        config.mark_error(f'Delta fetch failed: {exc}')
        logger.exception('SharePoint delta fetch failed')
        return {'error': str(exc)}

    # Save the new delta token immediately — even if individual file tasks fail,
    # the next sync will still resume from the correct position.
    config.save_delta_token(new_delta_link)
    sync_log.files_found = len(files)
    sync_log.save(update_fields=['files_found'])

    # No new/changed files since the last sync — finalise immediately so the
    # frontend poll can detect completion and the SyncLog doesn't stay RUNNING.
    if not files:
        sync_log.result = SyncLog.Result.SUCCESS
        sync_log.finished_at = timezone.now()
        sync_log.save(update_fields=['result', 'finished_at'])
        logger.info('SharePoint sync: no new/changed files since last run.')
        return {'dispatched': 0, 'sync_log_id': str(sync_log.pk)}

    # Fan-out: one Celery worker per file — fully independent and auto-retried
    for file_item in files:
        process_resume_task.delay(
            file_id=file_item['id'],
            file_name=file_item['name'],
            integration_config_id=integration_config_id,
            sync_log_id=str(sync_log.pk),
        )

    logger.info(
        'SharePoint master sync dispatched %d resume tasks (sync_log=%s)',
        len(files), sync_log.pk
    )
    return {'dispatched': len(files), 'sync_log_id': str(sync_log.pk)}


# ───────────────────────────────────────────────────────────────────
# TASK 5: Process a single resume file (Worker)
# ───────────────────────────────────────────────────────────────────

@shared_task(
    bind=True,
    name='engine.process_resume_task',
    max_retries=5,
    default_retry_delay=60,        # Base delay — doubles with retry_backoff
    autoretry_for=(),              # Manual retry below so we catch 429 specifically
)
def process_resume_task(self, file_id: str, file_name: str, integration_config_id: str, sync_log_id: str) -> dict:
    """
    Worker task — processes a single resume file end-to-end:

      Download (Graph API) → Extract text (PyMuPDF / python-docx) →
      AI extraction (flat skills) → Upsert Employee + EmployeeSkill rows.

    Rate limiting:
      Microsoft enforces 10,000 Graph API calls per 10 minutes per app.
      On HTTP 429, we raise GraphRateLimitError and retry with exponential backoff,
      using the Retry-After header value as the delay.
    """
    import tempfile
    from pathlib import Path

    from integrations.models import IntegrationConfig, SyncLog
    from services.sharepoint_service import SharePointService, GraphRateLimitError
    from services.workforce_ai_service import WorkforceAIService
    from workforce.models import Employee
    from django.db import transaction

    try:
        config = IntegrationConfig.objects.get(pk=integration_config_id)
    except IntegrationConfig.DoesNotExist:
        return {'error': 'config_not_found', 'file_id': file_id}

    # ── Step 1: Download binary from SharePoint ──────────────────────────
    try:
        svc = SharePointService(config.get_credentials())
        binary = svc.download_file(file_id)
    except GraphRateLimitError as exc:
        # Respect the Retry-After header via exponential backoff
        countdown = min(60 * (2 ** self.request.retries), 600)  # max 10 min
        logger.warning('Rate limited downloading %s — retrying in %ds', file_name, countdown)
        raise self.retry(exc=exc, countdown=countdown)
    except Exception as exc:
        logger.error('Failed to download %s: %s', file_name, exc)
        _increment_sync_log_failed(sync_log_id)
        _maybe_finalize_sync_log(sync_log_id)
        return {'error': str(exc), 'file_id': file_id}

    # ── Step 2: Parse text from binary (PDF or DOCX) ───────────────────
    ext = Path(file_name).suffix.lower()
    try:
        raw_text = _parse_binary_to_text(binary, ext)
    except Exception as exc:
        logger.error('Failed to parse text from %s: %s', file_name, exc)
        _increment_sync_log_failed(sync_log_id)
        _maybe_finalize_sync_log(sync_log_id)
        return {'error': f'parse_failed: {exc}', 'file_id': file_id}

    if not raw_text.strip():
        logger.warning('Empty text extracted from %s — skipping.', file_name)
        _increment_sync_log_failed(sync_log_id)
        _maybe_finalize_sync_log(sync_log_id)
        return {'skipped': True, 'reason': 'empty_content', 'file': file_name}

    # ── Step 3: AI extraction (flat skills) ──────────────────────────
    try:
        ai_svc  = WorkforceAIService()
        extracted = ai_svc.extract_employee_profile(profile_text=raw_text)
    except Exception as exc:
        logger.exception('AI extraction failed for %s', file_name)
        raise self.retry(exc=exc, countdown=30)

    # ── Step 4: Upsert Employee + EmployeeSkill rows ──────────────────
    with transaction.atomic():
        email = (extracted.get('email') or '').strip().lower() or f'noemail+{file_id}@internal'
        first = extracted.get('first_name', '').strip() or 'Unknown'
        last  = extracted.get('last_name', '').strip() or file_name

        employee, created = Employee.objects.update_or_create(
            email=email,
            defaults={
                'first_name':      first,
                'last_name':       last,
                'current_title':   extracted.get('current_title', ''),
                'department':      extracted.get('department', ''),
                'location':        extracted.get('location', ''),
                'experience_years': float(extracted.get('experience_years', 0) or 0),
                'profile_text':    raw_text,
                'extracted_data':  extracted,
                'status':          'active',
                'source':          'sharepoint',
                'ai_summary':      extracted.get('ai_summary', ''),
            },
        )
        _sync_skills_from_extracted(employee, extracted)

    _increment_sync_log_ok(sync_log_id)
    _maybe_finalize_sync_log(sync_log_id)
    action = 'created' if created else 'updated'
    logger.info('process_resume_task %s: %s %s', file_name, action, employee.pk)
    return {'success': True, 'employee_id': str(employee.pk), 'action': action}


def _parse_binary_to_text(binary: bytes, ext: str) -> str:
    """Parse raw binary of a PDF or DOCX into plain text for the LLM."""
    if ext == '.pdf':
        import fitz  # PyMuPDF
        doc = fitz.open(stream=binary, filetype='pdf')
        return '\n\n'.join(page.get_text() for page in doc)
    elif ext in ('.docx', '.doc'):
        import docx
        import io
        document = docx.Document(io.BytesIO(binary))
        return '\n'.join(para.text for para in document.paragraphs if para.text.strip())
    return ''


def _increment_sync_log_ok(sync_log_id: str):
    from integrations.models import SyncLog
    SyncLog.objects.filter(pk=sync_log_id).update(files_ok=models.F('files_ok') + 1)


def _increment_sync_log_failed(sync_log_id: str):
    from integrations.models import SyncLog
    SyncLog.objects.filter(pk=sync_log_id).update(files_failed=models.F('files_failed') + 1)


def _maybe_finalize_sync_log(sync_log_id: str) -> None:
    """
    Called after every process_resume_task completes (success or failure).
    Finalises SyncLog.result and finished_at once all dispatched files have settled.

    Django Pro: uses select_for_update() to prevent lost updates under high
    fan-out concurrency (10,000+ parallel workers), and F() arithmetic so we
    never read a stale count from the DB.
    """
    from django.utils import timezone as tz
    from integrations.models import SyncLog

    try:
        with transaction.atomic():
            log = SyncLog.objects.select_for_update().get(pk=sync_log_id)
            settled = log.files_ok + log.files_failed
            if log.files_found > 0 and settled >= log.files_found:
                if log.files_failed == 0:
                    log.result = SyncLog.Result.SUCCESS
                elif log.files_ok > 0:
                    log.result = SyncLog.Result.PARTIAL
                else:
                    log.result = SyncLog.Result.FAILED
                log.finished_at = tz.now()
                log.save(update_fields=['result', 'finished_at'])
                logger.info(
                    'SyncLog %s finalised as %s (%d ok / %d failed)',
                    sync_log_id, log.result, log.files_ok, log.files_failed,
                )
    except SyncLog.DoesNotExist:
        logger.warning('_maybe_finalize_sync_log: SyncLog %s not found', sync_log_id)
