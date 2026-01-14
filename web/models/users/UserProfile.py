import math
import uuid
import random
import string
from django.db import models
from datetime import timedelta
from django.db.models import Sum
from django.utils import timezone
from django.utils.text import slugify
from django.db.models import Avg, Count
from django.contrib.auth.models import User
from dateutil.relativedelta import relativedelta

from ..property.Property import PropertyAccessPayment


def generate_verification_token():
    return str(uuid.uuid4().hex[:20])

class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    profile_picture = models.ImageField(upload_to='profile_pictures/', blank=True, null=True)
    phone = models.CharField(max_length=20, unique=True)
    saved_properties = models.ManyToManyField('Property', related_name='saved_by_users', blank=True)
    bio = models.TextField(blank=True, null=True)
    
    verification_token = models.CharField(max_length=999, default=generate_verification_token, blank=True, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    # Unique Identifier for Property Owners
    business_name = models.CharField(max_length=999, unique=True, blank=True, null=True,help_text="Business Registration Number (for property owners)")
    national_id_number = models.CharField(max_length=999, unique=True, blank=True, null=True,help_text="National ID or Passport Number")
    national_id_image = models.FileField(upload_to='property_owners_national_ids/', null=True, blank=True)
    billing_address = models.CharField(max_length=999, blank=True, null=True, default="00241 my home test address ")
    
    is_active = models.BooleanField(default=False)
    is_verified = models.BooleanField(default=False)
    
    is_approved = models.BooleanField(default=False)
    
    is_writer = models.BooleanField(default=False, help_text="Is a blog writer!")
    is_manager = models.BooleanField(default=False, help_text="Is a site manager!")
    is_unknown = models.BooleanField(default=False, help_text="Is not a site manager, or a blog writer, or property owner or property seeker!")
    is_property_owner = models.BooleanField(default=False, help_text="Is a property owner - Listing properties!")
    is_property_seeker = models.BooleanField(default=False, help_text="Is a property seeker - Looking for properties!")

    slug = models.SlugField(unique=True, editable=False)
    
    def has_active_subscription(self):
        """Any active (date-valid) subscription."""
        now = timezone.now()
        return self.subscription.filter(
            is_active=True,
            start_date__lte=now,
            end_date__gte=now,
        ).exists()

    def get_active_subscription(self):
        """Return the current active subscription, if any."""
        now = timezone.now()
        return self.subscription.filter(
            is_active=True, start_date__lte=now, end_date__gte=now
        ).order_by('-start_date').first()

    def has_paid_subscription(self):
        """Active subscription that is not 'free'."""
        now = timezone.now()
        return self.subscription.filter(
            is_active=True,
            start_date__lte=now,
            end_date__gte=now,
        ).exclude(
            subscription_package__name__iexact='free'
        ).exists()

    def is_premium_user(self):
        """Active subscription that is specifically 'premium'."""
        now = timezone.now()
        return self.subscription.filter(
            is_active=True,
            start_date__lte=now,
            end_date__gte=now,
            subscription_package__name__iexact='premium',
        ).exists()

    def has_paid_for_property(self, property_instance):
        try:
            return PropertyAccessPayment.objects.filter(
                user=self, property=property_instance, is_paid=True
            ).exists()
        except Exception:
            # Table doesn't exist yet or other database error
            return False


    def can_view_property_details(self, property_instance):
        """
        Managers: always
        Property owners: only if premium
        Seekers / Writers: only if they've paid for that specific property
        """
        if self.is_manager:
            return True

        if self.is_property_owner and self.is_premium_user():
            return True

        if self.is_property_seeker or self.is_writer:
            return self.has_paid_for_property(property_instance)

        return False
    
    def save(self, *args, **kwargs):
        if not self.slug:
            unique_identifier = uuid.uuid4().hex[:7]
            self.slug = slugify(f"{self.user.first_name}-{self.user.last_name}-{unique_identifier}")
        if self.is_property_owner and self.is_property_seeker and self.is_writer and self.is_manager:
            self.is_unknown = True
            self.is_property_owner = False
            self.is_property_seeker = False
            self.is_writer = False
            self.is_manager = False
        if not self.is_property_owner and not self.is_property_seeker and not self.is_writer and not self.is_manager:
            self.is_unknown = True  
        else:
            self.is_unknown = False
        super().save(*args, **kwargs)
        
    def pending_payments_total(self):
        return self.payments.filter(is_confirmed=False).aggregate(total=Sum('amount'))['total'] or 0

    def pending_payments_count(self):
        return self.payments.filter(is_confirmed=False).count()
    
    def total_payments(self):
        """Total confirmed payments."""
        return self.payments.filter(is_confirmed=True).aggregate(total=models.Sum('amount'))['total'] or 0

    def available_earnings(self):
        return max(0, self.calculate_blog_earnings() - self.total_payments())
    
        
    def average_rating(self):
        avg = self.ratings_received.aggregate(Avg('score'))['score__avg']
        if avg:
            return math.ceil(avg * 2) / 2  # Rounds up to the nearest 0.5
        return 0
    
    def rating_count(self):
        count = self.ratings_received.aggregate(Count('id'))['id__count']
        return count if count else 0

    def calculate_blog_earnings(self):
        """
        Calculates earnings for a blog writer based on the following criteria:
            - The user must be a writer.
            - They must own 12 or more blogs.
            - Their average rating must be at least 3.5.
            - They must have at most 3 blogs reported (A blog is marked as reported if 7 people report).
            - Their combined blog views must total at least 1000.
            
        If all conditions are met, they earn KES 2 for every view (across all blogs).
        Otherwise, earnings are 0.
        """
        if not self.is_writer:
            return 0

        # Fetch all blogs owned by this user using the related name `blog_owner`
        blogs = self.blog_owner.all()
        num_blogs = blogs.count()

        # Total views across all blogs
        total_views = blogs.aggregate(total=Sum('views_count'))['total'] or 0

        # Count how many blogs have been reported (using report_count as an indicator)
        reported_blogs = blogs.filter(report_count__gt=0).count()

        # Get the user's average rating (method already defined)
        avg_rating = self.average_rating()

        # Check eligibility conditions
        if num_blogs >= 12 and avg_rating >= 3.5 and reported_blogs <= 3 and total_views >= 1000:
            earnings = total_views * 2  # KES 2 per view
        else:
            earnings = 0

        return earnings
    
    def __str__(self):
        return f"{self.slug})"
    

class Rating(models.Model):
    RATING_CHOICES = [(i, i) for i in range(1, 6)]  # 1 to 5

    rater = models.ForeignKey(UserProfile, on_delete=models.CASCADE, related_name='ratings_made')
    rated_user = models.ForeignKey(UserProfile, on_delete=models.CASCADE, related_name='ratings_received')
    score = models.PositiveSmallIntegerField(choices=RATING_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('rater', 'rated_user')  # Prevent multiple ratings by the same user

    def __str__(self):
        return f"{self.rater} rated {self.rated_user} as {self.score}"

class SubscriptionPackage(models.Model):
    PACKAGE_CHOICES = [
        ('free', 'Free'),
        ('standard', 'Standard'),
        ('premium', 'Premium'),
    ]
    
    name = models.CharField(max_length=20, choices=PACKAGE_CHOICES, default='free', unique=True)
    price = models.DecimalField(
        max_digits=10, decimal_places=2, 
        default=0, 
        help_text="Price of the package in KES. Free packages will be 0."
    )
    features = models.TextField(help_text="Comma-separated list of features for the package")
    
    def __str__(self):
        return self.name.capitalize()


class UserSubscription(models.Model):
    user = models.ForeignKey(UserProfile, on_delete=models.CASCADE, related_name="subscription")
    subscription_package = models.ForeignKey(SubscriptionPackage, on_delete=models.SET_NULL, null=True, blank=True)
    set_date = models.DateTimeField(default=timezone.now)
    start_date = models.DateTimeField(default=timezone.now)
    end_date = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=False)
    
    # Pesapal payment fields (if applicable)
    pesapal_payment_reference = models.CharField(max_length=100, blank=True, null=True, help_text="Unique reference returned by Pesapal after payment initialization.")
    pesapal_transaction_status = models.CharField(max_length=50, blank=True, null=True, help_text="Transaction status from Pesapal (e.g., Pending, Completed, Failed).")
    pesapal_payment_date = models.DateTimeField(null=True, blank=True, help_text="Date and time of Pesapal payment confirmation.")
    
    subscription_duration_months = models.IntegerField(default=1, help_text="Duration of the subscription in months")
    pesapal_status_data = models.JSONField(blank=True, null=True, help_text="Complete status data returned from Pesapal API")
    order_tracking_id = models.CharField(max_length=100, blank=True, null=True, help_text="Unique order id generated by Pesapal.")
    order_merchant_reference = models.CharField(max_length=100, blank=True, null=True, help_text="Your application's unique ID received as part of the SUBMIT ORDER REQUEST.")
    order_notification_type = models.CharField(max_length=50, blank=True, null=True, help_text="Notification type from Pesapal callback (e.g., CALLBACKURL).")
    
    def activate_subscription(self):
        duration = relativedelta(months=self.subscription_duration_months)
        self.end_date = self.start_date + duration
        self.is_active = True
        self.save()
    
    @property
    def days_remaining(self):
        """
        Returns the number of days left in the subscription period.
        """
        if self.is_active and self.end_date:
            remaining = self.end_date - timezone.now()
            return remaining.days if remaining.days > 0 else 0
        return 0
    
    
class PropertyBooking(models.Model):
    BOOKING_TYPE_CHOICES = [
        ('search_confirm', 'Property Search & Confirmation (KES 1,000)'),
        ('full_tour', 'Property Search, Confirmation & Site Visit (KES 2,000)'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending Payment'),
        ('completed', 'Payment Completed'),
        ('cancelled', 'Cancelled'),
    ]
    
    # Booking Details
    booking_id = models.CharField(max_length=100, unique=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField()
    phone = models.CharField(max_length=20)
    
    # Property Details
    property_location = models.CharField(max_length=255, help_text="Location/area of interest")
    preferred_date = models.DateField()
    preferred_time = models.TimeField()
    booking_type = models.CharField(max_length=20, choices=BOOKING_TYPE_CHOICES, default='search_confirm')
    additional_notes = models.TextField(blank=True, null=True)
    
    # Payment Details
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    pesapal_payment_reference = models.CharField(max_length=100, unique=True, blank=True, null=True)
    pesapal_transaction_status = models.CharField(max_length=50, blank=True, null=True)
    pesapal_payment_date = models.DateTimeField(blank=True, null=True)
    order_tracking_id = models.CharField(max_length=255, blank=True, null=True)
    order_merchant_reference = models.CharField(max_length=255, blank=True, null=True)
    order_notification_type = models.CharField(max_length=50, blank=True, null=True)
    pesapal_status_data = models.JSONField(blank=True, null=True)
    
    # Status
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Property Booking'
        verbose_name_plural = 'Property Bookings'
    
    def __str__(self):
        return f"{self.first_name} {self.last_name} - {self.booking_type} - {self.created_at.strftime('%Y-%m-%d')}"
    
    def get_booking_type_display(self):
        return dict(self.BOOKING_TYPE_CHOICES).get(self.booking_type, '')
    
    def get_booking_type_display_short(self):
        return dict(self.BOOKING_TYPE_CHOICES).get(self.booking_type, '')
    
    # auto generate booking id on save
    def save(self, *args, **kwargs):
        if not self.booking_id:
            # Generate a random string of 6 characters
            random_str = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
            # Create booking ID with timestamp and random string
            timestamp = timezone.now().strftime('%Y%m%d')
            self.booking_id = f'BK{timestamp}{random_str}'
        super().save(*args, **kwargs)
