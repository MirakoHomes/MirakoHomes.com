from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = '''Reset all primary key sequences to match current max IDs.
    
    This command resets the PostgreSQL sequences for UserProfile, UserSubscription, 
    and Blog tables to prevent duplicate key constraint violations when creating new records.
    
    Usage: python manage.py reset_all_sequences
    '''

    def handle(self, *args, **options):
        tables = [
            ('web_userprofile', 'UserProfile'),
            ('web_usersubscription', 'UserSubscription'),
            ('web_blog', 'Blog'),
        ]
        
        with connection.cursor() as cursor:
            for table_name, display_name in tables:
                try:
                    cursor.execute(f"""
                        SELECT setval(
                            pg_get_serial_sequence('{table_name}', 'id'),
                            COALESCE((SELECT MAX(id) FROM {table_name}), 1),
                            true
                        );
                    """)
                    
                    result = cursor.fetchone()
                    new_value = result[0] if result else None
                    
                    self.stdout.write(
                        self.style.SUCCESS(
                            f'✓ {display_name}: sequence reset to {new_value} (next ID: {new_value + 1 if new_value else 1})'
                        )
                    )
                except Exception as e:
                    self.stdout.write(
                        self.style.ERROR(
                            f'✗ {display_name}: failed to reset sequence - {e}'
                        )
                    )
        
        self.stdout.write('')
        self.stdout.write(self.style.SUCCESS('All sequences have been reset!'))
