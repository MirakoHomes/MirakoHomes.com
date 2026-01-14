import uuid
from django.db import models
from django.db.models import Sum
from django.utils import timezone
from django.utils.text import slugify
from django.utils.timezone import now
from django.contrib.auth.models import User
from django_ckeditor_5.fields import CKEditor5Field
from django.core.exceptions import ValidationError



class Blog(models.Model):
    owner = models.ForeignKey("UserProfile", on_delete=models.CASCADE, default=1, related_name='blog_owner')
    title = models.CharField(max_length=200)
    details = CKEditor5Field('Blog Details', config_name='extends', blank=True, null=True, help_text="Blog Details.")
    views_count = models.PositiveIntegerField(default=0)
    cover_image = models.ImageField(upload_to='blog_covers/', null=True, blank=True)
    gallery_images = models.ManyToManyField('BlogGallery', blank=True, related_name="blogs", help_text="Gallery of images for the blog.")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_reported = models.BooleanField(default=False)
    is_active = models.BooleanField(default=False)
    report_count = models.PositiveIntegerField(default=0)
    slug = models.SlugField(unique=True, blank=True, max_length=200)
    meta_title = models.CharField(max_length=200, blank=True, null=True, help_text="SEO meta title")
    meta_description = models.TextField(blank=True, null=True, help_text="SEO meta description")
    meta_keywords = models.CharField(max_length=500, blank=True, null=True, help_text="SEO meta keywords, comma-separated")

    def save(self, *args, **kwargs):
        if not self.slug:
            # Generate a base slug from the title
            base_slug = slugify(self.title)
            slug = base_slug
            counter = 1
            # Check if the slug already exists and append a counter if necessary
            while Blog.objects.filter(slug=slug).exists():
                slug = f"{base_slug}-{counter}"
                counter += 1

            self.slug = slug

        super(Blog, self).save(*args, **kwargs)


    def __str__(self):
        return self.title

class BlogComment(models.Model):
    blog = models.ForeignKey(Blog, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey("UserProfile", on_delete=models.CASCADE)
    comment = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        super(BlogComment, self).save(*args, **kwargs)

    def __str__(self):
        return f"Comment by {self.user.user.first_name} {self.user.user.first_name} on {self.blog.title}"

class BlogGallery(models.Model):
    image = models.ImageField(upload_to='blog_images/')
    slug = models.SlugField(unique=True, editable=False)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(f"blog-gallery-image-{self.image.name}-{uuid.uuid4().hex[:8]}")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Image: {self.image.name}"
    
    
class BlogView(models.Model):
    blog = models.ForeignKey('Blog', on_delete=models.CASCADE, related_name='blog_views')
    ip_address = models.GenericIPAddressField()
    user_agent = models.TextField(null=True, blank=True)
    viewed_at = models.DateTimeField(default=now)

    class Meta:
        unique_together = ('blog', 'ip_address') 
        indexes = [
            models.Index(fields=['blog', 'ip_address']),
        ]
        
class BlogReport(models.Model):
    reporter = models.ForeignKey('UserProfile', on_delete=models.CASCADE, related_name='blog_reports')
    blog = models.ForeignKey(Blog, on_delete=models.CASCADE, related_name='reports')
    reason = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('reporter', 'blog') 

    def __str__(self):
        return f"{self.reporter} reported {self.blog}"
    
    
    
class PaymentHistory(models.Model):
    STATUS_CHOICES = (('pending', 'Pending Confirmation'),('confirmed', 'Confirmed'),)
    PAYMENT_METHOD_CHOICES = (('M-Pesa', 'M-Pesa'),('PayPal', 'PayPal'),('Bank Transfer', 'Bank Transfer'),)
    writer = models.ForeignKey('UserProfile',on_delete=models.CASCADE,related_name='payments',help_text="The blog writer receiving the payment.")
    amount = models.PositiveIntegerField(help_text="Amount paid in KES.")
    payment_date = models.DateField(default=timezone.now)
    payment_reference = models.CharField(max_length=100, unique=True)
    payment_support_document = models.FileField(upload_to='payment_docs/')
    payment_status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES)
    payment_made_by = models.ForeignKey(User,on_delete=models.SET_NULL,null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    is_confirmed = models.BooleanField(default=False)
    # is_sent = models.BooleanField(default=False)

    def clean(self):
        super().clean()
        current_earnings = self.writer.calculate_blog_earnings()
        confirmed_payments = self.writer.payments.filter(is_confirmed=True)
        
        if self.pk:
            confirmed_payments = confirmed_payments.exclude(pk=self.pk)
        
        total_confirmed = confirmed_payments.aggregate(total=Sum('amount'))['total'] or 0
        proposed_total = total_confirmed + self.amount
        
        if proposed_total > current_earnings:
            available = current_earnings - total_confirmed
            raise ValidationError({'amount': f"Amount exceeds available earnings (KES {available})."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
        
        