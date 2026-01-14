import uuid
from decimal import Decimal
from django.db import models
from datetime import timedelta
from django.utils import timezone
from django.utils.text import slugify
from django_ckeditor_5.fields import CKEditor5Field


from .City import City



class Property(models.Model):
    PROPERTY_TYPES = [
    ('land', 'Land'),
    ('house', 'House'),
    ('office', 'Office'),
    ('apartments', 'Apartments'),
    
    ('shop', 'shop'),
    ('airbnb', 'AirBNB'),
    ('villas', 'Villas'),
    ('condos', 'Condos'),
    ('duplexes', 'Duplexes'),
    ('townhomes', 'Townhomes'),
    ('beach_house', 'Beach House'),
    ('student_housing', 'Student Housing'),
    
    
    ('luxury_homes', 'Luxury Homes'),
    ('luxury_condos', 'Luxury Condos'),
    ('luxury_villas', 'Luxury Villas'),
    ('luxury_penthouse', 'Luxury Penthouse'),
    ('luxury_townhomes', 'Luxury Townhomes'),
    ('other', 'Other'),
    ]

    PROPERTY_STATUSES = [
        ('for_sale', 'For Sale'),
        ('for_rent', 'For Rent'),
        ('for_lease', 'For Lease'),
        ('for_investment', 'For Investment'),
    ]

    PROPERTY_TAGS = [
    ('No View Fees', 'No View Fees'),
    ('View Fees Applicable', 'View Fees Applicable')
    ]
    
    owner = models.ForeignKey("UserProfile", on_delete=models.CASCADE, related_name='properties')
    property_name = models.CharField(max_length=255)
    property_type = models.CharField(max_length=100, choices=PROPERTY_TYPES, default='house')
    property_status = models.CharField(max_length=20, choices=PROPERTY_STATUSES, default='for_sale')
    property_currency = models.CharField(max_length=10, choices=[('ksh', 'KSH')], default='kes')
    property_price = models.DecimalField(max_digits=15, decimal_places=2, help_text="Price of the property")
    property_rate = models.CharField(max_length=20, choices=[('one_time', 'One Time'), ('hour', 'Hour'), ('day', 'Day'), ('month', 'Month'), ('year', 'Year')], default='month')
    property_tag = models.CharField(max_length=100, choices=PROPERTY_TAGS, default='No View Fees', help_text='Indicates if there are fees required to view the property.',)
    property_rooms = models.PositiveIntegerField(null=True, blank=True)
    property_balcony = models.PositiveIntegerField(null=True, blank=True)
    property_beds = models.PositiveIntegerField(null=True, blank=True)
    property_baths = models.PositiveIntegerField(null=True, blank=True)
    bedrooms_ensuite = models.PositiveIntegerField(null=True, blank=True, help_text="Number of bedrooms with en-suite bathrooms")
    property_area_sqft = models.PositiveIntegerField(null=True, blank=True)
    
    property_brief_description = models.TextField()
    property_amenities = models.ManyToManyField('Amenity', blank=True)
    property_detailed_description = CKEditor5Field('Property Detailed Description', config_name='extends', blank=True, null=True, help_text="Detailed Description of the property.")
    
    # Location fields
    city = models.ForeignKey(City, on_delete=models.CASCADE, related_name='properties') 
    location = models.CharField(max_length=100, blank=True, null=True)
    landmark = models.CharField(max_length=100, blank=True, null=True)
    # metrics
    views_count = models.PositiveIntegerField(default=0)
    report_count = models.PositiveIntegerField(default=0)
    keywords = models.CharField(max_length=500)
    
    # Image and video fields
    property_image_cover = models.ImageField(upload_to='property_images/', null=True, blank=True)
    property_gallery = models.ManyToManyField('PropertyGallery', blank=True, related_name="properties", help_text="Gallery of images for the property.")
    property_video_gallery = models.ManyToManyField('PropertyVideo', blank=True, related_name="properties", help_text="Gallery of Videos for the property.")
    youtube_url = models.URLField(null=True, blank=True)
    
    # Date fields
    updated_at = models.DateTimeField(auto_now=True)
    created_at = models.DateTimeField(auto_now_add=True)

    # Boolean fields
    is_active = models.BooleanField(default=False)
    is_featured = models.BooleanField(default=False)
    is_reported = models.BooleanField(default=False)
    
    # Mutually exclusive status fields    
    is_sold = models.BooleanField(default=False, help_text='Indicates whether the property has been sold.')
    is_leased = models.BooleanField(default=False, help_text='Indicates whether the property has been leased.')
    is_rented = models.BooleanField(default=False, help_text='Indicates whether the property has been rented.')
    is_invested = models.BooleanField(default=False, help_text='Indicates whether the property has been invested in.')
    
    # map and coordinates to be taken by device GPS
    latitude = models.DecimalField(max_digits=40, decimal_places=6, null=True, blank=True, help_text="Latitude of the property location eg -1.2921")
    longitude = models.DecimalField(max_digits=40, decimal_places=6, null=True, blank=True, help_text="Longitude of the property location eg 36.8219")
    
    pets_allowed = models.BooleanField(default=False)
    is_gated = models.BooleanField(default=False)

    distance_from_tarmac = models.PositiveIntegerField(null=True, blank=True)
    distance_from_matatu_stage = models.PositiveIntegerField(null=True, blank=True)
    average_minutes_walking = models.PositiveIntegerField(null=True, blank=True)
    bodaboda_charge = models.PositiveIntegerField(null=True, blank=True)
    water_charges_per_unit = models.PositiveIntegerField(null=True, blank=True)
    number_of_floors = models.PositiveIntegerField(null=True, blank=True)
    
    wifi_providers = models.CharField(max_length=255, null=True, blank=True)
    landlord_type = models.CharField(max_length=100, choices=[('landlord', 'Landlord'), ('agent', 'Agent')], null=True, blank=True)
    landlord_agent_name = models.CharField(max_length=100, null=True, blank=True)
    landlord_agent_phone = models.CharField(max_length=15, null=True, blank=True)
    master_bedroom_bed_size = models.CharField(max_length=100, null=True, blank=True)
    
    water_source = models.CharField(max_length=100, choices=[('borehole', 'Borehole'), ('kanjo', 'Kanjo'), ('both', 'Kanjo & Borehole'), ('other', 'Other')], null=True, blank=True)
    gate_watchman = models.CharField(max_length=100, choices=[('24/7', '24/7'), ('night', 'Night Time only'), ('day', 'Day Time only'), ('System','Gate access control system')], null=True, blank=True)
    parking_type = models.CharField(max_length=100, choices=[('uncovered', 'Gated Uncovered'),('covered', 'Gated Covered'), ('Outside', 'Outside the Gate')], null=True, blank=True)
    
    slug = models.SlugField(max_length=500, unique=True, blank=True)
    class Meta:
        indexes = [
            models.Index(fields=['city', 'property_price', 'property_beds', 'property_type']),
            models.Index(fields=['property_status', 'is_active']),
        ]
    
    def save(self, *args, **kwargs):
        # Auto-generate a unique slug if not already set.
        if not self.slug:
            self.slug = slugify(f"{self.property_name}-{uuid.uuid4().hex[:8]}")

        # Auto-generate keywords based on property details and amenities.
        if not self.keywords:
            amenities_list = [amenity.name for amenity in self.property_amenities.all()] if self.pk else []
            amenities_str = ", ".join(amenities_list)
            self.keywords = (
                f"{self.property_name}, {self.property_type}, {self.property_status}, "
                f"{self.city.name if self.pk else ''}, {amenities_str}, affordable {self.property_type}, "
                f"best {self.property_type} in {self.city.name if self.pk else ''}"
            )

        # Validate mutually exclusive property statuses.
        if self.is_sold and (self.is_rented or self.is_leased or self.is_invested):
            raise ValueError("A property cannot be sold, rented, leased, or invested in at the same time.")
        if self.is_rented and (self.is_sold or self.is_leased or self.is_invested):
            raise ValueError("A property cannot be rented, sold, leased, or invested in at the same time.")
        if self.is_leased and (self.is_sold or self.is_rented or self.is_invested):
            raise ValueError("A property cannot be leased, sold, rented, or invested in at the same time.")
        if self.is_invested and (self.is_sold or self.is_rented or self.is_leased):
            raise ValueError("A property cannot be invested in, sold, rented, or leased at the same time.")

        # Enforce mutually exclusive statuses.
        if self.is_sold:
            self.is_rented = self.is_leased = self.is_invested = False
        elif self.is_rented:
            self.is_sold = self.is_leased = self.is_invested = False
        elif self.is_leased:
            self.is_sold = self.is_rented = self.is_invested = False
        elif self.is_invested:
            self.is_sold = self.is_rented = self.is_leased = False

        super().save(*args, **kwargs)
        
    def __str__(self):
        return self.property_name

