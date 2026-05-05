from celery import Celery
from celery.schedules import crontab

app = Celery('web')
app.conf.beat_schedule = {
    'deactivate-expired-subscriptions': {
        'task': 'web.tasks.run_deactivate_expired_subscriptions',
        'schedule': crontab(hour=0, minute=0),  # Run daily at midnight
    },
}