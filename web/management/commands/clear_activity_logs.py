# Place this file in: your_app/management/commands/clear_activity_logs.py
# Run with: python manage.py clear_activity_logs

from django.core.management.base import BaseCommand
from django.db import transaction
from web.models.ActivityLog import ActivityLog


class Command(BaseCommand):
    help = 'Clear all entries from the ActivityLog model'

    def add_arguments(self, parser):
        parser.add_argument(
            '--no-input',
            action='store_true',
            help='Skip confirmation prompt',
        )
        parser.add_argument(
            '--batch-size',
            type=int,
            default=1000,
            help='Number of records to delete per batch (default: 1000)',
        )

    def handle(self, *args, **options):
        total_count = ActivityLog.objects.count()
        
        if total_count == 0:
            self.stdout.write(self.style.WARNING('No activity logs found to delete.'))
            return

        self.stdout.write(self.style.WARNING(f'Found {total_count:,} activity log entries.'))

        # Confirm deletion unless --no-input flag is used
        if not options['no_input']:
            confirm = input('Are you sure you want to delete all activity logs? (yes/no): ')
            if confirm.lower() != 'yes':
                self.stdout.write(self.style.ERROR('Operation cancelled.'))
                return

        batch_size = options['batch_size']
        deleted_count = 0

        self.stdout.write(self.style.NOTICE(f'Deleting in batches of {batch_size}...'))

        try:
            with transaction.atomic():
                while True:
                    # Get IDs of records to delete in this batch
                    ids = list(ActivityLog.objects.values_list('id', flat=True)[:batch_size])
                    
                    if not ids:
                        break
                    
                    # Delete the batch
                    batch_deleted = ActivityLog.objects.filter(id__in=ids).delete()[0]
                    deleted_count += batch_deleted
                    
                    self.stdout.write(
                        self.style.SUCCESS(f'Deleted {deleted_count:,} / {total_count:,} records...'),
                        ending='\r'
                    )

            self.stdout.write('')  # New line after progress
            self.stdout.write(
                self.style.SUCCESS(f'Successfully deleted {deleted_count:,} activity log entries.')
            )

        except Exception as e:
            self.stdout.write(self.style.ERROR(f'Error occurred: {str(e)}'))
            raise