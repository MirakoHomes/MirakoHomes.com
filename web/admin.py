from django.contrib import messages

from django.urls import path
from django.shortcuts import redirect
from django.http import HttpResponseRedirect

from django.contrib import admin
from django.utils.html import format_html
from django.utils.safestring import mark_safe


from .models.WebData import WebData
from .models.Contact import Contact
from .models.Service import Service
from .models.property.City import City
from .models.ActivityLog import ActivityLog
from .models.PrivacyPolicy import PrivacyPolicy
from .models.TermsAndConditions import TermsAndConditions
from .models.NewsletterSubscription import NewsletterSubscription
from .models.blog import Blog, BlogComment, BlogGallery, BlogView, BlogReport, PaymentHistory
from .models.users.UserProfile import UserProfile,Rating, SubscriptionPackage, UserSubscription, PropertyBooking
from .models.property.Property import Property, PropertyGallery, Amenity,PropertyReport, PropertyVideo, PropertySearchLog, PropertyAccessPayment

@admin.register(PropertyAccessPayment)
class PropertyAccessPaymentAdmin(admin.ModelAdmin):
    list_display = ('user', 'property', 'amount_paid', 'is_paid', 'payment_date', 'created_at')
    list_filter = ('is_paid', 'created_at')
    search_fields = ('user__user__username', 'property__title', 'pesapal_payment_reference')
    readonly_fields = ('created_at', 'updated_at', 'payment_date')
    date_hierarchy = 'created_at'
    
    fieldsets = (
        ('Payment Details', {
            'fields': ('user', 'property', 'amount_paid')
        }),
        ('Pesapal Details', {
            'fields': ('pesapal_payment_reference', 'pesapal_transaction_status', 'order_tracking_id'),
            'classes': ('collapse',)
        }),
        ('Status', {
            'fields': ('is_paid', 'payment_date')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at')
        }),
    )


@admin.register(PropertySearchLog)
class PropertySearchLogAdmin(admin.ModelAdmin):
    list_display = [
        'original_query', 
        'corrected_query', 
        'results_count', 
        'search_type', 
        'user',
        'created_at'
    ]
    list_filter = [
        'search_type', 
        'created_at', 
        'results_count'
    ]
    search_fields = [
        'original_query', 
        'corrected_query', 
        'extracted_city',
        'user__user__username'
    ]
    readonly_fields = [
        'created_at',
        'original_query',
        'corrected_query',
        'search_type',
        'results_count',
        'extracted_bedrooms',
        'extracted_bathrooms',
        'extracted_price_min',
        'extracted_price_max',
        'extracted_city',
        'extracted_property_type'
    ]
    date_hierarchy = 'created_at'
    
    fieldsets = (
        ('Search Info', {
            'fields': ('original_query', 'corrected_query', 'search_type', 'user', 'results_count')
        }),
        ('Extracted Parameters', {
            'fields': (
                'extracted_bedrooms',
                'extracted_bathrooms',
                'extracted_price_min',
                'extracted_price_max',
                'extracted_city',
                'extracted_property_type'
            ),
            'classes': ('collapse',)
        }),
        ('Timestamp', {
            'fields': ('created_at',)
        }),
    )
    
    def has_add_permission(self, request):
        # Only created by the system
        return False
    
    def has_change_permission(self, request, obj=None):
        # Read-only
        return False

