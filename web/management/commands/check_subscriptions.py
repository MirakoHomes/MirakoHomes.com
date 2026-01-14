# management/commands/check_subscriptions.py
from django.core.management.base import BaseCommand
from web.utils.utils import deactivate_expired_subscriptions

class Command(BaseCommand):
    help = 'Checks and deactivates expired subscriptions'

    def handle(self, *args, **options):
        deactivate_expired_subscriptions()
        self.stdout.write('Expired subscriptions processed.')