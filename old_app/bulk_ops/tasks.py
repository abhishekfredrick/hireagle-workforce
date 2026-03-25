"""
Celery tasks for bulk resume processing.

Three task types mirror the three BulkProcessingService modes:
  - process_single_candidate      → extract text + AI extraction + create Candidate
  - process_single_analysis       → AI analysis + create Analysis record
  - process_upload_and_analyze    → extract + AI extraction + create Candidate + AI analysis

Each task:
  - Takes only IDs (never ORM objects) — avoids stale data in distributed workers
  - Marks BulkJobItem status to 'processing' → 'success' / 'failed' / 'skipped'
  - Retries up to 2 times on transient errors (network, AI timeouts)
  - Calls _increment_progress after completion to update BulkJob counters

finalize_bulk_job is used as a Celery chord callback to set final BulkJob status
after ALL items in a group have completed.
"""

import logging
from datetime import datetime

from celery import shared_task

logger = logging.getLogger(__name__)


# ─── Candidate Creation Task ─────────────────────────────────────────────────

@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=10,
    acks_late=True,
    name='bulk_ops.tasks.process_single_candidate',
)
def process_single_candidate(self, item_id: str, file_path: str, filename: str, user_id: str):
    """
    Process a single resume file:
      1. Extract text (PDF/DOCX)
      2. Duplicate check via email/phone regex
      3. AI extraction (Claude)
      4. Create Candidate record
    """
    from bulk_ops.models import BulkJobItem
    from candidates.models import Candidate
    from services.file_service import FileService
    from services.ai_service import ClaudeService
    from services.bulk_service import BulkProcessingService

    try:
        item = BulkJobItem.objects.get(pk=item_id)
    except BulkJobItem.DoesNotExist:
        logger.error("BulkJobItem %s not found", item_id)
        return

    item.status = 'processing'
    item.save(update_fields=['status'])

    try:
        # 1. Extract text
        extracted_text = FileService.extract_text(file_path)

        # 2. Duplicate check BEFORE calling LLM
        dup_candidate = BulkProcessingService._check_raw_duplicate(extracted_text, user_id)
        if dup_candidate:
            dup_name = f"{dup_candidate.first_name} {dup_candidate.last_name}".strip()
            item.status = 'skipped'
            item.message = f"Duplicate candidate '{dup_name}'. Skipped."
            item.candidate = dup_candidate
            item.processed_at = datetime.utcnow()
            item.save()
            logger.info("Duplicate detected for %s → %s", filename, dup_name)
            _increment_progress(item.bulk_job_id)
            return

        # 3. AI extraction
        claude = ClaudeService()
        extracted_data = claude.extract_resume_data(extracted_text, user_id=user_id)

        # 4. Fetch user's org
        from accounts.models import User as _User
        try:
            _org = _User.objects.get(pk=user_id).organization
        except _User.DoesNotExist:
            _org = None

        # 5. Create candidate
        candidate = Candidate(created_by_id=user_id, organization=_org)
        candidate.first_name = extracted_data.get('first_name') or 'Unknown'
        candidate.last_name = extracted_data.get('last_name') or 'Unknown'
        candidate.email = extracted_data.get('email') or ''
        candidate.phone = extracted_data.get('phone') or ''
        candidate.location = extracted_data.get('location') or ''
        candidate.linkedin_url = extracted_data.get('linkedin_url') or ''
        candidate.github_url = extracted_data.get('github_url') or ''
        candidate.portfolio_url = extracted_data.get('portfolio_url') or ''
        candidate.resume_file_path = file_path
        candidate.resume_file_name = filename
        candidate.resume_text = extracted_text
        candidate.extracted_data = extracted_data
        candidate.resume_upload_date = datetime.utcnow()
        candidate.save()

        item.status = 'success'
        item.message = f"Profile created: {candidate.first_name} {candidate.last_name}"
        item.candidate = candidate
        item.processed_at = datetime.utcnow()
        item.save()

        logger.info("✅ Candidate created: %s → %s %s", filename, candidate.first_name, candidate.last_name)

    except Exception as exc:
        logger.exception("❌ process_single_candidate failed for %s: %s", filename, exc)
        try:
            # Retry on transient errors
            raise self.retry(exc=exc)
        except self.MaxRetriesExceededError:
            try:
                item = BulkJobItem.objects.get(pk=item_id)
                item.status = 'failed'
                item.message = f"Error: {str(exc)}"
                item.processed_at = datetime.utcnow()
                item.save()
            except Exception:
                pass

    finally:
        _increment_progress(item.bulk_job_id)


# ─── Analysis Task ────────────────────────────────────────────────────────────

