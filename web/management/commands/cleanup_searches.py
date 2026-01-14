from django.core.management.base import BaseCommand
from ...models.property.Property import SearchQuery

class Command(BaseCommand):
    help = 'Clean up old search queries (older than 6 months)'

    def handle(self, *args, **options):
        deleted = SearchQuery.cleanup_old_queries(days=180)
        self.stdout.write(
            self.style.SUCCESS(f'Successfully deleted {deleted} old search queries')
        )