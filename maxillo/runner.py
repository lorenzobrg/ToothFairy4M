import json
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from django.conf import settings

from common.object_storage import get_object_storage

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RunnerResult:
    outputs: Dict[str, Any]
    logs: str = ""


class RunnerError(RuntimeError):
    pass


def _parse_input_spec(input_file_path: str) -> Any:
    """Parse Job.input_file_path.

    Historically this is either:
    - a single string path
    - a JSON-encoded dict mapping subtypes to paths

    In the object-storage architecture, strings are treated as object keys.
    """
    if not input_file_path:
        return ""
    s = input_file_path.strip()
    if s.startswith("{") or s.startswith("["):
        try:
            return json.loads(s)
        except Exception:
            return input_file_path
    return input_file_path


def _localize_inputs(
    *,
    workdir: str,
    input_spec: Any,
) -> Tuple[Dict[str, str], List[str]]:
    """Download input objects into workdir and return mapping logical_name -> local_path.

    Returns (inputs, source_keys)
    """
    storage = get_object_storage()
    # IMPORTANT: The Docker daemon runs on the host. Since Celery runs inside a
    # container, we cannot bind-mount a container-local path. Instead we stage
    # everything under {workdir}/work and `docker cp` that directory into the
    # algorithm container as /work.
    inputs_dir = os.path.join(workdir, "work", "input")
    os.makedirs(inputs_dir, exist_ok=True)

    localized: Dict[str, str] = {}
    source_keys: List[str] = []

    def download_one(logical_name: str, key_or_path: str):
        if not key_or_path:
            return
        if key_or_path.startswith("/"):
            # Local path (migration / dev)
            localized[logical_name] = key_or_path
            return

        key = key_or_path.lstrip("/")
        # If key points to a "folder" prefix, download everything under it.
        if not storage.exists(key) and (key.endswith("/") or "/" in key):
            prefix = key.rstrip("/") + "/"
            keys = list(storage.list_keys(prefix))
            if not keys:
                raise RunnerError(f"Input object not found: {key}")
            for idx, child_key in enumerate(keys):
                child_name = f"{logical_name}_{idx}"
                download_one(child_name, child_key)
            return

        base = os.path.basename(key.rstrip("/")) or logical_name
        # Avoid accidental overwrite when multiple inputs share a basename.
        filename = f"{logical_name}__{base}" if logical_name and logical_name != base else base
        dest = os.path.join(inputs_dir, filename)
        key_n = storage.normalize_key(key)
        storage._client.fget_object(storage.bucket, key_n, dest)
        localized[logical_name] = f"/work/input/{filename}"
        source_keys.append(key)

    if isinstance(input_spec, dict):
        # Common pattern: {"files": [key1, key2, ...]}
        files_list = input_spec.get("files") if isinstance(input_spec.get("files"), list) else None
        if files_list is not None:
            for idx, v in enumerate(files_list):
                download_one(f"file_{idx}", str(v))
        else:
            for k, v in input_spec.items():
                if isinstance(v, list):
                    for idx, item in enumerate(v):
                        download_one(f"{k}_{idx}", str(item))
                else:
                    download_one(str(k), str(v))
    elif isinstance(input_spec, list):
        for idx, v in enumerate(input_spec):
            download_one(f"file_{idx}", str(v))
    else:
        download_one("input", str(input_spec))

    return localized, source_keys


def _run_docker(
    *,
    image: str,
    workdir: str,
    env: Dict[str, str],
) -> str:
    local_work_dir = os.path.join(workdir, "work")
    os.makedirs(local_work_dir, exist_ok=True)

    create_cmd = ["docker", "create"]
    for k, v in env.items():
        create_cmd.extend(["-e", f"{k}={v}"])
    create_cmd.append(image)

    logger.info("Runner docker create cmd: %s", " ".join(create_cmd))
    create_proc = subprocess.run(create_cmd, capture_output=True, text=True)
    if create_proc.returncode != 0:
        combined = (create_proc.stdout or "") + "\n" + (create_proc.stderr or "")
        raise RunnerError(f"Failed to create algorithm container: {combined[-2000:]}")

    container_id = (create_proc.stdout or "").strip()
    if not container_id:
        raise RunnerError("Failed to create algorithm container: no container id returned")

    try:
        # Stage /work into the container.
        cp_in_cmd = ["docker", "cp", local_work_dir, f"{container_id}:/"]
        logger.info("Runner docker cp(in) cmd: %s", " ".join(cp_in_cmd))
        cp_in_proc = subprocess.run(cp_in_cmd, capture_output=True, text=True)
        if cp_in_proc.returncode != 0:
            combined = (cp_in_proc.stdout or "") + "\n" + (cp_in_proc.stderr or "")
            raise RunnerError(f"Failed to stage inputs into algorithm container: {combined[-2000:]}")

        start_cmd = ["docker", "start", "-a", container_id]
        logger.info("Runner docker start cmd: %s", " ".join(start_cmd))
        start_proc = subprocess.run(start_cmd, capture_output=True, text=True)

        logs = ""
        if start_proc.stdout:
            logs += start_proc.stdout
        if start_proc.stderr:
            logs += "\n" + start_proc.stderr

        # Always try to copy outputs back, even on failure, to aid debugging.
        cp_out_cmd = ["docker", "cp", f"{container_id}:/work/output", local_work_dir]
        logger.info("Runner docker cp(out) cmd: %s", " ".join(cp_out_cmd))
        subprocess.run(cp_out_cmd, capture_output=True, text=True)

        if start_proc.returncode != 0:
            raise RunnerError(f"Algorithm container failed with code {start_proc.returncode}: {logs[-2000:]}")

        return logs
    finally:
        subprocess.run(["docker", "rm", "-f", container_id], capture_output=True, text=True)


