"""
Celery application bootstrap for HireAgle.

Start the worker:
  Windows (dev):  celery -A recruitmentassistant worker --pool=solo --loglevel=info
  Linux (prod):   celery -A recruitmentassistant worker --loglevel=info --concurrency=8

Monitor with Flower:
  celery -A recruitmentassistant flower --port=5555
  Then open: http://localhost:5555
"""

import os
from celery import Celery

# Tell Celery which Django settings module to use
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'recruitmentassistant.settings')

app = Celery('hireagle')

# Pull all CELERY_* settings from Django settings
app.config_from_object('django.conf:settings', namespace='CELERY')

# Auto-discover tasks.py in every installed app
app.autodiscover_tasks()


@app.task(bind=True, ignore_result=True)
def debug_task(self):
    """Utility task to verify Celery is connected and working."""
    print(f'Request: {self.request!r}')