@admin.register(PropertyBooking)
class PropertyBookingAdmin(admin.ModelAdmin):
    list_display = (
        'booking_id',
        'first_name',
        'last_name',
        'phone',
        'email',
        'property_location',
        'booking_type',
        'amount',
        'status',
        'created_at',
    )
    list_filter = ('status', 'booking_type', 'created_at')
    search_fields = ('booking_id', 'first_name', 'last_name', 'email', 'phone')
    readonly_fields = (
        'booking_id',
        'pesapal_payment_reference',
        'pesapal_transaction_status',
        'pesapal_payment_date',
        'order_tracking_id',
        'order_merchant_reference',
        'order_notification_type',
        'pesapal_status_data',
        'created_at',
        'updated_at',
    )
    
    fieldsets = (
        ('Booking Details', {
            'fields': (
                'booking_id',
                ('first_name', 'last_name'),
                ('email', 'phone'),
                'property_location',
                ('preferred_date', 'preferred_time'),
                'booking_type',
                'additional_notes',
            )
        }),
        ('Payment Details', {
            'fields': (
                'amount',
                'pesapal_payment_reference',
                'pesapal_transaction_status',
                'pesapal_payment_date',
                'order_tracking_id',
                'order_merchant_reference',
                'order_notification_type',
                'pesapal_status_data',
            )
        }),
        ('Status', {
            'fields': ('status',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at')
        }),
    )
    
    ordering = ('-created_at',)


class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'display_profile_picture', 'display_national_id', 'phone','rating_count_display', 'average_rating_display', 'is_active', 'is_verified', 'is_unknown','is_writer','is_property_owner', 'is_property_seeker', 'created_at', 'updated_at')
    search_fields = ('user__username', 'phone', 'national_id_number', 'billing_address')
    list_filter = ('is_active', 'is_verified', 'is_unknown', 'is_property_owner', 'is_property_seeker')
    
    def rating_count_display(self, obj):
        return obj.rating_count()
    rating_count_display.short_description = "Rating Count"

    def average_rating_display(self, obj):
        return obj.average_rating()
    average_rating_display.short_description = "Average Rating"
    
    def display_profile_picture(self, obj):
        if obj.profile_picture:
            return format_html('<img src="{}" width="50" height="50" />', obj.profile_picture.url)
        return '-'
    display_profile_picture.short_description = 'Profile Picture'
    
    def display_national_id(self, obj):
        if obj.national_id_image:
            return format_html('<img src="{}" width="50" height="50" />', obj.national_id_image.url)
        return '-'
    display_national_id.short_description = 'National ID'
    
    fieldsets = (
        ('Basic Info', {
            'fields': ('user', 'profile_picture', 'phone','saved_properties','bio'),
        }),
        ('Unique Identifiers for Property Owners', {
            'fields': ( 'national_id_number', 'national_id_image', 'billing_address'),
            'classes': ('collapse',)  
        }),
        ('User Status', {
            'fields': ('verification_token','is_writer', 'is_manager', 'is_active', 'is_verified', 'is_unknown', 'is_property_owner', 'is_property_seeker'),
            'classes': ('collapse',)  
        }),
        ('Timestamp Info', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)  
        }),
    )

    readonly_fields = ('created_at', 'updated_at', 'slug')

admin.site.register(UserProfile, UserProfileAdmin)

class NewsletterSubscriptionAdmin(admin.ModelAdmin):
    list_display = ('email', 'subscribed_at', 'is_active')
    list_filter = ('is_active',)
    search_fields = ('email',)

admin.site.register(NewsletterSubscription, NewsletterSubscriptionAdmin)

class PrivacyPolicyAdmin(admin.ModelAdmin):
    list_display = ['title', 'view_document']

    def view_document(self, obj):
        return mark_safe(f'<a href="{obj.document.url}" target="_blank">View Document</a>')

    view_document.short_description = 'Document'

admin.site.register(PrivacyPolicy, PrivacyPolicyAdmin)
class TermsAndConditionsAdmin(admin.ModelAdmin):
    list_display = ['title', 'view_document']

    def view_document(self, obj):
        return mark_safe(f'<a href="{obj.document.url}" target="_blank">View Document</a>')

    view_document.short_description = 'Document'

admin.site.register(TermsAndConditions, TermsAndConditionsAdmin)

@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ('details', 'action','timestamp', 'ip_address', 'status_code','user_agent')
    list_filter = ('action', 'timestamp', 'status_code')
    search_fields = ('action', 'ip_address', 'user_agent')
    readonly_fields = ('timestamp',)

    def has_add_permission(self, request):
        return True  # Prevents adding new ActivityLog entries via admin

    def has_delete_permission(self, request, obj=None):
        return True  # Prevents deleting ActivityLog entries via admin

@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ('full_name', 'phone_number', 'email', 'is_read', 'created_at', 'updated_at')
    list_filter = ('is_read', 'created_at', 'updated_at')
    search_fields = ('full_name', 'phone_number', 'email')
    readonly_fields = ('created_at', 'updated_at')
    ordering = ('-created_at',)
    fieldsets = (
        (None, {
            'fields': ('full_name', 'phone_number', 'email', 'message', 'is_read')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at')
        }),
    )

