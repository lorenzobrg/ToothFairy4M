import re
from typing import Any, Optional

from django.conf import settings

_QUEUE_NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _sanitize_queue_name(name: Optional[str], *, default: str) -> str:
    q = (name or "").strip()
    if not q:
        return default
    if not _QUEUE_NAME_RE.match(q):
        return default
    return q


def _project_slug_for_job(job: Any) -> Optional[str]:
    try:
        patient = getattr(job, "patient", None)
        if patient is None:
            voice_caption = getattr(job, "voice_caption", None)
            patient = getattr(voice_caption, "patient", None) if voice_caption is not None else None
        project = getattr(patient, "project", None) if patient is not None else None
        slug = getattr(project, "slug", None) if project is not None else None
        return slug or None
    except Exception:
        return None


def select_runner_queue(job: Any) -> str:
    """Select the Celery queue for a Job.

    This is the "runner allowlisting" mechanism:
    - Jobs are sent to queues based on project and/or modality.
    - Runner nodes subscribe only to the queues they are allowed to execute.

    Priority:
    1) Per-project mapping (RUNNER_QUEUE_BY_PROJECT)
    2) Per-modality mapping (RUNNER_QUEUE_BY_MODALITY)
    3) RUNNER_DEFAULT_QUEUE
    """

    default_queue = getattr(settings, "RUNNER_DEFAULT_QUEUE", "runner") or "runner"
    queue_by_project = getattr(settings, "RUNNER_QUEUE_BY_PROJECT", None) or {}
    queue_by_modality = getattr(settings, "RUNNER_QUEUE_BY_MODALITY", None) or {}

    project_slug = _project_slug_for_job(job)
    if project_slug and isinstance(queue_by_project, dict):
        q = queue_by_project.get(project_slug)
        if isinstance(q, str) and q.strip():
            return _sanitize_queue_name(q, default=default_queue)

    modality_slug = getattr(job, "modality_slug", None)
    if modality_slug and isinstance(queue_by_modality, dict):
        q = queue_by_modality.get(str(modality_slug))
        if isinstance(q, str) and q.strip():
            return _sanitize_queue_name(q, default=default_queue)

    return _sanitize_queue_name(default_queue, default="runner")
