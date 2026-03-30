import os

from celery import Celery


os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'toothfairy.settings')

app = Celery('toothfairy')

# Load Celery settings from Django settings.py with CELERY_ prefix.
app.config_from_object('django.conf:settings', namespace='CELERY')

# Auto-discover tasks.py from installed apps.
app.autodiscover_tasks()