class PropertyVideo(models.Model):
    video = models.FileField(upload_to='property_videos/',)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    slug = models.SlugField(max_length=500, unique=True, editable=False)
    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(f"property-video-{self.video.name}-{uuid.uuid4().hex[:8]}")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Video -{self.video.name}- uploaded on {self.uploaded_at}"


class PropertyGallery(models.Model):
    image = models.ImageField(upload_to='property_images/')
    slug = models.SlugField(max_length=500, unique=True, editable=False)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(f"property-gallery-image-{self.pk}-{self.image.name}-{uuid.uuid4().hex[:2]}")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Image: {self.image.name}"
    


class Amenity(models.Model):
    AMENITY_CHOICES = [
        ('CCTV', 'CCTV'),
        ('Wi-Fi', 'Wi-Fi'),
        ('Hot Shower', 'Hot Shower'),
        ('Gym Nearby', 'Gym Nearby'),
        ('Playground', 'Playground'),
        ('Mall Nearby', 'Mall Nearby'),
        ('Pet Friendly', 'Pet Friendly'),
        ('Power Backup', 'Power Backup'),
        ('Elevator Lift', 'Elevator Lift'),
        ('Swimming Pool', 'Swimming Pool'),
        ('Church Nearby', 'Church Nearby'),
        ('School Nearby', 'School Nearby'),
        ('Mosque Nearby', 'Mosque Nearby'),
        ('Temple Nearby', 'Temple Nearby'),
        ('24/7 Security', '24/7 Security'),
        ('Emergency Exit', 'Emergency Exit'),
        ('Security Guard', 'Security Guard'),
        ('Doctor On Call', 'Doctor On Call'),
        ('Laundry Service', 'Laundry Service'),
        ('Pharmacy Nearby', 'Pharmacy Nearby'),
        ('Hospital Nearby', 'Hospital Nearby'),
        ('Gated Community', 'Gated Community'),
        ('Air Conditioning', 'Air Conditioning'),
        ('Servants quarters', 'Servants quarters'),
        ('Supermarket Nearby', 'Supermarket Nearby'),
        ('Restaurants Nearby', 'Restaurants Nearby'),
        ('Parking in the area', 'Parking in the area'),
        ('Public Transport Nearby', 'Public Transport Nearby'),
        ('Washing Machine Friendly', 'Washing Machine Friendly'),
        ('Separate Bathroom and Toilet', 'Separate Bathroom and Toilet'),
    ]
    name = models.CharField(max_length=100, choices=AMENITY_CHOICES, unique=True)
    slug = models.SlugField(max_length=500,unique=True, editable=False)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name
    
