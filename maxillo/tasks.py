import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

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

        job.status = "processing"
        job.started_at = timezone.now()
        job.worker_id = f"celery:{task_id}"
        job.save()

    try:
        result = run_job(job)

        # Persist outputs and mark completed
        job = Job.objects.get(id=job_id)
        job.mark_completed(output_files=result.outputs)
        return {"success": True, "outputs": result.outputs}
    except RunnerError as e:
        logger.error("Runner failed for job %s: %s", job_id, e, exc_info=True)
        job = Job.objects.get(id=job_id)
        job.mark_failed(str(e), can_retry=True)
        return {"success": False, "error": str(e)}
    except Exception as e:
        logger.error("Unexpected failure for job %s: %s", job_id, e, exc_info=True)
        job = Job.objects.get(id=job_id)
        job.mark_failed(str(e), can_retry=True)
        raise
