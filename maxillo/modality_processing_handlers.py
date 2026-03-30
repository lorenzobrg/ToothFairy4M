"""Modality processing handlers.

These hooks run when a `common.models.Job` completes or fails.

Important: In the object-storage architecture, `FileRegistry.file_path` stores an object key,
so handlers must not assume local filesystem paths.
"""

import json
import logging
import os
from typing import Any, Dict, Optional, Tuple

from django.utils import timezone

from common.file_access import exists as file_exists, open_binary
from common.object_storage import get_object_storage
from common.models import FileRegistry, Job

from .models import Classification, Patient

logger = logging.getLogger(__name__)


class ModalityProcessingHandler:
    """Base class for modality-specific processing handlers."""
    
    def handle_job_completion(self, job, output_files, logs=None):
        """
        Handle job completion for this modality.
        
        Args:
            job: The Job instance that completed
            output_files: Dict of output file types to paths
            logs: Optional logs/transcription text
            
        Returns:
            bool: True if handled successfully, False otherwise
        """
        return False
    
    def handle_job_failure(self, job, error_msg):
        """
        Handle job failure for this modality.
        
        Args:
            job: The Job instance that failed
            error_msg: Error message
            
        Returns:
            bool: True if handled successfully, False otherwise
        """
        return False


class CBCTHandler(ModalityProcessingHandler):
    """Handler for CBCT processing."""

    def _resolve_path_or_key(self, out_spec: Any) -> Optional[str]:
        if not out_spec:
            return None
        if isinstance(out_spec, str):
            return out_spec
        if isinstance(out_spec, dict):
            v = out_spec.get('path') or out_spec.get('key')
            return str(v) if v else None
        return None

    def _stat_path_or_key(self, path_or_key: str) -> Tuple[Optional[int], Optional[str]]:
        if not path_or_key:
            return None, None
        if path_or_key.startswith('/'):
            try:
                from .file_utils import calculate_file_hash
                return os.path.getsize(path_or_key), calculate_file_hash(path_or_key)
            except Exception:
                return None, None

        try:
            info = get_object_storage().head(path_or_key)
            # ETag is the best available stable identifier for MinIO objects.
            return info.content_length, info.etag
        except Exception:
            return None, None
    
    def handle_job_completion(self, job, output_files, logs=None):
        from .file_utils import get_file_type_for_modality
        
        if not job.patient:
            return False
        
        # Clean up existing processed CBCT files
        cbct_processed_type = get_file_type_for_modality('cbct', is_processed=True)
        FileRegistry.objects.filter(patient=job.patient, file_type=cbct_processed_type).delete()
        
        # Register multi-file output (paths may be object-storage keys)
        processed_files: Dict[str, Dict[str, Any]] = {}
        total_size = 0

        if not isinstance(output_files, dict):
            output_files = {}

        for file_type, out_spec in output_files.items():
            path_or_key = self._resolve_path_or_key(out_spec)
            if not path_or_key:
                continue
            if not file_exists(path_or_key):
                continue

            file_size, file_hash = self._stat_path_or_key(path_or_key)
            if isinstance(file_size, int):
                total_size += file_size

            processed_files[str(file_type)] = {
                'path': path_or_key,
                'size': file_size,
                'hash': file_hash,
                'type': str(file_type),
            }
        
        # Create FileRegistry entry
        from common.models import Modality
        modality = Modality.objects.filter(slug='cbct').first()
        
        # Prefer storing volume_nifti key as primary file_path for convenience.
        primary_path = ''
        try:
            primary_path = (processed_files.get('volume_nifti') or {}).get('path') or ''
        except Exception:
            primary_path = ''

        FileRegistry.objects.create(
            patient=job.patient,
            modality=modality,
            file_type=cbct_processed_type,
            file_path=primary_path,
            file_size=total_size,
            file_hash='multi-file',
            processing_job=job,
            metadata={'files': processed_files, 'processed_at': timezone.now().isoformat(), 'logs': logs or ''}
        )
        
        # Update patient status
        job.patient.cbct_processing_status = 'processed'
        job.patient.save()
        
        return True
    
    def handle_job_failure(self, job, error_msg):
        if job.patient:
            job.patient.cbct_processing_status = 'failed'
            job.patient.save()
        return True


