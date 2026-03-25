"""
Celery configuration for hireagle_workforce.
All AI calls and background processing run through Celery + Redis.
"""
import os
from celery import Celery

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'hireagle_workforce.settings')

app = Celery('hireagle_workforce')

# Read Celery config from Django settings, under the CELERY_ namespace
app.config_from_object('django.conf:settings', namespace='CELERY')

# Auto-discover tasks.py in every installed app
app.autodiscover_tasks()


@app.task(bind=True, ignore_result=True)
def debug_task(self):
    print(f'Request: {self.request!r}')
