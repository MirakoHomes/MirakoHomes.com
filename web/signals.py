from django.db import connection
from django.db.models import F
from django.dispatch import receiver
from django.db.models.signals import post_save, post_delete, post_migrate

from .models.blog import Blog, BlogReport
from .models.property.Property import PropertyReport
from .models.users.UserProfile import UserProfile, UserSubscription

REPORT_THRESHOLD = 2


def reset_sequence_for_table(table_name: str) -> None:
    """
    Reset the PostgreSQL sequence for a table's primary key to match the max ID.
    This prevents duplicate key constraint violations when new records are created.
    
    Args:
        table_name: The database table name (e.g., 'web_blog', 'web_userprofile')
    """
    with connection.cursor() as cursor:
        cursor.execute(f"""
            SELECT setval(
                pg_get_serial_sequence('{table_name}', 'id'),
                COALESCE((SELECT MAX(id) FROM {table_name}), 1),
                true
            );
        """)


@receiver(post_save, sender=BlogReport)
def handle_blog_report(sender, instance, created, **kwargs):
    if created:
        blog = instance.blog
        blog.report_count += 1
        if blog.report_count >= REPORT_THRESHOLD:
            blog.is_active = False
            blog.is_reported = True
        blog.save()

@receiver(post_save, sender=PropertyReport)
def handle_property_report(sender, instance, created, **kwargs):
    if created:
        property_obj = instance.property
        # Use an F expression for atomic incrementing
        property_obj.report_count = F('report_count') + 1
        property_obj.save()
        # Refresh the instance to get the updated value
        property_obj.refresh_from_db()
        
        if property_obj.report_count >= REPORT_THRESHOLD:
            property_obj.is_active = False
            property_obj.is_reported = True
            property_obj.save()


@receiver(post_delete, sender=Blog)
def reset_blog_sequence_on_delete(sender, instance, **kwargs):
    """
    Automatically reset the Blog table's primary key sequence after any blog deletion.
    This prevents duplicate key constraint violations when new blogs are created.
    """
    reset_sequence_for_table('web_blog')


@receiver(post_delete, sender=UserProfile)
def reset_userprofile_sequence_on_delete(sender, instance, **kwargs):
    """
    Automatically reset the UserProfile table's primary key sequence after any deletion.
    This prevents duplicate key constraint violations when new users are created.
    """
    reset_sequence_for_table('web_userprofile')


@receiver(post_delete, sender=UserSubscription)
def reset_usersubscription_sequence_on_delete(sender, instance, **kwargs):
    """
    Automatically reset the UserSubscription table's primary key sequence after any deletion.
    This prevents duplicate key constraint violations when new subscriptions are created.
    """
    reset_sequence_for_table('web_usersubscription')


@receiver(post_migrate)
def reset_all_sequences_on_migrate(sender, **kwargs):
    """
    Reset all primary key sequences after migrations to ensure they're in sync.
    This is a safety measure to prevent sequence issues after database operations.
    """
    # Only run for the 'web' app
    if sender.name == 'web':
        reset_sequence_for_table('web_blog')
        reset_sequence_for_table('web_userprofile')
        reset_sequence_for_table('web_usersubscription')
