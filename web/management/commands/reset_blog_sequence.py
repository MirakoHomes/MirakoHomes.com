from django.core.management.base import BaseCommand
from django.db import connection


class Command(BaseCommand):
    help = '''Reset the Blog table primary key sequence to avoid duplicate key errors.
    
    NOTE: Sequence resets are now handled automatically via Django signals (see web/signals.py).
    This command is provided for manual intervention if needed.'''


    def handle(self, *args, **options):
        with connection.cursor() as cursor:
            # Reset the sequence for the Blog table
            cursor.execute("""
                SELECT setval(
                    pg_get_serial_sequence('web_blog', 'id'),
                    COALESCE((SELECT MAX(id) FROM web_blog), 1),
                    true
                );
            """)
            
            result = cursor.fetchone()
            new_sequence_value = result[0] if result else None
            
        self.stdout.write(
            self.style.SUCCESS(
                f'Successfully reset Blog sequence. Next ID will be: {new_sequence_value + 1 if new_sequence_value else 1}'
            )
        )