class IOSHandler(ModalityProcessingHandler):
    """Handler for IOS processing."""
    
    def handle_job_completion(self, job, output_files, logs=None):
        from .file_utils import get_file_type_for_modality
        
        if not job.patient:
            return False

        # Keep a single "latest" processed upper/lower per patient.
        try:
            FileRegistry.objects.filter(
                patient=job.patient,
                file_type__in=['ios_processed_upper', 'ios_processed_lower'],
            ).delete()
        except Exception:
            pass
        
        # Register output files for IOS (paths may be object-storage keys)
        from common.models import Modality
        modality = Modality.objects.filter(slug='ios').first()

        if not isinstance(output_files, dict):
            output_files = {}

        for logical_name, out_spec in output_files.items():
            path_or_key = None
            if isinstance(out_spec, str):
                path_or_key = out_spec
            elif isinstance(out_spec, dict):
                path_or_key = out_spec.get('path')
            if not path_or_key or not file_exists(path_or_key):
                continue

            name_l = str(logical_name).lower()
            subtype = None
            if 'upper' in name_l:
                subtype = 'upper'
            elif 'lower' in name_l:
                subtype = 'lower'

            registry_type = get_file_type_for_modality('ios', is_processed=True, subtype=subtype) if subtype else 'generic_processed'

            file_size, file_hash = None, None
            if path_or_key.startswith('/'):
                try:
                    from .file_utils import calculate_file_hash

                    file_size = os.path.getsize(path_or_key)
                    file_hash = calculate_file_hash(path_or_key)
                except Exception:
                    file_size, file_hash = None, None
            else:
                try:
                    info = get_object_storage().head(path_or_key)
                    file_size = info.content_length
                    file_hash = info.etag
                except Exception:
                    file_size, file_hash = None, None

            FileRegistry.objects.create(
                patient=job.patient,
                modality=modality,
                file_type=registry_type,
                file_path=path_or_key,
                file_size=file_size or 0,
                file_hash=(file_hash or '')[:64] if file_hash else 'object',
                processing_job=job,
                metadata={'processed_at': timezone.now().isoformat()}
            )
        
        # Update patient status
        job.patient.ios_processing_status = 'processed'
        job.patient.save()
        
        # Update dependent bite classification jobs
        dependent_bite_jobs = job.dependent_jobs.filter(modality_slug='bite_classification')
        for bite_job in dependent_bite_jobs:
            if output_files:
                bite_job.input_file_path = json.dumps(output_files)
                bite_job.save()
        
        return True
    
    def handle_job_failure(self, job, error_msg):
        if job.patient:
            job.patient.ios_processing_status = 'failed'
            job.patient.save()
        return True


class AudioHandler(ModalityProcessingHandler):
    """Handler for audio/voice processing."""
    
    def handle_job_completion(self, job, output_files, logs=None):
        if not job.voice_caption:
            return False
        
        job.voice_caption.processing_status = 'completed'
        
        # Extract transcription
        if logs and isinstance(logs, str) and logs.strip():
            job.voice_caption.text_caption = logs.strip()
        else:
            # Try to extract from output files (local path or object key)
            if isinstance(output_files, dict):
                for out_spec in output_files.values():
                    path_or_key = None
                    if isinstance(out_spec, str):
                        path_or_key = out_spec
                    elif isinstance(out_spec, dict):
                        path_or_key = out_spec.get('path')
                    if not path_or_key:
                        continue
                    if not str(path_or_key).lower().endswith('.txt'):
                        continue
                    try:
                        fh, _info = open_binary(path_or_key)
                        try:
                            text_content = fh.read().decode('utf-8', errors='replace').strip()
                        finally:
                            try:
                                fh.close()
                            except Exception:
                                pass
                        if text_content:
                            job.voice_caption.text_caption = text_content
                            break
                    except Exception as e:
                        logger.error(f"Error reading text output {path_or_key}: {e}")
        
        job.voice_caption.save_original_transcription()
        job.voice_caption.save()
        
        return True
    
    def handle_job_failure(self, job, error_msg):
        if job.voice_caption:
            job.voice_caption.processing_status = 'failed'
            job.voice_caption.save()
        return True


