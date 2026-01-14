from django.db import models

class PrivacyPolicy(models.Model):
    title = models.CharField(max_length=100)
    document = models.FileField(upload_to='privacy_policy/')
    uploaded_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        verbose_name = 'Doc-Privacy Policy'
        verbose_name_plural = 'Doc-Privacy Policy'
    def __str__(self):
        return self.title
