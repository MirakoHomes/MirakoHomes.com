from celery import shared_task
from web.utils.utils import deactivate_expired_subscriptions

@shared_task
def run_deactivate_expired_subscriptions():
    deactivate_expired_subscriptions()