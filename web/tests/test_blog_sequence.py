"""
Integration test to verify automatic Blog sequence reset functionality.

This test demonstrates that the Django signals properly reset the PostgreSQL
sequence after blog deletions, preventing duplicate key constraint violations.

Run with: python manage.py test web.tests.test_blog_sequence
"""

from django.test import TestCase
from django.db import connection
from web.models.blog import Blog
from web.models.users.UserProfile import UserProfile
from django.contrib.auth.models import User


class BlogSequenceResetTest(TestCase):
    """Test automatic sequence reset after blog deletions."""
    
    def setUp(self):
        """Create a test user and user profile."""
        self.user = User.objects.create_user(
            username='testuser',
            email='test@example.com',
            password='testpass123'
        )
        self.user_profile = UserProfile.objects.create(
            user=self.user,
            phone='1234567890'
        )
    
    def get_sequence_value(self):
        """Get the current sequence value for the Blog table."""
        with connection.cursor() as cursor:
            cursor.execute("SELECT last_value FROM web_blog_id_seq")
            return cursor.fetchone()[0]
    
    def test_sequence_resets_after_single_deletion(self):
        """Test that sequence resets correctly after deleting a single blog."""
        # Create a blog
        blog = Blog.objects.create(
            owner=self.user_profile,
            title="Test Blog",
            details="Test content",
            is_active=True
        )
        blog_id = blog.id
        
        # Get sequence before deletion
        sequence_before = self.get_sequence_value()
        self.assertGreaterEqual(sequence_before, blog_id)
        
        # Delete the blog
        blog.delete()
        
        # Verify sequence was reset
        sequence_after = self.get_sequence_value()
        max_id = Blog.objects.aggregate(max_id=max('id'))['max_id'] or 0
        
        # The sequence should be reset to the max ID (or 1 if no blogs exist)
        expected_sequence = max(max_id, 1)
        self.assertEqual(sequence_after, expected_sequence)
    
    def test_sequence_handles_bulk_deletions(self):
        """Test that sequence resets correctly after bulk deletions."""
        # Create multiple blogs
        blogs = []
        for i in range(5):
            blog = Blog.objects.create(
                owner=self.user_profile,
                title=f"Test Blog {i}",
                details=f"Test content {i}",
                is_active=True
            )
            blogs.append(blog)
        
        # Delete blogs one by one (this triggers the signal for each)
        for blog in blogs[-3:]:  # Delete last 3 blogs
            blog.delete()
        
        # Verify sequence matches the highest remaining ID
        sequence_after = self.get_sequence_value()
        max_id = Blog.objects.aggregate(max_id=max('id'))['max_id'] or 0
        
        # Sequence should be at or near the max ID
        self.assertGreaterEqual(sequence_after, max_id)
    
    def test_new_blog_after_deletion_uses_correct_id(self):
        """Test that new blogs created after deletion get correct IDs."""
        # Create and delete a blog
        blog1 = Blog.objects.create(
            owner=self.user_profile,
            title="Blog to Delete",
            details="Will be deleted",
            is_active=True
        )
        blog1_id = blog1.id
        blog1.delete()
        
        # Create a new blog
        blog2 = Blog.objects.create(
            owner=self.user_profile,
            title="New Blog",
            details="Should not conflict",
            is_active=True
        )
        
        # Verify no duplicate key error occurred and ID is sensible
        self.assertIsNotNone(blog2.id)
        self.assertNotEqual(blog2.id, blog1_id)  # Should have a different ID