def run_job(job) -> RunnerResult:
    """Execute an algorithm container for a Job and upload produced outputs.

    This expects an algorithm image mapping via settings.ALGORITHM_IMAGE_MAP.
    Output contract: container writes /work/output/manifest.json (JSON).
    """
    algo_map = getattr(settings, "ALGORITHM_IMAGE_MAP", None) or {}
    image = algo_map.get(job.modality_slug)
    if not image:
        raise RunnerError(f"No algorithm image configured for modality {job.modality_slug}")

    storage = get_object_storage()

    workdir = tempfile.mkdtemp(prefix=f"tf_run_job_{job.id}_")
    try:
        input_spec = _parse_input_spec(job.input_file_path)
        if isinstance(input_spec, str) and isinstance(getattr(job, "output_files", None), dict):
            input_files = job.output_files.get("input_files")
            if isinstance(input_files, list) and input_files:
                input_spec = input_files
        localized_inputs, source_keys = _localize_inputs(workdir=workdir, input_spec=input_spec)

        input_manifest_path = os.path.join(workdir, "work", "input", "manifest.json")
        output_dir = os.path.join(workdir, "work", "output")
        os.makedirs(output_dir, exist_ok=True)
        output_manifest_path = os.path.join(output_dir, "manifest.json")

        with open(input_manifest_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "version": 1,
                    "job": {"id": job.id, "modality": job.modality_slug},
                    "inputs": localized_inputs,
                    "source_keys": source_keys,
                },
                f,
                indent=2,
            )

        env = {
            "TF_JOB_ID": str(job.id),
            "TF_MODALITY": str(job.modality_slug),
            "TF_INPUT_MANIFEST": "/work/input/manifest.json",
            "TF_OUTPUT_MANIFEST": "/work/output/manifest.json",
        }

        logs = _run_docker(image=image, workdir=workdir, env=env)

        if not os.path.exists(output_manifest_path):
            raise RunnerError("Algorithm did not write output manifest")

        with open(output_manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)

        outputs = manifest.get("outputs", {})
        if not isinstance(outputs, dict):
            raise RunnerError("Invalid output manifest: 'outputs' must be an object")

        uploaded_outputs: Dict[str, Any] = {}
        project_slug = "default"
        try:
            project = getattr(getattr(job, "patient", None), "project", None)
            project_slug = getattr(project, "slug", None) or project_slug
        except Exception:
            project_slug = "default"

        for logical_name, out_spec in outputs.items():
            # Allow either string path or {path, content_type}
            if isinstance(out_spec, str):
                out_path = out_spec
                content_type = None
            elif isinstance(out_spec, dict):
                out_path = out_spec.get("path")
                content_type = out_spec.get("content_type")
            else:
                continue

            if not out_path:
                continue

            abs_out_path = out_path
            if not abs_out_path.startswith("/"):
                abs_out_path = os.path.join(output_dir, out_path)

            if not os.path.exists(abs_out_path):
                raise RunnerError(f"Declared output not found: {logical_name} -> {abs_out_path}")

            # Upload under {project}/processed/{modality}/job_{id}/
            key = f"{project_slug}/processed/{job.modality_slug}/job_{job.id}/{os.path.basename(abs_out_path)}"
            storage.upload_file(abs_out_path, key=key, content_type=content_type)
            uploaded_outputs[logical_name] = {
                "path": key,
                "filename": os.path.basename(abs_out_path),
                "content_type": content_type,
            }

        return RunnerResult(outputs=uploaded_outputs, logs=logs)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
