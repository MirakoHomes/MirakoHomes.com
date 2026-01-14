from django.db import models

class NewsletterSubscription(models.Model):
    email = models.EmailField(unique=True, help_text="Subscriber's email address.")
    subscribed_at = models.DateTimeField(auto_now_add=True, help_text="Timestamp when the user subscribed.")
    is_active = models.BooleanField(default=True, help_text="Is the subscription active?")

    def __str__(self):
        return self.email

    class Meta:
        verbose_name = 'Newsletter Subscription'
        verbose_name_plural = 'Newsletter Subscriptions'
