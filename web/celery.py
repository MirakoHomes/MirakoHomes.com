import os
from celery import Celery
from celery.schedules import crontab

# Set default Django settings module
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'website.settings')

app = Celery('web')

# Load config from Django settings
app.config_from_object('django.conf:settings', namespace='CELERY')

# Auto-discover tasks in all installed apps
app.autodiscover_tasks()

app.conf.beat_schedule = {
    'deactivate-expired-subscriptions': {
        'task': 'web.tasks.run_deactivate_expired_subscriptions',
        'schedule': crontab(hour=0, minute=0),  # Run daily at midnight
    },
}