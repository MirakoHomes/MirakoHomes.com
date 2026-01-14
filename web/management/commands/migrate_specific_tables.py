# web/management/commands/migrate_specific_tables.py
"""
Migrate specific tables that failed due to varchar length or duplicate issues.

Usage:
    python manage.py migrate_specific_tables activitylog bloggallery propertyvideo propertygallery
"""

from django.core.management.base import BaseCommand
from django.apps import apps
from django.db import connections, transaction
import sys


class Command(BaseCommand):
    help = 'Migrate specific tables with smart handling of duplicates and field issues'

    def add_arguments(self, parser):
        parser.add_argument(
            'tables',
            nargs='+',
            type=str,
            help='Table names to migrate (e.g., activitylog bloggallery)'
        )
        parser.add_argument(
            '--source',
            type=str,
            default='default',
            help='Source database'
        )
        parser.add_argument(
            '--target',
            type=str,
            default='pg',
            help='Target database'
        )
        parser.add_argument(
            '--batch-size',
            type=int,
            default=5000,
            help='Batch size'
        )
        parser.add_argument(
            '--app',
            type=str,
            default='web',
            help='Django app name (default: web)'
        )

    def handle(self, *args, **options):
        source_db = options['source']
        target_db = options['target']
        batch_size = options['batch_size']
        app_name = options['app']
        table_names = options['tables']

        self.stdout.write(self.style.SUCCESS('\n' + '='*70))
        self.stdout.write(self.style.SUCCESS('  TARGETED TABLE MIGRATION'))
        self.stdout.write(self.style.SUCCESS('='*70 + '\n'))

        # Get models
        models_to_migrate = []
        for table_name in table_names:
            try:
                model = apps.get_model(app_name, table_name)
                count = model.objects.using(source_db).count()
                models_to_migrate.append((model, count))
                self.stdout.write(f'✓ Found {app_name}.{table_name}: {count:,} records')
            except LookupError:
                self.stdout.write(self.style.ERROR(f'✗ Model {app_name}.{table_name} not found'))
                return

        self.stdout.write('')
        confirm = input('Clear existing data and migrate? (yes/no): ')
        if confirm.lower() != 'yes':
            self.stdout.write('Cancelled.')
            return

        # Migrate each table
        for model, total_count in models_to_migrate:
            model_name = model._meta.model_name
            self.stdout.write(f'\n🚀 Migrating {model_name}...')

            # Clear existing
            deleted = model.objects.using(target_db).all().delete()
            self.stdout.write(f'  Cleared {deleted[0]:,} existing records')

            # Get all field names and max lengths
            varchar_fields = {}
            for field in model._meta.fields:
                if hasattr(field, 'max_length') and field.max_length:
                    varchar_fields[field.name] = field.max_length

            # Migrate in batches
            offset = 0
            migrated = 0
            skipped = 0
            errors = []

            while offset < total_count:
                objects = list(model.objects.using(source_db).all()[offset:offset + batch_size])
                
                # Process each object
                batch_to_insert = []
                for obj in objects:
                    # Reset PK to let DB assign new one
                    obj.pk = None
                    
                    # Truncate varchar fields if too long
                    truncated = False
                    for field_name, max_length in varchar_fields.items():
                        value = getattr(obj, field_name, None)
                        if value and isinstance(value, str) and len(value) > max_length:
                            setattr(obj, field_name, value[:max_length])
                            truncated = True
                    
                    batch_to_insert.append(obj)
                    if truncated:
                        skipped += 1

                # Bulk insert
                try:
                    with transaction.atomic(using=target_db):
                        model.objects.using(target_db).bulk_create(
                            batch_to_insert,
                            ignore_conflicts=True  # Skip duplicates
                        )
                    migrated += len(batch_to_insert)
                except Exception as e:
                    # Fallback: one by one
                    for obj in batch_to_insert:
                        try:
                            obj.save(using=target_db)
                            migrated += 1
                        except Exception as err:
                            errors.append(str(err)[:100])

                offset += len(objects)
                
                # Progress bar
                progress = min(offset, total_count)
                percentage = (progress / total_count) * 100
                bar_length = 40
                filled = int(bar_length * progress / total_count)
                bar = '█' * filled + '░' * (bar_length - filled)
                
                sys.stdout.write(f'\r  {bar} {percentage:.1f}% ({progress:,}/{total_count:,})')
                sys.stdout.flush()

            # Final verification
            final_count = model.objects.using(target_db).count()
            self.stdout.write(f'\n  ✓ Migrated: {final_count:,} records')
            if skipped:
                self.stdout.write(f'  ⚠️  Truncated: {skipped:,} records (varchar too long)')
            if errors:
                self.stdout.write(f'  ⚠️  Errors: {len(errors)} records')
                for err in errors[:3]:
                    self.stdout.write(f'     {err}')

        self.stdout.write(self.style.SUCCESS('\n✅ Migration complete!\n'))