@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=10,
    acks_late=True,
    name='bulk_ops.tasks.process_single_analysis',
)
def process_single_analysis(self, item_id: str, candidate_id: str, job_id: str, user_id: str):
    """
    Analyse a single candidate resume against a job description:
      1. Load candidate resume_text + job JD text
      2. AI analysis (Claude)
      3. Create Analysis record
    """
    import json as json_module
    from bulk_ops.models import BulkJobItem
    from candidates.models import Candidate
    from jobs.models import Job
    from analytics.models import Analysis
    from services.ai_service import ClaudeService

    try:
        item = BulkJobItem.objects.get(pk=item_id)
    except BulkJobItem.DoesNotExist:
        logger.error("BulkJobItem %s not found", item_id)
        return

    item.status = 'processing'
    item.save(update_fields=['status'])

    try:
        candidate = Candidate.objects.get(pk=candidate_id)
        job = Job.objects.get(pk=job_id)

        resume_text = candidate.resume_text or ''
        jd_json = job.enhanced_jd_json
        jd_text = (
            json_module.dumps(jd_json) if isinstance(jd_json, dict)
            else (jd_json or job.original_jd_text or '')
        )

        claude = ClaudeService()
        result = claude.analyze_resume(
            resume_text=resume_text,
            jd_text=jd_text,
            jd_title=job.title or 'Job',
            user_id=user_id,
            job_id=str(job.id),
            candidate_id=str(candidate.id),
        )

        analysis = Analysis(
            job=job,
            candidate=candidate,
            analyzed_by_id=user_id,
            overall_score=result.get('overall_score', 0),
            is_suitable=result.get('overall_score', 0) >= 70,
            technical_skills_score=result.get('technical_skills_score'),
            soft_skills_score=result.get('soft_skills_score'),
            experience_score=result.get('experience_score'),
            education_score=result.get('education_score'),
            domain_knowledge_score=result.get('domain_knowledge_score'),
            project_relevance_score=result.get('project_relevance_score'),
            skill_matches=result.get('skill_matches'),
            strengths=result.get('strengths'),
            gaps=result.get('gaps'),
            recommendation_summary=result.get('recommendation_summary'),
            talking_points=result.get('talking_points'),
            analytics_data=result,
        )
        analysis.save()

        item.status = 'success'
        item.message = f"Analysis complete — Score: {result.get('overall_score', 0)}/100"
        item.analysis = analysis
        item.candidate = candidate
        item.processed_at = datetime.utcnow()
        item.save()

        logger.info(
            "✅ Analysis: %s %s → Score %s",
            candidate.first_name, candidate.last_name,
            result.get('overall_score', 0),
        )

    except Exception as exc:
        logger.exception("❌ process_single_analysis failed for item %s: %s", item_id, exc)
        try:
            raise self.retry(exc=exc)
        except self.MaxRetriesExceededError:
            try:
                item = BulkJobItem.objects.get(pk=item_id)
                item.status = 'failed'
                item.message = f"Error: {str(exc)}"
                item.processed_at = datetime.utcnow()
                item.save()
            except Exception:
                pass

    finally:
        _increment_progress(item.bulk_job_id)


# ─── Upload + Analyze Task ────────────────────────────────────────────────────