class PropertyReport(models.Model):
    reporter = models.ForeignKey('UserProfile', on_delete=models.CASCADE, related_name='property_reports')
    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name='reports')
    reason = models.TextField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('reporter', 'property')  

    def __str__(self):
        return f"{self.reporter} reported {self.property}"
    
    
class PropertySearchLog(models.Model):
    """
    Lightweight model to track search queries for analytics and AI improvements.
    Helps understand user search patterns and improve search accuracy over time.
    Note: Renamed from SearchQuery to avoid collision with Django's postgres SearchQuery
    """
    user = models.ForeignKey(
        'UserProfile', 
        on_delete=models.SET_NULL, 
        null=True, 
        blank=True,
        related_name='search_queries'
    )
    original_query = models.CharField(max_length=500, help_text="Original search query as typed by user")
    corrected_query = models.CharField(max_length=500, blank=True, help_text="AI-corrected version of the query")
    search_type = models.CharField(
        max_length=20, 
        choices=[('id', 'ID Search'), ('fuzzy', 'Fuzzy/AI Search')],
        default='fuzzy'
    )
    results_count = models.PositiveIntegerField(default=0, help_text="Number of properties found")
    
    # Extracted parameters for analytics
    extracted_bedrooms = models.PositiveIntegerField(null=True, blank=True)
    extracted_bathrooms = models.PositiveIntegerField(null=True, blank=True)
    extracted_price_min = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    extracted_price_max = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    extracted_city = models.CharField(max_length=100, blank=True)
    extracted_property_type = models.CharField(max_length=100, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    
    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Search Query'
        verbose_name_plural = 'Search Queries'
        indexes = [
            models.Index(fields=['-created_at']),
            models.Index(fields=['results_count']),
        ]
    
    def __str__(self):
        return f"{self.original_query} - {self.results_count} results"
    
    @classmethod
    def cleanup_old_queries(cls, days=180):
        """Delete search queries older than specified days (default 6 months)"""
        from django.utils import timezone
        from datetime import timedelta
        cutoff_date = timezone.now() - timedelta(days=days)
        deleted_count = cls.objects.filter(created_at__lt=cutoff_date).delete()[0]
        return deleted_count
    
class PropertyAccessPayment(models.Model):
    """Track individual property access payments for non-subscription users"""
    user = models.ForeignKey('UserProfile', on_delete=models.CASCADE, related_name='property_access_payments')
    property = models.ForeignKey('Property', on_delete=models.CASCADE, related_name='access_payments')
    
    # Payment details
    amount_paid = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal('200.00'))
    pesapal_payment_reference = models.CharField(max_length=255, unique=True)
    pesapal_transaction_status = models.CharField(max_length=50, blank=True, null=True)
    order_tracking_id = models.CharField(max_length=255, blank=True, null=True)
    
    # Status
    is_paid = models.BooleanField(default=False)
    payment_date = models.DateTimeField(blank=True, null=True)
    
    # Metadata
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        unique_together = ('user', 'property')
        indexes = [
            models.Index(fields=['user', 'property']),
            models.Index(fields=['pesapal_payment_reference']),
        ]
    
    def __str__(self):
        return f"{self.user.user.username} - {self.property.property_name} - KES {self.amount_paid}"
    
    def has_access(self):
        """Check if user has paid for this property"""
        return self.is_paid
    
    
    