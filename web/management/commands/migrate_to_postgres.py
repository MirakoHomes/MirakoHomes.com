# web/management/commands/migrate_to_postgres.py
"""
Custom Django management command to migrate data from SQLite to PostgreSQL
with real-time progress tracking and smart dependency resolution.

Usage:
    python manage.py migrate_to_postgres
    python manage.py migrate_to_postgres --dry-run
    python manage.py migrate_to_postgres --batch-size=500
    python manage.py migrate_to_postgres --retry-failed
"""

from django.core.management.base import BaseCommand
from django.apps import apps
from django.db import connections, transaction
from django.db.models import Count
import sys
import time


class Command(BaseCommand):
    help = 'Migrate data from SQLite (default) to PostgreSQL (pg) with progress tracking'

    def add_arguments(self, parser):
        parser.add_argument(
            '--source',
            type=str,
            default='default',
            help='Source database alias (default: "default")'
        )
        parser.add_argument(
            '--target',
            type=str,
            default='pg',
            help='Target database alias (default: "pg")'
        )
        parser.add_argument(
            '--batch-size',
            type=int,
            default=1000,
            help='Number of records to process in each batch (default: 1000)'
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be migrated without actually migrating'
        )
        parser.add_argument(
            '--exclude-apps',
            type=str,
            default='contenttypes,sessions,admin',
            help='Comma-separated list of apps to exclude (default: contenttypes,sessions,admin)'
        )
        parser.add_argument(
            '--retry-failed',
            action='store_true',
            help='Only migrate previously failed models'
        )
        parser.add_argument(
            '--skip-truncate',
            action='store_true',
            help='Skip truncating existing data (append mode)'
        )

    def get_model_dependencies(self, model):
        """Get all foreign key dependencies for a model"""
        deps = set()
        for field in model._meta.get_fields():
            if field.many_to_one and field.related_model:
                # Avoid self-references
                if field.related_model != model:
                    deps.add(field.related_model)
        return deps

    def topological_sort_models(self, models):
        """Sort models by dependency order to avoid FK constraint issues"""
        model_list = list(models)
        sorted_models = []
        visited = set()
        
        def visit(model):
            if model in visited:
                return
            visited.add(model)
            
            # Visit dependencies first
            for dep in self.get_model_dependencies(model):
                if dep in model_list:
                    visit(dep)
            
            sorted_models.append(model)
        
        for model in model_list:
            visit(model)
        
        return sorted_models

    def handle(self, *args, **options):
        source_db = options['source']
        target_db = options['target']
        batch_size = options['batch_size']
        dry_run = options['dry_run']
        retry_failed = options['retry_failed']
        skip_truncate = options['skip_truncate']
        exclude_apps = [app.strip() for app in options['exclude_apps'].split(',')]

        self.stdout.write(self.style.SUCCESS('\n' + '='*70))
        self.stdout.write(self.style.SUCCESS('  DATABASE MIGRATION: SQLite → PostgreSQL'))
        self.stdout.write(self.style.SUCCESS('='*70 + '\n'))

        if dry_run:
            self.stdout.write(self.style.WARNING('🔍 DRY RUN MODE - No data will be modified\n'))

        # Test database connections
        self.stdout.write('📡 Testing database connections...')
        try:
            with connections[source_db].cursor() as cursor:
                cursor.execute("SELECT 1")
            self.stdout.write(self.style.SUCCESS(f'  ✓ Source database "{source_db}" connected'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'  ✗ Source database error: {e}'))
            return

        try:
            with connections[target_db].cursor() as cursor:
                cursor.execute("SELECT 1")
            self.stdout.write(self.style.SUCCESS(f'  ✓ Target database "{target_db}" connected\n'))
        except Exception as e:
            self.stdout.write(self.style.ERROR(f'  ✗ Target database error: {e}'))
            return

        # Failed models from previous run
        failed_model_names = {
            'web.activitylog',
            'web.blog', 
            'web.blogcomment',
            'web.bloggallery',
            'web.blogview',
            'web.paymenthistory',
            'web.propertyvideo',
            'web.propertygallery'
        }

        # Get all models to migrate
        all_models = apps.get_models()
        models_to_migrate = []

        # Filter out excluded apps and models
        for model in all_models:
            app_label = model._meta.app_label
            model_name = model._meta.model_name
            full_name = f'{app_label}.{model_name}'
            
            # Skip excluded apps
            if app_label in exclude_apps:
                continue
            
            # Skip auth.Permission (causes issues)
            if app_label == 'auth' and model_name == 'permission':
                continue
            
            # If retry mode, only include failed models
            if retry_failed and full_name not in failed_model_names:
                continue
            
            # Check if model has data in source
            count = model.objects.using(source_db).count()
            if count > 0:
                models_to_migrate.append((model, count))

        if not models_to_migrate:
            self.stdout.write(self.style.WARNING('⚠️  No data found to migrate!'))
            return

        # Sort models by dependencies
        self.stdout.write('🔄 Analyzing model dependencies...')
        models_only = [m for m, c in models_to_migrate]
        sorted_models = self.topological_sort_models(models_only)
        
        # Rebuild list with counts in dependency order
        count_map = {m: c for m, c in models_to_migrate}
        models_to_migrate = [(m, count_map[m]) for m in sorted_models if m in count_map]
        self.stdout.write(self.style.SUCCESS('  ✓ Models sorted by dependency order\n'))

        # Show migration plan
        self.stdout.write(self.style.SUCCESS(f'📋 Migration Plan ({len(models_to_migrate)} models):\n'))
        total_records = 0
        for model, count in models_to_migrate:
            app_label = model._meta.app_label
            model_name = model._meta.model_name
            self.stdout.write(f'  • {app_label}.{model_name}: {count:,} records')
            total_records += count

        self.stdout.write(self.style.SUCCESS(f'\n📊 Total records to migrate: {total_records:,}\n'))

        if dry_run:
            self.stdout.write(self.style.WARNING('Dry run complete. Use without --dry-run to perform actual migration.\n'))
            return

        # Confirm before proceeding
        if not retry_failed:
            confirm = input('⚠️  This will OVERWRITE data in the target database. Continue? (yes/no): ')
            if confirm.lower() != 'yes':
                self.stdout.write(self.style.WARNING('Migration cancelled.\n'))
                return
        else:
            self.stdout.write(self.style.WARNING('🔁 RETRY MODE: Migrating previously failed models\n'))

        # Temporarily disable foreign key checks (helps with circular dependencies)
        self.stdout.write('⚙️  Disabling foreign key checks temporarily...')
        with connections[target_db].cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL DEFERRED;')
        self.stdout.write(self.style.SUCCESS('  ✓ Constraints deferred\n'))

        # Start migration
        self.stdout.write(self.style.SUCCESS('🚀 Starting migration...\n'))
        start_time = time.time()
        migrated_count = 0
        failed_models = []

        for idx, (model, total_count) in enumerate(models_to_migrate, 1):
            app_label = model._meta.app_label
            model_name = model._meta.model_name
            full_name = f'{app_label}.{model_name}'

            self.stdout.write(f'[{idx}/{len(models_to_migrate)}] Migrating {full_name}...')

            try:
                # Clear existing data in target (unless skip_truncate)
                if not skip_truncate:
                    model.objects.using(target_db).all().delete()

                # Migrate in batches with progress bar
                offset = 0
                batch_num = 0
                failed_records = []

                while offset < total_count:
                    batch_num += 1
                    objects = list(model.objects.using(source_db).all()[offset:offset + batch_size])
                    
                    if objects:
                        # Try bulk create, fall back to individual inserts on failure
                        try:
                            with transaction.atomic(using=target_db):
                                model.objects.using(target_db).bulk_create(
                                    objects,
                                    ignore_conflicts=False
                                )
                        except Exception as bulk_error:
                            # Fallback: insert one by one to find problematic records
                            for obj in objects:
                                try:
                                    obj.pk = None  # Reset primary key
                                    obj.save(using=target_db)
                                except Exception as e:
                                    failed_records.append((obj, str(e)))
                    
                    offset += len(objects)
                    migrated_count += len(objects) - len(failed_records)
                    
                    # Progress bar
                    progress = min(offset, total_count)
                    percentage = (progress / total_count) * 100
                    bar_length = 40
                    filled = int(bar_length * progress / total_count)
                    bar = '█' * filled + '░' * (bar_length - filled)
                    
                    sys.stdout.write(f'\r  {bar} {percentage:.1f}% ({progress:,}/{total_count:,})')
                    sys.stdout.flush()

                # Final count verification
                target_count = model.objects.using(target_db).count()
                
                if target_count == total_count:
                    self.stdout.write(self.style.SUCCESS(f'\n  ✓ Success: {total_count:,} records migrated\n'))
                elif failed_records:
                    self.stdout.write(self.style.WARNING(
                        f'\n  ⚠️  Partial: {target_count:,}/{total_count:,} records ({len(failed_records)} failed)\n'
                    ))
                    # Show first few errors
                    for obj, error in failed_records[:3]:
                        self.stdout.write(f'     Error sample: {error[:100]}...')
                else:
                    self.stdout.write(self.style.WARNING(
                        f'\n  ⚠️  Warning: Expected {total_count:,} but got {target_count:,} records\n'
                    ))

            except Exception as e:
                self.stdout.write(self.style.ERROR(f'\n  ✗ Failed: {str(e)[:200]}\n'))
                failed_models.append((full_name, str(e)))

        # Re-enable foreign key checks
        with connections[target_db].cursor() as cursor:
            cursor.execute('SET CONSTRAINTS ALL IMMEDIATE;')

        # Summary
        elapsed = time.time() - start_time
        self.stdout.write(self.style.SUCCESS('\n' + '='*70))
        self.stdout.write(self.style.SUCCESS('  MIGRATION COMPLETE'))
        self.stdout.write(self.style.SUCCESS('='*70))
        self.stdout.write(f'\n📊 Statistics:')
        self.stdout.write(f'  • Total records migrated: {migrated_count:,}')
        self.stdout.write(f'  • Models migrated: {len(models_to_migrate) - len(failed_models)}/{len(models_to_migrate)}')
        self.stdout.write(f'  • Time elapsed: {elapsed:.2f} seconds')
        if elapsed > 0:
            self.stdout.write(f'  • Speed: {migrated_count/elapsed:.0f} records/second\n')

        if failed_models:
            self.stdout.write(self.style.ERROR(f'⚠️  Failed models ({len(failed_models)}):'))
            for model_name, error in failed_models:
                self.stdout.write(self.style.ERROR(f'  • {model_name}: {error[:150]}'))
            self.stdout.write(self.style.WARNING('\n💡 To retry failed models, run:'))
            self.stdout.write(self.style.WARNING('   python manage.py migrate_to_postgres --retry-failed\n'))
        else:
            self.stdout.write(self.style.SUCCESS('✅ All models migrated successfully!\n'))