@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ('service_name', 'service_description', 'svg_icon')
    search_fields = ('service_name',)
    fieldsets = (
        (None, {
            'fields': ('service_name', 'service_description', 'svg_icon')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at')
        }),
    )

@admin.register(WebData)
class WebDataAdmin(admin.ModelAdmin):
    list_display = ('title','logo_thumbnail','logo_dark_thumbnail', 'favicon_thumbnail','title','tagline','address','phone_support','email_support')
    fieldsets = (
        ('Company Information', {
            'fields': ('title','address', 'about_us', 'tagline')
        }),
        ('Contact Information', {
            'fields': ('phone_inquiries', 'phone_careers', 'phone_support', 'email_inquiries', 'email_careers', 'email_support')
        }),
        ('Media', {
            'fields': ('logo','logoD', 'favicon')
        }),
        ('Social Media Links', {
            'fields': ('twitter_link', 'website_link', 'facebook_link', 'linkedin_link', 'instagram_link', 'youtube_link', 'tiktok_link')
        }),
        ('System Management Settings', {
            'fields': ('maintenance_mode',)
        }),
        ("Email Configuration", {
            'fields': ('email_host', 'email_port', 'email_host_user', 'email_host_password', 'email_use_tls', 'email_use_ssl'),
            'classes': ('collapse',) 
        }),
    )
    readonly_fields = ('logo_thumbnail', 'favicon_thumbnail')

    def logo_thumbnail(self, obj):
        if obj.logo:
            return format_html('<img src="{}" width="50" height="50" style="object-fit: contain;" />', obj.logo.url)
        return "No Logo"
    def logo_dark_thumbnail(self, obj):
        if obj.logo:
            return format_html('<img src="{}" width="50" height="50" style="object-fit: contain;" />', obj.logoD.url)
        return "No Logo"
    logo_thumbnail.short_description = "Logo"

    def favicon_thumbnail(self, obj):
        if obj.favicon:
            return format_html('<img src="{}" width="50" height="50" style="object-fit: contain;" />', obj.favicon.url)
        return "No Favicon"
    favicon_thumbnail.short_description = "Favicon"