@shared_task(
    bind=True,
    max_retries=2,
    default_retry_delay=10,
    acks_late=True,
    name='bulk_ops.tasks.process_upload_and_analyze',
)
def process_upload_and_analyze(self, item_id: str, file_path: str, filename: str, job_id: str, user_id: str):
    """
    Full pipeline: extract resume → create Candidate → analyze against job.
    """
    import json as json_module
    from bulk_ops.models import BulkJobItem
    from candidates.models import Candidate
    from jobs.models import Job
    from analytics.models import Analysis
    from services.file_service import FileService
    from services.ai_service import ClaudeService
    from services.bulk_service import BulkProcessingService

    try:
        item = BulkJobItem.objects.get(pk=item_id)
    except BulkJobItem.DoesNotExist:
        logger.error("BulkJobItem %s not found", item_id)
        return

    item.status = 'processing'
    item.save(update_fields=['status'])

    try:
        # ── Phase 1: Create Candidate ──────────────────────────────────────
        extracted_text = FileService.extract_text(file_path)

        dup = BulkProcessingService._check_raw_duplicate(extracted_text, user_id)
        if dup:
            dup_name = f"{dup.first_name} {dup.last_name}".strip()
            item.status = 'skipped'
            item.message = f"Duplicate '{dup_name}'. Skipped."
            item.candidate = dup
            item.processed_at = datetime.utcnow()
            item.save()
            logger.info("Duplicate (upload+analyze): %s → %s", filename, dup_name)
            _increment_progress(item.bulk_job_id)
            return

        claude = ClaudeService()
        extracted_data = claude.extract_resume_data(extracted_text, user_id=user_id)

        from accounts.models import User as _User
        try:
            _org = _User.objects.get(pk=user_id).organization
        except _User.DoesNotExist:
            _org = None

        candidate = Candidate(created_by_id=user_id, organization=_org)
        candidate.first_name = extracted_data.get('first_name') or 'Unknown'
        candidate.last_name = extracted_data.get('last_name') or 'Unknown'
        candidate.email = extracted_data.get('email') or ''
        candidate.phone = extracted_data.get('phone') or ''
        candidate.location = extracted_data.get('location') or ''
        candidate.linkedin_url = extracted_data.get('linkedin_url') or ''
        candidate.github_url = extracted_data.get('github_url') or ''
        candidate.portfolio_url = extracted_data.get('portfolio_url') or ''
        candidate.resume_file_path = file_path
        candidate.resume_file_name = filename
        candidate.resume_text = extracted_text
        candidate.extracted_data = extracted_data
        candidate.resume_upload_date = datetime.utcnow()
        candidate.save()

        item.candidate = candidate
        item.save(update_fields=['candidate'])
        logger.info("✅ Phase 1 complete: %s → %s %s", filename, candidate.first_name, candidate.last_name)

        # ── Phase 2: Analyze ───────────────────────────────────────────────
        job = Job.objects.get(pk=job_id)
        jd_json = job.enhanced_jd_json
        jd_text = (
            json_module.dumps(jd_json) if isinstance(jd_json, dict)
            else (jd_json or job.original_jd_text or '')
        )

        result = claude.analyze_resume(
            resume_text=candidate.resume_text or '',
            jd_text=jd_text,
            jd_title=job.title or 'Job',
            user_id=user_id,
            job_id=str(job.id),
            candidate_id=str(candidate.id),
        )

        analysis = Analysis(
            job=job,
            candidate=candidate,
            analyzed_by_id=user_id,
            overall_score=result.get('overall_score', 0),
            is_suitable=result.get('overall_score', 0) >= 70,
            technical_skills_score=result.get('technical_skills_score'),
            soft_skills_score=result.get('soft_skills_score'),
            experience_score=result.get('experience_score'),
            education_score=result.get('education_score'),
            domain_knowledge_score=result.get('domain_knowledge_score'),
            project_relevance_score=result.get('project_relevance_score'),
            skill_matches=result.get('skill_matches'),
            strengths=result.get('strengths'),
            gaps=result.get('gaps'),
            recommendation_summary=result.get('recommendation_summary'),
            talking_points=result.get('talking_points'),
            analytics_data=result,
        )
        analysis.save()

        score = result.get('overall_score', 0)
        candidate_name = f"{candidate.first_name} {candidate.last_name}"
        item.status = 'success'
        item.message = f"Created & Analyzed: {candidate_name} — Score: {score}/100"
        item.analysis = analysis
        item.processed_at = datetime.utcnow()
        item.save()

        logger.info("✅ Phase 2 complete: %s → Score %s", candidate_name, score)

    except Exception as exc:
        logger.exception("❌ process_upload_and_analyze failed for %s: %s", filename, exc)
        try:
            raise self.retry(exc=exc)
        except self.MaxRetriesExceededError:
            try:
                item = BulkJobItem.objects.get(pk=item_id)
                item.status = 'failed'
                item.message = f"Error: {str(exc)}"
                item.processed_at = datetime.utcnow()
                item.save()
            except Exception:
                pass

    finally:
        _increment_progress(item.bulk_job_id)


# ─── Chord Finalisation Callback ──────────────────────────────────────────────

@shared_task(name='bulk_ops.tasks.finalize_bulk_job')
def finalize_bulk_job(results, bulk_job_id: str):
    """
    Called automatically by Celery chord after ALL items in a group finish.
    Recalculates final counts and sets BulkJob.status.
    """
    from bulk_ops.models import BulkJob, BulkJobItem

    try:
        bulk_job = BulkJob.objects.get(pk=bulk_job_id)
    except BulkJob.DoesNotExist:
        logger.error("finalize_bulk_job: BulkJob %s not found", bulk_job_id)
        return

    items = BulkJobItem.objects.filter(bulk_job_id=bulk_job_id)
    total = items.count()
    processed = items.filter(status__in=['success', 'failed', 'skipped']).count()
    failed = items.filter(status='failed').count()
    skipped = items.filter(status='skipped').count()

    bulk_job.processed_items = processed
    bulk_job.failed_items = failed
    bulk_job.completed_at = datetime.utcnow()

    if failed > 0 and failed == total - skipped:
        bulk_job.status = 'failed'
    elif failed > 0:
        bulk_job.status = 'completed_with_errors'
    else:
        bulk_job.status = 'completed'

    bulk_job.save()
    logger.info(
        "📊 BulkJob %s finalised: %s (%d/%d processed, %d failed, %d skipped)",
        bulk_job.job_code, bulk_job.status, processed, total, failed, skipped,
    )


# ─── Internal helper ─────────────────────────────────────────────────────────

def _increment_progress(bulk_job_id):
    """Update processed/failed counts on the BulkJob after each item completes."""
    from bulk_ops.models import BulkJob, BulkJobItem
    try:
        bj = BulkJob.objects.get(pk=bulk_job_id)
        items = BulkJobItem.objects.filter(bulk_job_id=bulk_job_id)
        bj.processed_items = items.filter(status__in=['success', 'failed', 'skipped']).count()
        bj.failed_items = items.filter(status='failed').count()
        bj.save(update_fields=['processed_items', 'failed_items'])
    except Exception:
        pass
