from django.db import models

class TermsAndConditions(models.Model):
    title = models.CharField(max_length=100)
    document = models.FileField(upload_to='terms_and_conditions/')
    uploaded_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = 'Doc-Terms and Conditions'
        verbose_name_plural = 'Doc-Terms and Conditions'
    def __str__(self):
        return self.title