@admin.register(Blog)
class BlogAdmin(admin.ModelAdmin):
    list_display = ('title', 'created_at', 'updated_at', 'is_active', 'views_count','report_count')
    prepopulated_fields = {'slug': ('title',)}
    search_fields = ('title', 'details', 'meta_title', 'meta_description', 'meta_keywords')
    list_filter = ('is_active', 'created_at', 'updated_at')
    fieldsets = (
        (None, {
            'fields': ('owner', 'title', 'details', 'cover_image', 'gallery_images', 'slug')
        }),
        ('SEO Meta Fields', {
            'fields': ('meta_title', 'meta_description', 'meta_keywords'),
            'classes': ('collapse',)
        }),
        ('Status', {
            'fields': ('is_active', 'is_reported', 'report_count')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )

@admin.register(BlogComment)
class BlogCommentAdmin(admin.ModelAdmin):
    list_display = ('blog', 'user', 'created_at', 'updated_at')
    search_fields = ('blog__title', 'user__username', 'comment')
    list_filter = ('created_at', 'updated_at')

@admin.register(BlogGallery)
class BlogGalleryAdmin(admin.ModelAdmin):
    list_display = ('image', 'slug')
    search_fields = ('slug',)
    
@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    fieldsets = [
        ('City Information', {
            'fields': ('name',),
        }),
    ]
    
    list_display = ('name', 'slug')
    search_fields = ('name',)
    
    actions = ['create_all_counties']
    
    # List of all 47 counties in Kenya
    KENYA_COUNTIES = [
        'Mombasa',
        'Kwale',
        'Kilifi',
        'Tana River',
        'Lamu',
        'Taita-Taveta',
        'Garissa',
        'Wajir',
        'Mandera',
        'Marsabit',
        'Isiolo',
        'Meru',
        'Tharaka-Nithi',
        'Embu',
        'Kitui',
        'Machakos',
        'Makueni',
        'Nyandarua',
        'Nyeri',
        'Kirinyaga',
        'Murang\'a',
        'Kiambu',
        'Turkana',
        'West Pokot',
        'Samburu',
        'Trans-Nzoia',
        'Uasin Gishu',
        'Elgeyo-Marakwet',
        'Nandi',
        'Baringo',
        'Laikipia',
        'Nakuru',
        'Narok',
        'Kajiado',
        'Kericho',
        'Bomet',
        'Kakamega',
        'Vihiga',
        'Bungoma',
        'Busia',
        'Siaya',
        'Kisumu',
        'Homa Bay',
        'Migori',
        'Kisii',
        'Nyamira',
        'Nairobi',
    ]
    
    @admin.action(description='Create all 47 Kenyan counties')
    def create_all_counties(self, request, queryset):
        """Create all 47 Kenyan counties if they don't exist"""
        created_count = 0
        existing_count = 0
        
        # Get existing county names
        existing_counties = set(City.objects.values_list('name', flat=True))
        
        # Create missing counties
        for county_name in self.KENYA_COUNTIES:
            if county_name not in existing_counties:
                City.objects.create(name=county_name)
                created_count += 1
            else:
                existing_count += 1
        
        # Display success message
        if created_count > 0:
            self.message_user(
                request,
                f'Successfully created {created_count} new county/counties. '
                f'{existing_count} county/counties already existed.',
                messages.SUCCESS
            )
        else:
            self.message_user(
                request,
                f'All 47 counties already exist. No new counties created.',
                messages.INFO
            )
    
@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    fieldsets = [
        ('General Information', {
            'fields': ('owner', 'property_name', 'property_type', 'property_status', 'property_currency', 
                        'property_price', 'property_rate', 'property_tag', 'slug', 'youtube_url'),
            
        }),
        ('Property Details', {
            'fields': ('property_rooms', 'property_balcony', 'property_beds', 'property_baths', 'bedrooms_ensuite',
                        'property_area_sqft', 'property_amenities', 'property_brief_description', 
                        'property_detailed_description', 'number_of_floors', 'pets_allowed', 'is_gated'),
            'classes': ('collapse',),
        }),
        ('Location Details', {
            'fields': ('city', 'location', 'landmark'),
            'classes': ('collapse',),
        }),
        # Map and Coordinates
        ('Map & Coordinates', {
            'fields': ('latitude', 'longitude'),
            'classes': ('collapse',),
        }),
        ('Distance & Transportation', {
            'fields': ('distance_from_tarmac', 'distance_from_matatu_stage', 
                        'average_minutes_walking', 'bodaboda_charge'),
            'classes': ('collapse',),
        }),
        ('Utilities & Services', {
            'fields': ('water_source', 'water_charges_per_unit', 'wifi_providers', 'gate_watchman', 'master_bedroom_bed_size',
                        'parking_type'),
            'classes': ('collapse',),
        }),
        ('Landlord/Agent Information', {
            'fields': ('landlord_type', 'landlord_agent_name', 'landlord_agent_phone'),
            'classes': ('collapse',),
        }),
        ('Images and Gallery', {
            'fields': ('property_image_cover', 'property_gallery'),
            'classes': ('collapse',),
        }),
        ('Status', {
            'fields': ('is_reported', 'is_active', 'is_featured', 'is_sold', 'is_leased', 
                        'is_rented', 'is_invested'),
            'classes': ('collapse',),
        }),
    ]
    
    list_display = ('property_name', 'property_type', 'property_status', 'property_currency', 
                    'property_price', 'is_reported', 'is_active', 'is_featured', 'is_sold', 
                    'is_leased', 'is_rented', 'is_invested')
    
    
    prepopulated_fields = {'slug': ('property_name',)}
    search_fields = ('property_name', 'keywords', 'city__name')
    list_filter = ('property_type', 'property_status', 'is_active', 'is_featured', 'is_sold', 
                    'is_rented', 'is_leased', 'is_invested', 'pets_allowed', 'is_gated', 
                    'landlord_type', 'water_source')
    filter_horizontal = ('property_amenities', 'property_gallery')

@admin.register(PropertyGallery)
class PropertyGalleryAdmin(admin.ModelAdmin):
    fieldsets = [
        ('Gallery Details', {
            'fields': ('image',),
            
        }),
    ]
    
@admin.register(PropertyVideo)
class PropertyVideoAdmin(admin.ModelAdmin):
    list_display = ('video', 'uploaded_at')

@admin.register(Amenity)
class AmenityAdmin(admin.ModelAdmin):
    fieldsets = [
        ('Amenity Details', {
            'fields': ('name',),
        }),
    ]
    
    list_display = ('name', 'slug')
    search_fields = ('name',)
    
    actions = ['create_all_amenities']
    
    def get_urls(self):
        urls = super().get_urls()
        custom_urls = [
            path('create-all/', self.admin_site.admin_view(self.create_all_view), 
                    name='amenity_create_all'),
        ]
        return custom_urls + urls
    
    def create_all_view(self, request):
        """View to create all amenities via a direct button"""
        self.create_all_amenities(request, None)
        return HttpResponseRedirect("../")
    
    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context['show_create_all_button'] = 'True'
        return super().changelist_view(request, extra_context)
    
    @admin.action(description='Create all missing amenities')
    def create_all_amenities(self, request, queryset):
        """Create all amenities defined in AMENITY_CHOICES if they don't exist"""
        created_count = 0
        existing_count = 0
        
        amenity_choices = [choice[0] for choice in Amenity.AMENITY_CHOICES]
        existing_amenities = set(Amenity.objects.values_list('name', flat=True))
        
        for amenity_name in amenity_choices:
            if amenity_name not in existing_amenities:
                Amenity.objects.create(name=amenity_name)
                created_count += 1
            else:
                existing_count += 1
        
        if created_count > 0:
            self.message_user(
                request,
                f'Successfully created {created_count} new amenity/amenities. '
                f'{existing_count} amenity/amenities already existed.',
                messages.SUCCESS
            )
        else:
            self.message_user(
                request,
                f'All {existing_count} amenities already exist. No new amenities created.',
                messages.INFO
            )
    
class BlogViewAdmin(admin.ModelAdmin):
    list_display = ('blog', 'ip_address', 'user_agent', 'viewed_at')
    search_fields = ('blog__title', 'ip_address', 'user_agent')
    list_filter = ('viewed_at',)
    readonly_fields = ('viewed_at',)

admin.site.register(BlogView, BlogViewAdmin)

class BlogReportAdmin(admin.ModelAdmin):
    list_display = ('reporter', 'blog', 'reason', 'created_at')
    search_fields = ('reporter__user__username', 'blog__title', 'reason')
    list_filter = ('created_at',)
    readonly_fields = ('created_at',)

admin.site.register(BlogReport, BlogReportAdmin)

class RatingAdmin(admin.ModelAdmin):
    list_display = ('rater', 'rated_user', 'score', 'created_at')
    search_fields = ('rater__user__username', 'rated_user__user__username')
    list_filter = ('score', 'created_at')
    readonly_fields = ('created_at',)

admin.site.register(Rating, RatingAdmin)

class PropertyReportAdmin(admin.ModelAdmin):
    list_display = ('reporter', 'property', 'reason', 'created_at')
    search_fields = ('reporter__user__username', 'property__title', 'reason')
    list_filter = ('created_at',)
    readonly_fields = ('created_at',)

admin.site.register(PropertyReport, PropertyReportAdmin)


@admin.register(SubscriptionPackage)
class SubscriptionPackageAdmin(admin.ModelAdmin):
    list_display = ('name', 'price', 'features')
    search_fields = ('name',)

@admin.register(UserSubscription)
class UserSubscriptionAdmin(admin.ModelAdmin):
    list_display = (
        'user', 
        'subscription_package', 
        'start_date', 
        'end_date', 
        'is_active', 
        'pesapal_payment_reference'
    )
    list_filter = ('is_active', 'subscription_package')
    search_fields = (
        'user__user__username',
        'subscription_package__name'
    )
    
    
@admin.register(PaymentHistory)
class PaymentHistoryAdmin(admin.ModelAdmin):
    list_display = (
        'payment_reference', 
        'writer', 
        'amount', 
        'payment_status', 
        'payment_method',
        'is_confirmed', 
        'payment_date', 
        'created_at'
    )
    list_filter = ('payment_status', 'payment_method', 'is_confirmed', 'payment_date')
    search_fields = (
        'payment_reference', 
        'writer__user__email', 
        'writer__user__first_name', 
        'writer__user__last_name'
    )
    ordering = ('-created_at',)