class BiteClassificationHandler(ModalityProcessingHandler):
    """Handler for bite classification processing."""
    
    def handle_job_completion(self, job, output_files, logs=None):
        if not job.patient:
            return False
        
        # Parse classification from logs or output files
        classification_data = {}
        if logs:
            try:
                classification_data = json.loads(logs)
            except (json.JSONDecodeError, TypeError):
                pass
        
        if not classification_data:
            if isinstance(output_files, dict):
                for out_spec in output_files.values():
                    path_or_key = None
                    if isinstance(out_spec, str):
                        path_or_key = out_spec
                    elif isinstance(out_spec, dict):
                        path_or_key = out_spec.get('path')
                    if not path_or_key or not str(path_or_key).lower().endswith('.json'):
                        continue
                    try:
                        fh, _info = open_binary(path_or_key)
                        try:
                            payload = fh.read().decode('utf-8', errors='replace')
                        finally:
                            try:
                                fh.close()
                            except Exception:
                                pass
                        classification_data = json.loads(payload)
                        break
                    except Exception:
                        pass
        
        if classification_data:
            # Create or update pipeline classification
            Classification.objects.update_or_create(
                patient=job.patient,
                classifier='pipeline',
                defaults={
                    'sagittal_left': classification_data.get('sagittal_left', 'Unknown'),
                    'sagittal_right': classification_data.get('sagittal_right', 'Unknown'),
                    'vertical': classification_data.get('vertical', 'Unknown'),
                    'transverse': classification_data.get('transverse', 'Unknown'),
                    'midline': classification_data.get('midline', 'Unknown'),
                }
            )
        
        return True


# Registry of handlers by modality slug
_HANDLER_REGISTRY = {}


def register_handler(modality_slug: str, handler: ModalityProcessingHandler):
    """Register a processing handler for a modality."""
    _HANDLER_REGISTRY[modality_slug] = handler


def get_handler(modality_slug: str) -> Optional[ModalityProcessingHandler]:
    """Get the processing handler for a modality."""
    return _HANDLER_REGISTRY.get(modality_slug)


def handle_modality_job_completion(job, output_files, logs=None):
    """
    Handle job completion using the registered handler for the job's modality.
    
    Args:
        job: The Job instance
        output_files: Dict of output files
        logs: Optional logs/transcription
        
    Returns:
        bool: True if handled by a specific handler, False if generic handling needed
    """
    handler = get_handler(job.modality_slug)
    if handler:
        return handler.handle_job_completion(job, output_files, logs)
    return False


def handle_modality_job_failure(job, error_msg):
    """
    Handle job failure using the registered handler for the job's modality.
    
    Args:
        job: The Job instance
        error_msg: Error message
        
    Returns:
        bool: True if handled by a specific handler, False if generic handling needed
    """
    handler = get_handler(job.modality_slug)
    if handler:
        return handler.handle_job_failure(job, error_msg)
    return False


# Register built-in handlers
register_handler('cbct', CBCTHandler())
register_handler('ios', IOSHandler())
register_handler('audio', AudioHandler())
register_handler('voice', AudioHandler())  # Voice uses same handler as audio
register_handler('bite_classification', BiteClassificationHandler())

