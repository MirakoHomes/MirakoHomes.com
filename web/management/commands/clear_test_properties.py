"""
Django management command to safely delete ALL properties and reset the sequence.
This command will:
1. List ALL properties in the database
2. Show related objects that will be cascade deleted
3. Delete ALL properties (with --execute flag)
4. Reset the PostgreSQL sequence to start at 1
"""
from django.core.management.base import BaseCommand
from django.db import connection
from web.models.property.Property import Property, PropertyReport, PropertyAccessPayment


class Command(BaseCommand):
    help = 'Delete ALL properties from the database and reset the primary key sequence to 1'

    def add_arguments(self, parser):
        parser.add_argument(
            '--execute',
            action='store_true',
            help='Actually execute the deletion. Without this flag, it will only show what would be deleted.',
        )

    def handle(self, *args, **options):
        execute = options['execute']
        
        self.stdout.write(self.style.WARNING('=' * 80))
        self.stdout.write(self.style.WARNING('DELETE ALL PROPERTIES - SEQUENCE RESET'))
        self.stdout.write(self.style.WARNING('=' * 80))
        
        # Get ALL properties
        test_properties = Property.objects.all().order_by('id')
        
        if not test_properties.exists():
            self.stdout.write(self.style.SUCCESS('\nNo properties found in the database.'))
            self.stdout.write(self.style.SUCCESS('Database is already empty. Sequence will be reset to 1.'))
            
            # Reset sequence even if database is empty
            with connection.cursor() as cursor:
                table_name = Property._meta.db_table
                sequence_name = f'{table_name}_id_seq'
                cursor.execute(f"ALTER SEQUENCE {sequence_name} RESTART WITH 1;")
            
            self.stdout.write(self.style.SUCCESS('✓ Sequence reset to 1.\n'))
            return
        
        self.stdout.write(f'\n{self.style.WARNING("Found the following properties to delete:")}\n')
        
        # Display properties and their related objects
        for prop in test_properties:
            self.stdout.write(f'\n  Property ID: {prop.id}')
            self.stdout.write(f'  Name: {prop.property_name}')
            self.stdout.write(f'  Type: {prop.property_type}')
            self.stdout.write(f'  Status: {prop.property_status}')
            self.stdout.write(f'  Owner: {prop.owner}')
            self.stdout.write(f'  Created: {prop.created_at}')
            
            # Check for related objects that will be cascade deleted
            reports_count = PropertyReport.objects.filter(property=prop).count()
            access_payments_count = PropertyAccessPayment.objects.filter(property=prop).count()
            
            if reports_count > 0:
                self.stdout.write(f'    - {reports_count} PropertyReport(s) will be deleted')
            if access_payments_count > 0:
                self.stdout.write(f'    - {access_payments_count} PropertyAccessPayment(s) will be deleted')
            
            self.stdout.write('  ' + '-' * 70)
        
        total_count = test_properties.count()
        self.stdout.write(f'\n{self.style.WARNING(f"Total properties to delete: {total_count}")}')
        
        if not execute:
            self.stdout.write(f'\n{self.style.NOTICE("DRY RUN MODE - Nothing will be deleted.")}')
            self.stdout.write(f'{self.style.NOTICE("To actually delete these properties, run:")}')
            self.stdout.write(f'{self.style.NOTICE("python manage.py clear_test_properties --execute")}\n')
            return
        
        # Execute the deletion
        self.stdout.write(f'\n{self.style.ERROR("EXECUTING DELETION...")}')
        
        deleted_counts = {}
        for prop in test_properties:
            prop_id = prop.id
            prop_name = prop.property_name
            prop.delete()
            deleted_counts[prop_id] = prop_name
            self.stdout.write(f'  ✓ Deleted property {prop_id}: {prop_name}')
        
        self.stdout.write(f'\n{self.style.SUCCESS(f"Successfully deleted {len(deleted_counts)} properties.")}')
        
        # Reset the sequence to 1 (database should now be empty)
        self.stdout.write(f'\n{self.style.WARNING("Resetting PostgreSQL sequence to 1...")}')
        
        with connection.cursor() as cursor:
            # Get the table name for the Property model
            table_name = Property._meta.db_table
            sequence_name = f'{table_name}_id_seq'
            
            # Reset the sequence
            cursor.execute(f"ALTER SEQUENCE {sequence_name} RESTART WITH 1;")
            
        self.stdout.write(f'{self.style.SUCCESS("✓ Sequence reset successfully. Next property ID will be 1.")}')
        
        self.stdout.write(f'\n{self.style.SUCCESS("=" * 80)}')
        self.stdout.write(f'{self.style.SUCCESS("OPERATION COMPLETED SUCCESSFULLY")}')
        self.stdout.write(f'{self.style.SUCCESS("=" * 80)}\n')
