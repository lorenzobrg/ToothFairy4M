"""Job management API endpoints."""
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.utils.decorators import method_decorator
from django.views import View
import json
import logging
import traceback
from common.models import Job

logger = logging.getLogger(__name__)


@csrf_exempt
@require_http_methods(["GET"])
def get_job_status(request, job_id):
    """
    API endpoint to get job status
    URL: /api/processing/jobs/<job_id>/status/
    """
    try:
        job = Job.objects.get(id=job_id)
        
        job_data = {
            'id': job.id,
            'modality': job.modality_slug,
            'status': job.status,
            'priority': job.priority,
            'created_at': job.created_at.isoformat(),
            'started_at': job.started_at.isoformat() if job.started_at else None,
            'completed_at': job.completed_at.isoformat() if job.completed_at else None,
            'retry_count': job.retry_count,
            'max_retries': job.max_retries,
            'error_logs': job.error_logs,
            'worker_id': job.worker_id,
            'input_file_path': job.input_file_path,
            'output_files': job.output_files,
        }
        
        # Add related object info
        if job.patient:
            job_data['patient_id'] = job.patient.patient_id
        
        if job.voice_caption:
            job_data['voice_caption_id'] = job.voice_caption.id
        
        return JsonResponse({
            'success': True,
            'job': job_data
        })
        
    except Job.DoesNotExist:
        logger.error(f"Job with ID {job_id} not found for status check.")
        return JsonResponse({'error': 'Job not found'}, status=404)
    except Exception as e:
        logger.error(f"Error getting job status for {job_id}: {e}")
        logger.error(f"Full traceback: {traceback.format_exc()}")
        return JsonResponse({'error': str(e)}, status=500)


@method_decorator(csrf_exempt, name='dispatch')
class ProcessingJobListView(View):
    """
    List/create processing jobs
    URL: /api/processing/jobs/
    """
    
    def get(self, request):
        """Get all jobs with filtering"""
        try:
            # Query parameters
            job_type = request.GET.get('job_type')
            status = request.GET.get('status')
            limit = int(request.GET.get('limit', 50))
            offset = int(request.GET.get('offset', 0))
            
            # Build query
            jobs = Job.objects.all()
            
            if job_type:
                jobs = jobs.filter(modality_slug=job_type)
            if status:
                jobs = jobs.filter(status=status)
            
            # Apply pagination
            total_count = jobs.count()
            jobs = jobs[offset:offset + limit]
            
            jobs_data = []
            for job in jobs:
                job_data = {
                    'id': job.id,
                    'modality': job.modality_slug,
                    'status': job.status,
                    'priority': job.priority,
                    'created_at': job.created_at.isoformat(),
                    'started_at': job.started_at.isoformat() if job.started_at else None,
                    'completed_at': job.completed_at.isoformat() if job.completed_at else None,
                    'retry_count': job.retry_count,
                    'worker_id': job.worker_id,
                }
                
                if job.voice_caption:
                    job_data['voice_caption_id'] = job.voice_caption.id
                
                jobs_data.append(job_data)
            
            return JsonResponse({
                'success': True,
                'jobs': jobs_data,
                'pagination': {
                    'total_count': total_count,
                    'limit': limit,
                    'offset': offset,
                    'has_more': offset + limit < total_count
                }
            })
            
        except Exception as e:
            logger.error(f"Error listing processing jobs: {e}")
            logger.error(f"Full traceback: {traceback.format_exc()}")
            return JsonResponse({'error': str(e)}, status=500)

