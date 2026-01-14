from django.db import models

class WebData(models.Model):
    title = models.CharField(max_length=150, help_text="Organization name")
    name = models.CharField(max_length=150, help_text="Organization name", default="Mirako Homes")
    logo = models.ImageField(upload_to='logos/', help_text="Upload the website logo.", blank=True, null=True)
    logoD = models.ImageField(upload_to='logos/', help_text="Upload the website logo Dark.", blank=True, null=True)
    favicon = models.ImageField(upload_to='favicons/', help_text="Upload the website favicon.", blank=True, null=True)
    about_description = models.TextField(help_text="About description of the organization.", blank=True, null=True, default="Mirako Homes desription")
    
    phone_inquiries = models.CharField(max_length=20, help_text="Phone number for inquiries.", blank=True, null=True)
    phone_careers = models.CharField(max_length=20, help_text="Phone number for career-related inquiries.", blank=True, null=True)
    phone_support = models.CharField(max_length=20, help_text="Phone number for support.", blank=True, null=True)
    
    email_inquiries = models.EmailField(help_text="Email address for inquiries.", blank=True, null=True)
    email_careers = models.EmailField(help_text="Email address for career-related inquiries.", blank=True, null=True)
    email_support = models.EmailField(help_text="Email address for support.", blank=True, null=True)
    
    address = models.TextField(help_text="Enter the physical address of the company.", blank=True, null=True)
    about_us = models.TextField(help_text="Enter details about the company.", blank=True, null=True)
    tagline = models.CharField(max_length=255, default="Welcome to Mirako Homes where you get Find Better Homes to live, work and thrive!", help_text="Enter the company tagline.", blank=True, null=True)

    facebook_link = models.CharField(max_length=255, null=True, blank=True, help_text="Link to Facebook")
    twitter_link = models.CharField(max_length=255, null=True, blank=True, help_text="Link to Twitter")
    instagram_link = models.CharField(max_length=255, null=True, blank=True, help_text="Link to Instagram")
    linkedin_link = models.CharField(max_length=255, null=True, blank=True, help_text="Link to LinkedIn")
    youtube_link = models.CharField(max_length=255, null=True, blank=True, help_text="Link to Youtube")
    tiktok_link = models.CharField(max_length=255, null=True, blank=True, help_text="Link to TikTok")
    website_link = models.CharField(max_length=255, null=True, blank=True, help_text="Link to website")
    
    maintenance_mode = models.BooleanField(default=False, help_text="Enable maintenance mode")
    
    # Email Configuration
    email_host = models.CharField(max_length=255, help_text="SMTP host for sending emails", default="smtp.gmail.com")
    email_port = models.PositiveIntegerField(help_text="SMTP port (e.g., 587 for TLS, 465 for SSL)",default="587")
    email_host_user = models.EmailField(help_text="Email address to use as the sender",default="georgemiriendichu@gmail.com")
    email_host_password = models.CharField(max_length=255, help_text="Password for the SMTP server",default="ssggebrblqgfkrmz")
    email_use_tls = models.BooleanField(default=True, help_text="Use TLS for email?")
    email_use_ssl = models.BooleanField(default=False, help_text="Use SSL for email? (if True, overrides TLS)")
    def __str__(self):
        return "WebData"

