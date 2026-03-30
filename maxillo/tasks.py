import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone
from django.conf import settings

from common.models import Job
from .runner import RunnerError, run_job

logger = logging.getLogger(__name__)


@shared_task(bind=True, acks_late=True)
def process_job(self, job_id: int):
    """Claim and process a Job using the runner."""
    task_id = getattr(self.request, "id", "") or "celery"

    with transaction.atomic():
        job = Job.objects.select_for_update().get(id=job_id)
        if job.status not in {"pending", "retrying"}:
            logger.info("Skipping job %s: status=%s", job.id, job.status)
            return {"skipped": True, "status": job.status}

        # If this modality isn't configured, fail fast WITHOUT setting started_at.
        algo_map = getattr(settings, "ALGORITHM_IMAGE_MAP", None) or {}
        if not algo_map.get(job.modality_slug):
            msg = f"No algorithm image configured for modality '{job.modality_slug}'"
            job.status = "failed"
            job.error_logs = msg
            job.worker_id = ""
            job.save(update_fields=["status", "error_logs", "worker_id"])
            try:
                from .modality_processing_handlers import handle_modality_job_failure

                handle_modality_job_failure(job, msg)
            except Exception:
                logger.exception("Failed to run modality failure handler for job %s", job.id)
            return {"success": False, "error": msg, "failed_fast": True}

        job.status = "processing"
        job.started_at = timezone.now()
        job.worker_id = f"celery:{task_id}"
        job.save()

    try:
        result = run_job(job)

        # Persist outputs and mark completed
        job = Job.objects.get(id=job_id)
        job.mark_completed(output_files=result.outputs)
        try:
            from .modality_processing_handlers import handle_modality_job_completion

            handle_modality_job_completion(job, result.outputs, logs=result.logs)
        except Exception:
            logger.exception("Failed to run modality completion handler for job %s", job.id)
        return {"success": True, "outputs": result.outputs}
    except RunnerError as e:
        logger.error("Runner failed for job %s: %s", job_id, e, exc_info=True)
        job = Job.objects.get(id=job_id)
        job.mark_failed(str(e), can_retry=True)
        # Only mark patient as failed if this was a terminal failure.
        try:
            job = Job.objects.get(id=job_id)
            if job.status == "failed":
                from .modality_processing_handlers import handle_modality_job_failure

                handle_modality_job_failure(job, str(e))
        except Exception:
            logger.exception("Failed to run modality failure handler for job %s", job_id)
        return {"success": False, "error": str(e), "status": job.status}
    except Exception as e:
        logger.error("Unexpected failure for job %s: %s", job_id, e, exc_info=True)
        job = Job.objects.get(id=job_id)
        job.mark_failed(str(e), can_retry=True)
        try:
            job = Job.objects.get(id=job_id)
            if job.status == "failed":
                from .modality_processing_handlers import handle_modality_job_failure

                handle_modality_job_failure(job, str(e))
        except Exception:
            logger.exception("Failed to run modality failure handler for job %s", job_id)
        raise
