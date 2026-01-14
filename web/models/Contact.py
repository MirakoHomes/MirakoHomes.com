from django.db import models



class Contact(models.Model):
    full_name = models.CharField(max_length=255, help_text="Enter the full name of the person.")
    phone_number = models.CharField(max_length=20, help_text="Enter the contact phone number.")
    email = models.EmailField(help_text="Enter the email address of the person.")
    message = models.TextField(help_text="Enter the message from the person.")
    is_read = models.BooleanField(default=False, help_text="Indicate whether the message has been read.")
    created_at = models.DateTimeField(auto_now_add=True, help_text="Date when the person contacted.")
    updated_at = models.DateTimeField(auto_now=True, help_text="Date when the message was last updated.")

    def __str__(self):
        return f"{self.full_name} ({self.phone_number}) - Contacted on {self.created_at.strftime('%Y-%m-%d')}"

