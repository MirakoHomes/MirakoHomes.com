import os, re, csv, uuid, openpyxl, json, requests, logging

from django.views import View
from django.conf import settings
from openpyxl.styles import Font
from django.utils import timezone
from django.contrib import messages
from django.utils.text import slugify
from django.core.paginator import Paginator
from django.contrib.auth.models import User
from decimal import Decimal, InvalidOperation
from django.utils.encoding import force_bytes
from django.core.files.base import ContentFile
from django.core.validators import URLValidator
from django.utils.timezone import now, timedelta
from django.db import IntegrityError,transaction
from django.core.exceptions import ValidationError
from django.db.models import F, Sum, Count, Avg, Q
from django.template.loader import render_to_string
from django.utils.decorators import method_decorator
from django.core.files.storage import default_storage
from django.views.decorators.http import require_POST
from django.contrib.auth.forms import PasswordChangeForm
from django.urls import reverse_lazy, reverse, get_resolver
from django.views.decorators.http import require_http_methods
from django.shortcuts import render, redirect,get_object_or_404
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.http import JsonResponse, HttpResponse, HttpResponseBadRequest
from django.utils.http import urlsafe_base64_encode, urlsafe_base64_decode
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.postgres.search import SearchVector, SearchQuery, SearchRank
from django.contrib.auth.tokens import PasswordResetTokenGenerator,default_token_generator
from django.core.mail import EmailMultiAlternatives, EmailMessage, get_connection, send_mail
from django.contrib.auth import authenticate, login, logout, get_user_model, update_session_auth_hash



from .models.WebData import WebData
from .models.Contact import Contact
from .models.Service import Service
from .models.property.City import City
from .models.ActivityLog import ActivityLog
from .models.PrivacyPolicy import PrivacyPolicy
from .models.TermsAndConditions import TermsAndConditions
from .models.NewsletterSubscription import NewsletterSubscription
from .models.blog import Blog, BlogComment, BlogGallery, BlogView, BlogReport, PaymentHistory
from .models.property.Property import Property, PropertyGallery, Amenity, PropertyReport, PropertyVideo, PropertySearchLog, PropertyAccessPayment
from .models.users.UserProfile import UserProfile, generate_verification_token, Rating, SubscriptionPackage, UserSubscription
from .utils.utils import log_activity,user_authenticated, send_html_email, get_client_ip, user_is_manager, user_is_manager_or_writer, user_is_manager_or_is_property_owner, get_pesapal_access_token, submit_pesapal_payment, register_ipn, update_property_featured_status, notify_support

from .utils.search_helpers import (preprocess_query,extract_property_type,extract_city,extract_price_range,)
from .utils.ai_responses import AIResponseGenerator

@login_required
def change_subscription(request):
    # Get client info for logging
    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    # Attempt to get the user profile
    try:
        user_profile = request.user.userprofile
    except UserProfile.DoesNotExist:
        log_activity(
            request.user,
            'Error',
            "User profile not found.",
            ip_address=get_client_ip(request),
            user_agent=user_agent,
        )
        messages.error(request, "User profile not found.")
        return redirect("home")
    
    packages = SubscriptionPackage.objects.all()
    current_subscription = user_profile.subscription.order_by('-pesapal_payment_date').first()
    webdata = WebData.objects.first()
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)

    if request.method == "POST":
        package_id = request.POST.get("package_id")
        if not package_id:
            log_activity(
                request.user,
                'Error',
                "No package selected during subscription change.",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            messages.error(request, "Please select a package.")
            return redirect("change_subscription")

        try:
            package = SubscriptionPackage.objects.get(id=package_id)
        except SubscriptionPackage.DoesNotExist:
            log_activity(
                request.user,
                'Error',
                f"Invalid package ID provided: {package_id}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            messages.error(request, "Invalid package.")
            return redirect("change_subscription")
        
        try:
            duration_months = int(request.POST.get("duration_months", 1))
        except ValueError:
            duration_months = 1
            log_activity(
                request.user,
                'Warning',
                "Invalid duration_months provided; defaulting to 1.",
                ip_address=ip_address,
                user_agent=user_agent,
            )

        # Handle free package subscriptions
        if package.price == 0:
            if current_subscription:
                current_subscription.subscription_package = package
                current_subscription.subscription_duration_months = duration_months
                current_subscription.activate_subscription()  
            else:
                UserSubscription.objects.create(
                    user=user_profile,
                    subscription_package=package,
                    subscription_duration_months=duration_months,
                    is_active=True
                ).activate_subscription(duration_months=duration_months)
            log_activity(
                request.user,
                'Info',
                f"Free subscription activated for package: {package.name}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            messages.success(request, "Subscription activated!")
            return redirect("Dashboard")

        # Handle paid package subscriptions
        payment_id = uuid.uuid4().hex
        if current_subscription:
            current_subscription.subscription_package = package
            current_subscription.is_active = False
            current_subscription.pesapal_payment_reference = payment_id
            current_subscription.subscription_duration_months = duration_months
            current_subscription.save()
        else:
            current_subscription = UserSubscription.objects.create(
                user=user_profile,
                subscription_package=package,
                is_active=False,
                pesapal_payment_reference=payment_id,
                subscription_duration_months=duration_months
            )

        # Prepare payment data
        access_token = get_pesapal_access_token()
        if not access_token:
            log_activity(
                request.user,
                'Error',
                f"Payment service unavailable - token_error",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            messages.error(request, f"Payment service unavailable: token_error")
            return redirect("change_subscription")

        ipn_notification_type = request.POST.get("ipn_notification_type", "GET")
        ipn_id = register_ipn(access_token, settings.PESAPAL_IPN_URL, ipn_notification_type)
        if not ipn_id:
            log_activity(
                request.user,
                'Error',
                "Failed to register IPN URL.",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            messages.error(request, "Failed to register IPN URL.")
            return redirect("change_subscription")

        account_number = f"{request.user.id}{request.user.userprofile.national_id_number}"
        subscription_duration_months = 1
        start_date = timezone.now()
        end_date = start_date + timedelta(days=subscription_duration_months * 30)
        
        if user_profile.phone.startswith("+254"):
            phone = "0" + user_profile.phone[4:]
        else:
            phone = user_profile.phone

        payment_data = {
            'id': payment_id,
            'currency': 'KES',
            'amount': str(package.price * duration_months),
            'description': f'{package.name} Subscription',
            'callback_url': settings.PESAPAL_CALLBACK_URL,
            'cancellation_url': settings.PESAPAL_CANCEL_URL,
            'redirect_mode': "",
            'notification_id': ipn_id,
            'branch': "Mirako Homes - HQ",
            "billing_address": {
                "email_address": request.user.email,
                "phone_number": phone,
                "country_code": "KE",
                "first_name": request.user.first_name,
                "middle_name": "",
                "last_name": request.user.last_name,
                "line_1": "",  
                "line_2": "",
                "city": "",
                "state": "",
                "postal_code": "",
                "zip_code": ""
            },
            "account_number": account_number,
            "subscription_details": {
                "start_date": start_date.strftime("%d-%m-%Y"),
                "end_date": end_date.strftime("%d-%m-%Y"),
                "frequency": "MONTHLY"
            },
        }

        pesapal_url = submit_pesapal_payment(access_token, payment_data)
        if not pesapal_url:
            log_activity(
                request.user,
                'Error',
                "Failed to initiate payment.",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            messages.error(request, "Failed to initiate payment.")
            return redirect("change_subscription")

        log_activity(
            request.user,
            'Info',
            f"Payment initiated for package {package.name} with payment ID {payment_id}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        return redirect(pesapal_url)

    context = {'packages': packages, 
            'current_subscription': current_subscription, 
            'webdata': webdata,
            'latest_privacy_policy': latest_privacy_policy,
            'latest_terms_and_conditions': latest_terms_and_conditions,
            }
    return render(request, "frontend/components/subscribe.html", context)

@csrf_exempt
def pesapal_ipn(request):
    
    try:
        # Extract data based on request method (POST or GET)
        data = request.POST if request.method == 'POST' else request.GET

        # Log the incoming IPN request for debugging as info
        ip_address=get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
        log_activity(
            None,
            'Pesapal IPN Info',
            f"Incoming IPN Request: {data}",
            ip_address=ip_address,
            user_agent=user_agent,
        )

        # Extract notification type (e.g., "IPNCHANGE" or "RECURRING")
        notification_type = data.get('OrderNotificationType')
        if not notification_type:
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,
                'Pesapal IPN Error',
                "Missing notification type in IPN request",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Missing notification type", status=400)

        # Extract tracking ID and merchant reference
        tracking_id = data.get('OrderTrackingId')
        merchant_reference = data.get('OrderMerchantReference')
        if not tracking_id or not merchant_reference:
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,
                'Pesapal IPN Error',
                "Missing tracking ID or merchant reference in IPN request",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Missing tracking data", status=400)

        # Fetch the subscription using the merchant reference
        try:
            subscription = UserSubscription.objects.get(pesapal_payment_reference=merchant_reference)
        except UserSubscription.DoesNotExist:
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,
                'Pesapal IPN Error',
                f"Subscription not found for merchant reference: {merchant_reference}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Subscription not found", status=404)

        # Get a fresh Pesapal access token
        access_token = get_pesapal_access_token()
        if not access_token:
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,
                'Pesapal IPN Error',
                "Failed to fetch Pesapal access token",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Failed to fetch access token", status=500)

        # Fetch transaction status from Pesapal API
        status_url = f"{settings.PESAPAL_API_BASE_URL}/v3/api/Transactions/GetTransactionStatus?orderTrackingId={tracking_id}"
        headers = {'Authorization': f'Bearer {access_token}'}
        try:
            response = requests.get(status_url, headers=headers)
            response.raise_for_status()
            status_data = response.json()
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,
                'Pesapal IPN Info',
                f"Transaction status data: {status_data}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
        except requests.exceptions.RequestException as e:
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,
                'Pesapal IPN Error',
                f"Error fetching transaction status: {e}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return JsonResponse({
                "orderNotificationType": notification_type,
                "orderTrackingId": tracking_id,
                "orderMerchantReference": merchant_reference,
                "status": 500
            }, status=500)

        # Update subscription based on transaction status
        payment_status = status_data.get('payment_status_description')
        subscription.pesapal_transaction_status = payment_status

        if payment_status and payment_status.upper() == 'COMPLETED':
            package_price = subscription.subscription_package.price
            try:
                amount_paid = Decimal(str(status_data.get('amount', 0)))
            except InvalidOperation:
                log_activity(
                    None,
                    'Pesapal IPN Error',
                    f"Invalid amount value: {status_data.get('amount')}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                return HttpResponse("Invalid amount", status=400)
            
            # Check if package_price is valid (greater than 0)
            if package_price <= 0:
                log_activity(
                    None,
                    'Pesapal IPN Error',
                    f"Cannot process payment for free or invalid package price: {package_price}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                return HttpResponse("Invalid package price", status=400)
            
            # Calculate paid_months using floor division (both operands are Decimal)
            paid_months = int(amount_paid // package_price)
            
            current_date = timezone.now()
            
            # Handle new/expired or renewal subscription
            if not subscription.end_date or subscription.end_date <= current_date:
                # New or expired subscription
                subscription.start_date = current_date
                subscription.subscription_duration_months = paid_months
            else:
                # Renewal
                subscription.start_date = subscription.end_date
                subscription.subscription_duration_months = paid_months
            
            # Only activate if payment covers at least 1 month
            if paid_months > 0:
                subscription.activate_subscription()
                subscription.pesapal_payment_date = current_date
                subscription.is_active = True
                update_property_featured_status(subscription.user, True)
            else:
                # Log insufficient payment and do not activate
                log_activity(
                    None,
                    'Pesapal IPN Error',
                    f"Insufficient payment amount: {amount_paid} for package price: {package_price}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                return HttpResponse("Insufficient payment", status=400)
            
            # Update subscription details
            subscription.pesapal_transaction_status = payment_status
            subscription.pesapal_status_data = status_data
            subscription.order_tracking_id = tracking_id
            subscription.order_merchant_reference = merchant_reference
            subscription.order_notification_type = notification_type
            subscription.save()
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,
                'Pesapal IPN Info',
                f"Subscription activated for merchant reference: {merchant_reference}",
                ip_address=ip_address,
                user_agent=user_agent,
            )

        # Respond to Pesapal with a JSON confirmation
        response_data = {
            "orderNotificationType": notification_type,
            "orderTrackingId": tracking_id,
            "orderMerchantReference": merchant_reference,
            "status": 200
        }
        ip_address=get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
        log_activity(
            None,
            'Pesapal IPN Info',
            f"IPN response sent: {response_data}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        return JsonResponse(response_data)

    except Exception as e:
        ip_address=get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
        log_activity(
            None,
            'Pesapal IPN Error',
            f"Unexpected error in pesapal_ipn: {e}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        return JsonResponse({
            "orderNotificationType": notification_type,
            "orderTrackingId": tracking_id,
            "orderMerchantReference": merchant_reference,
            "status": 500
        }, status=500)


@csrf_exempt
def pesapal_callback(request):
    # Extract parameters from the callback URL
    order_tracking_id = request.GET.get('OrderTrackingId')
    order_merchant_reference = request.GET.get('OrderMerchantReference')
    order_notification_type = request.GET.get('OrderNotificationType')
    
    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    # Log the incoming callback request
    log_activity(
        None,
        'Pesapal Callback Info',
        f"Incoming callback request with parameters: OrderTrackingId={order_tracking_id}, OrderMerchantReference={order_merchant_reference}, OrderNotificationType={order_notification_type}",
        ip_address=ip_address,
        user_agent=user_agent,
    )
    
    payment_success = False
    message = "Subscription not found or payment status is pending."
    
    try:
        # Find the subscription using the merchant reference
        subscription = UserSubscription.objects.get(pesapal_payment_reference=order_merchant_reference)
        
        # Extract the associated auth User instance from the user profile
        auth_user = subscription.user.user  # Assumes UserProfile has a 'user' field
        
        log_activity(
            auth_user,
            'Pesapal Callback Info',
            f"Subscription found for merchant reference: {order_merchant_reference}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        
        # Save the callback fields in the subscription record
        subscription.order_tracking_id = order_tracking_id
        subscription.order_merchant_reference = order_merchant_reference
        subscription.order_notification_type = order_notification_type
        subscription.save()
        
        log_activity(
            auth_user,
            'Pesapal Callback Info',
            f"Callback fields saved for subscription with merchant reference: {order_merchant_reference}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        
        # Check the payment status to determine if activation was successful
        if subscription.pesapal_transaction_status and subscription.pesapal_transaction_status.upper() == 'COMPLETED':
            payment_success = True
            message = "Your subscription payment was successful and your subscription has been activated."
            log_activity(
                auth_user,
                'Pesapal Callback Info',
                f"Payment successful for subscription with merchant reference: {order_merchant_reference}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
        else:
            message = "Your subscription payment has not been completed successfully."
            log_activity(
                auth_user,
                'Pesapal Callback Error',
                f"Payment not completed for subscription with merchant reference: {order_merchant_reference}. Status: {subscription.pesapal_transaction_status}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
    except UserSubscription.DoesNotExist:
        message = "Subscription not found."
        log_activity(
            None,
            'Pesapal Callback Error',
            f"Subscription not found for merchant reference: {order_merchant_reference}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
    
    # Include any additional context your frontend might require.
    webdata = WebData.objects.first()
    context = {
        "webdata": webdata,
        "order_tracking_id": order_tracking_id,
        "order_merchant_reference": order_merchant_reference,
        "order_notification_type": order_notification_type,
        "payment_success": payment_success,
        "message": message,
    }
    
    return render(request, 'frontend/components/payment_status.html', context)

def pay_for_property_access(request, slug):
    """Handle payment for individual property access"""
    # Check authentication
    if not request.user.is_authenticated:
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': 'Authentication required.'}, status=401)
        return redirect('auth_signin')
    
    property_instance = get_object_or_404(Property, slug=slug, is_active=True)
    
    try:
        user_profile = request.user.userprofile
    except UserProfile.DoesNotExist:
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': 'User profile not found.'}, status=400)
        messages.error(request, "User profile not found.")
        return redirect("home")
    
    # Check if user is allowed to make this payment
    if user_profile.is_manager or (user_profile.is_property_owner and user_profile.has_paid_subscription()):
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': 'You already have access to this property.'})
        messages.info(request, "You already have access to this property.")
        return redirect('property_detail', slug=slug)
    
    if not (user_profile.is_property_seeker or user_profile.is_writer):
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': 'Only property seekers and writers can purchase property access.'}, status=403)
        messages.error(request, "Only property seekers and writers can purchase property access.")
        return redirect('property_detail', slug=slug)
    
    # Check if already paid
    if user_profile.has_paid_for_property(property_instance):
        if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return JsonResponse({'success': False, 'message': 'You already have access to this property.'})
        messages.info(request, "You already have access to this property.")
        return redirect('property_detail', slug=slug)
    
    ip_address = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    if request.method == "POST":
        # Validate confirmation checkbox
        if not request.POST.get('confirm_payment'):
            return JsonResponse({
                'success': False,
                'errors': {'confirm_payment': ['You must confirm the payment terms.']}
            }, status=400)
        
        # Generate unique payment reference
        payment_id = uuid.uuid4().hex
        amount = settings.PROPERTY_ACCESS_PRICE 
        
        # Create or get existing payment record
        payment, created = PropertyAccessPayment.objects.get_or_create(
            user=user_profile,
            property=property_instance,
            defaults={
                'pesapal_payment_reference': payment_id,
                'amount_paid': amount
            }
        )
        
        if not created:
            # Update payment reference for retry
            payment.pesapal_payment_reference = payment_id
            payment.amount_paid = amount
            payment.save()
        
        # Get Pesapal access token
        access_token = get_pesapal_access_token()
        if not access_token:
            log_activity(
                request.user,
                'Error',
                f"Payment service unavailable - token_error for property {property_instance.property_name}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return JsonResponse({'success': False, 'message': 'Payment service unavailable. Please try again later.'}, status=500)
        
        # Register IPN
        ipn_notification_type = "GET"
        ipn_id = register_ipn(access_token, settings.PESAPAL_PROPERTY_ACCESS_IPN_URL, ipn_notification_type)
        if not ipn_id:
            log_activity(
                request.user,
                'Error',
                f"Failed to register IPN URL for property {property_instance.property_name}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return JsonResponse({'success': False, 'message': 'Failed to register payment notification.'}, status=500)
        
        # Prepare phone number
        if user_profile.phone.startswith("+254"):
            phone = "0" + user_profile.phone[4:]
        elif user_profile.phone.startswith("254"):
            phone = "0" + user_profile.phone[3:]
        else:
            phone = user_profile.phone
        
        # Prepare payment data
        payment_data = {
            'id': payment_id,
            'currency': 'KES',
            'amount': str(amount),
            'description': f'Property Access: {property_instance.property_name}',
            'callback_url': settings.PESAPAL_PROPERTY_ACCESS_CALLBACK_URL,
            'cancellation_url': settings.PESAPAL_CANCEL_URL,
            'redirect_mode': "",
            'notification_id': ipn_id,
            'branch': "Mirako Homes - HQ",
            "billing_address": {
                "email_address": request.user.email,
                "phone_number": phone,
                "country_code": "KE",
                "first_name": request.user.first_name,
                "middle_name": "",
                "last_name": request.user.last_name,
                "line_1": "",  
                "line_2": "",
                "city": "",
                "state": "",
                "postal_code": "",
                "zip_code": ""
            },
        }
        
        pesapal_url = submit_pesapal_payment(access_token, payment_data)
        if not pesapal_url:
            log_activity(
                request.user,
                'Error',
                f"Failed to initiate payment for property {property_instance.property_name}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return JsonResponse({'success': False, 'message': 'Failed to initiate payment. Please try again.'}, status=500)
        
        log_activity(
            request.user,
            'Info',
            f"Property access payment initiated for {property_instance.property_name} with payment ID {payment_id}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        
        return JsonResponse({'success': True, 'redirect_url': pesapal_url})
    
    # GET request or non-AJAX POST - redirect to property detail
    return redirect('property_detail', slug=slug)

@csrf_exempt
def pesapal_property_access_ipn(request):
    """Handle IPN notifications for property access payments"""
    try:
        data = request.POST if request.method == 'POST' else request.GET
        ip_address = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
        
        log_activity(
            None,
            'Pesapal Property Access IPN Info',
            f"Incoming IPN Request: {data}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        
        notification_type = data.get('OrderNotificationType')
        if not notification_type:
            log_activity(
                None,
                'Pesapal Property Access IPN Error',
                "Missing notification type in IPN request",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Missing notification type", status=400)
        
        tracking_id = data.get('OrderTrackingId')
        merchant_reference = data.get('OrderMerchantReference')
        
        if not tracking_id or not merchant_reference:
            log_activity(
                None,
                'Pesapal Property Access IPN Error',
                "Missing tracking ID or merchant reference in IPN request",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Missing tracking data", status=400)
        
        # Fetch the payment record
        try:
            payment = PropertyAccessPayment.objects.get(pesapal_payment_reference=merchant_reference)
        except PropertyAccessPayment.DoesNotExist:
            log_activity(
                None,
                'Pesapal Property Access IPN Error',
                f"Payment not found for merchant reference: {merchant_reference}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Payment not found", status=404)
        
        # Get Pesapal access token
        access_token = get_pesapal_access_token()
        if not access_token:
            log_activity(
                None,
                'Pesapal Property Access IPN Error',
                "Failed to fetch Pesapal access token",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Failed to fetch access token", status=500)
        
        # Fetch transaction status
        status_url = f"{settings.PESAPAL_API_BASE_URL}/v3/api/Transactions/GetTransactionStatus?orderTrackingId={tracking_id}"
        headers = {'Authorization': f'Bearer {access_token}'}
        
        try:
            response = requests.get(status_url, headers=headers)
            response.raise_for_status()
            status_data = response.json()
            
            log_activity(
                None,
                'Pesapal Property Access IPN Info',
                f"Transaction status data: {status_data}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
        except requests.exceptions.RequestException as e:
            log_activity(
                None,
                'Pesapal Property Access IPN Error',
                f"Error fetching transaction status: {e}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return JsonResponse({
                "orderNotificationType": notification_type,
                "orderTrackingId": tracking_id,
                "orderMerchantReference": merchant_reference,
                "status": 500
            }, status=500)
        
        # Update payment based on status
        payment_status = status_data.get('payment_status_description')
        payment.pesapal_transaction_status = payment_status
        payment.order_tracking_id = tracking_id
        
        if payment_status and payment_status.upper() in ['COMPLETED', 'SUCCESS']:
            payment.is_paid = True
            payment.payment_date = timezone.now()
            payment.save()
            
            log_activity(
                payment.user.user,
                'Pesapal Property Access IPN Info',
                f"Property access payment completed for {payment.property.property_name}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
        else:
            payment.save()
            log_activity(
                payment.user.user,
                'Pesapal Property Access IPN Info',
                f"Payment status updated to {payment_status} for {payment.property.property_name}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
        
        response_data = {
            "orderNotificationType": notification_type,
            "orderTrackingId": tracking_id,
            "orderMerchantReference": merchant_reference,
            "status": 200
        }
        return JsonResponse(response_data)
        
    except Exception as e:
        log_activity(
            None,
            'Pesapal Property Access IPN Error',
            f"Unexpected error: {e}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        return JsonResponse({
            "status": 500
        }, status=500)


@csrf_exempt
def pesapal_property_access_callback(request):
    """Handle callback for property access payments"""
    order_tracking_id = request.GET.get('OrderTrackingId')
    order_merchant_reference = request.GET.get('OrderMerchantReference')
    order_notification_type = request.GET.get('OrderNotificationType')
    
    ip_address = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    log_activity(
        None,
        'Pesapal Property Access Callback Info',
        f"Incoming callback: OrderTrackingId={order_tracking_id}, OrderMerchantReference={order_merchant_reference}",
        ip_address=ip_address,
        user_agent=user_agent,
    )
    
    payment_success = False
    message = "Payment not found or payment status is pending."
    property_slug = None
    
    try:
        payment = PropertyAccessPayment.objects.get(pesapal_payment_reference=order_merchant_reference)
        property_slug = payment.property.slug
        
        payment.order_tracking_id = order_tracking_id
        
        # Query Pesapal API to get the actual transaction status (LIKE BOOKING)
        try:
            # Get access token
            access_token = get_pesapal_access_token()
            
            if not access_token:
                raise Exception("Failed to get Pesapal access token")
            
            headers = {
                'Authorization': f'Bearer {access_token}',
                'Content-Type': 'application/json',
            }
            
            # Query transaction status
            status_url = f"{settings.PESAPAL_API_BASE_URL}/v3/api/Transactions/GetTransactionStatus?orderTrackingId={order_tracking_id}"
            
            log_activity(
                None,
                'Pesapal Status Query',
                f"Querying status URL: {status_url}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
            response = requests.get(status_url, headers=headers, timeout=10)
            
            log_activity(
                None,
                'Pesapal Status Query',
                f"Response Status Code: {response.status_code}, Response: {response.text}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
            if response.status_code == 200:
                status_data = response.json()
                transaction_status = status_data.get('payment_status_description', '').upper()
                
                # Update payment with the status
                payment.pesapal_transaction_status = transaction_status
                payment.save()
                
                log_activity(
                    None,
                    'Pesapal Status Query',
                    f"Status retrieved for property access payment: {transaction_status}, Full data: {status_data}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                
                # Check if payment is completed
                if transaction_status in ['COMPLETED', 'SUCCESS']:
                    payment_success = True
                    payment.is_paid = True
                    payment.payment_date = timezone.now()
                    payment.save()
                    
                    message = "Payment successful! You now have access to this property's details."
                    
                    log_activity(
                        payment.user.user,
                        'Pesapal Property Access Callback Info',
                        f"Payment successful for property {payment.property.property_name}",
                        ip_address=ip_address,
                        user_agent=user_agent,
                    )
                else:
                    message = f"Your payment status is: {transaction_status}. Please contact support if you believe this is an error."
                    log_activity(
                        None,
                        'Pesapal Property Access Callback Warning',
                        f"Payment status '{transaction_status}' for property access",
                        ip_address=ip_address,
                        user_agent=user_agent,
                    )
            else:
                # If status query fails, save payment anyway
                payment.save()
                message = "Payment received but status verification pending. Please check back in a few minutes."
                log_activity(
                    None,
                    'Pesapal Property Access Callback Error',
                    f"Failed to query status. Response code: {response.status_code}, Response: {response.text}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                
        except requests.exceptions.Timeout:
            # If API call times out, save payment anyway
            payment.save()
            message = "Payment received but status verification pending. Please check back in a few minutes."
            log_activity(
                None,
                'Pesapal Property Access Callback Error',
                f"Timeout querying status for property access payment",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
        except requests.exceptions.RequestException as e:
            # If API call fails, save payment anyway
            payment.save()
            message = "Payment received but status verification pending. Please check back in a few minutes."
            log_activity(
                None,
                'Pesapal Property Access Callback Error',
                f"Request exception querying status: {str(e)}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
        except Exception as e:
            # If any other error occurs, save payment anyway
            payment.save()
            message = "Payment received but status verification pending. Please check back in a few minutes."
            log_activity(
                None,
                'Pesapal Property Access Callback Error',
                f"Exception querying status: {str(e)}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
    except PropertyAccessPayment.DoesNotExist:
        message = "Payment record not found."
        log_activity(
            None,
            'Pesapal Property Access Callback Error',
            f"Payment not found for merchant reference: {order_merchant_reference}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
    
    webdata = WebData.objects.first()
    context = {
        "webdata": webdata,
        "order_tracking_id": order_tracking_id,
        "order_merchant_reference": order_merchant_reference,
        "order_notification_type": order_notification_type,
        "payment_success": payment_success,
        "message": message,
        "property_slug": property_slug,
    }
    
    return render(request, 'frontend/components/property_access_payment_status.html', context)



def maintenance(request):
    webdata = WebData.objects.first()
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)

    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    context = {
    "webdata": webdata,
    'latest_blogs': latest_blogs,
    'latest_privacy_policy': latest_privacy_policy,
    'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/maintenance.html',context)


class AuthSeekerSignupView(View):
    template_name = 'frontend/auth/forms/SeekerSignUp.html'
    
    def get(self, request):
        """
        Handle the GET request - show the signup form.
        """
        context = self._get_context_data(request)
        return render(request, self.template_name, context)

    def post(self, request):
        """
        Handle the POST request - validate form data, create user & send verification email.
        If the email fails to send, user creation is rolled back.
        """
        # Extract form data
        first_name = request.POST.get('first_name')
        last_name = request.POST.get('last_name')
        phone = request.POST.get('phone')
        email = request.POST.get('email')
        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')

        # Basic validations
        if UserProfile.objects.filter(phone=phone).exists():
            messages.error(request, 'The phone number is registered with another account/user.')
            return redirect('auth_signup_s')

        if User.objects.filter(email=email).exists():
            messages.error(request, 'Email is already taken.')
            return redirect('auth_signup_s')

        if password != confirm_password:
            messages.error(request, 'Passwords do not match.')
            return redirect('auth_signup_s')

        phone_number_pattern = r'^(\+\d{1,3})?\d{9}$'
        if not re.match(phone_number_pattern, phone):
            messages.error(request, 'Phone number should be in the format e.g. +254XXXXXXXXX.')
            return redirect('auth_signup_s')

        try:
            with transaction.atomic():
                # ------------------------------------------------------
                # CREATE USER & PROFILE
                # ------------------------------------------------------
                user = User.objects.create_user(
                    username=email,
                    email=email,
                    password=password,
                    first_name=first_name,
                    last_name=last_name,
                )
                user.is_active = True
                user.save()

                user_profile = UserProfile.objects.create(
                    user=user,
                    phone=phone,
                    verification_token=generate_verification_token(),
                    is_unknown=False,
                    is_active=True,
                    is_verified=False,
                    is_property_seeker=True,
                    is_manager=False,
                    is_writer=False,
                )

                # ------------------------------------------------------
                # SEND VERIFICATION EMAIL INSIDE THE ATOMIC BLOCK
                # ------------------------------------------------------
                # If there's an SSL/cert error, it will raise an exception,
                # thus rolling back user & profile creation automatically.
                
                # self._send_verification_email(request, user_profile, first_name, last_name)

                # ------------------------------------------------------
                # LOG ACTIVITY ONLY IF EVERYTHING ABOVE SUCCEEDS
                # (i.e., no exceptions for user/profile creation or email)
                # ------------------------------------------------------
                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                log_activity(
                    user,
                    'Account Creation Success',
                    f'User {first_name} {last_name}, {email}, created an account at {timezone.now()}',
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                

        except Exception as e:
            """
            If ANY exception occurs Django rolls back the entire
            transaction. That means user and user_profile won't remain
            in the DB.
            """
            messages.error(request, f"An error occurred: {e}. Your account was not created.")
            
            # Log the error (separately from "Signup" success).
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,
                'Account Creation Error',
                f'Error during signup transaction: {e}',
                ip_address=ip_address,
                user_agent=user_agent,
            )
            

            return redirect("auth_signup_s")

        # 3) If no exception was raised, everything was committed successfully
        # messages.success(request, "Registration successful. Please check your email for verification.")
        messages.success(request, "Registration successful. Please Proceed to Login.")
        # return redirect("wait_screen")
        return redirect("auth_signin")

    def _get_context_data(self, request):
        """
        Fetch data needed for the template in a single place.
        """
        webdata = WebData.objects.first()
        latest_privacy_policy = None
        latest_terms_and_conditions = None
        if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
        if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)

        latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]

        return {
            'webdata': webdata,
            'latest_blogs': latest_blogs,
            'latest_privacy_policy': latest_privacy_policy,
            'latest_terms_and_conditions': latest_terms_and_conditions,
        }

    def _send_verification_email(self, request, user_profile, first_name, last_name):
        """
        Throw an exception to trigger rollback if email sending fails.
        """
        webdata = WebData.objects.first()
        if not webdata:
            raise ValueError("WebData not found. Cannot send email.")

        verification_url = request.build_absolute_uri(
            reverse_lazy('verify_email', kwargs={'token': user_profile.verification_token})
        )

        latest_privacy_policy = None
        if PrivacyPolicy.objects.exists():
            latest_privacy_policy = request.build_absolute_uri(
                PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
            )
        latest_terms_and_conditions = None
        if TermsAndConditions.objects.exists():
            latest_terms_and_conditions = request.build_absolute_uri(
                TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
            )

        email_subject = 'Kindly Finish Setting Up Your New Account'
        email_context = {
            'verification_url': verification_url,
            'first_name': first_name,
            'last_name': last_name,
            'Organization': webdata.name,
            'About_Organization': webdata.about_description,
            'latest_privacy_policy': latest_privacy_policy,
            'latest_terms_and_conditions': latest_terms_and_conditions,
        }
        email_body = render_to_string('frontend/components/Emails/verification_email.html', email_context)

        # Send verification email using Resend
        send_html_email(
            to_email=user_profile.user.email,
            subject=email_subject,
            html_content=email_body,
            from_email=settings.DEFAULT_FROM_EMAIL
        )
        
        

class WriterSignupView(View):
    template_name = 'frontend/auth/forms/WriterSignUp.html'
    
    def get(self, request):
        """
        Handle the GET request - show the signup form.
        """
        context = self._get_context_data(request)
        return render(request, self.template_name, context)

    def post(self, request):
        # Extract form data
        first_name = request.POST.get('first_name')
        last_name = request.POST.get('last_name')
        phone = request.POST.get('phone')
        email = request.POST.get('email')
        password = request.POST.get('password')
        bio = request.POST.get('bio')
        confirm_password = request.POST.get('confirm_password')

        # Basic validations...
        if UserProfile.objects.filter(phone=phone).exists():
            messages.error(request, 'The phone number is registered with another account/user.')
            return redirect('auth_signup_Writer')
        
        if User.objects.filter(email=email).exists():
            messages.error(request, 'Email is already taken.')
            return redirect('auth_signup_Writer')

        if password != confirm_password:
            messages.error(request, 'Passwords do not match.')
            return redirect('auth_signup_Writer')

        phone_number_pattern = r'^(\+\d{1,3})?\d{9}$'
        if not re.match(phone_number_pattern, phone):
            messages.error(request, 'Phone number should be in the format e.g. +254XXXXXXXXX.')
            return redirect('auth_signup_Writer')

        try:
            with transaction.atomic():
                # ------------------------------------------------------
                # CREATE USER & PROFILE
                # ------------------------------------------------------
                user = User.objects.create_user(
                    username=email,
                    email=email,
                    password=password,
                    first_name=first_name,
                    last_name=last_name,
                )
                user.is_active = True
                user.save()

                user_profile = UserProfile.objects.create(
                    user=user,
                    phone=phone,
                    bio=bio,
                    verification_token=generate_verification_token(),
                    is_unknown=False,
                    is_active=True,
                    is_verified=False,
                    is_property_owner=False,
                    is_manager=False,
                    is_writer=True,
                )

                # ------------------------------------------------------
                # SEND VERIFICATION EMAIL INSIDE THE ATOMIC BLOCK
                # ------------------------------------------------------
                
                # self._send_verification_email(request, user_profile, first_name, last_name)

                
                
                # ------------------------------------------------------
                # LOG ACTIVITY ONLY IF EVERYTHING ABOVE SUCCEEDS
                # ------------------------------------------------------
                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                log_activity(
                    user,
                    'Account Creation Success',
                    f'User {first_name} {last_name}, {email}, created an account at {timezone.now()}',
                    ip_address=ip_address,
                    user_agent=user_agent,
                )

        except Exception as e:
            """
            If ANY exception occurs Django rolls back the entire
            transaction.
            """
            messages.error(request, f"An error occurred: {e}. Your account was not created.")
            
            # Log the error (separately from "Signup" success).
            log_activity(
                None,
                'Account Creation Error',
                f'Error during signup transaction: {e}',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )

            return redirect("auth_signup_Writer")

        # 3) If no exception was raised, everything was committed successfully
        # messages.success(request, "Registration successful. Please check your email for verification.")
        messages.success(request, "Registration successful. Proceed to Login.")
        # return redirect("wait_screen")
        return redirect("auth_signin")


    def _get_context_data(self, request):
        """
        Fetch data needed for the signup template (privacy policy, T&C, webdata, etc.).
        """
        webdata = WebData.objects.first()

        latest_privacy_policy = None
        if PrivacyPolicy.objects.exists():
            latest_privacy_policy = request.build_absolute_uri(
                PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
            )

        latest_terms_and_conditions = None
        if TermsAndConditions.objects.exists():
            latest_terms_and_conditions = request.build_absolute_uri(
                TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
            )

        latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]

        return {
            'webdata': webdata,
            'latest_blogs': latest_blogs,
            'latest_privacy_policy': latest_privacy_policy,
            'latest_terms_and_conditions': latest_terms_and_conditions,
        }
    
    def _send_verification_email(self, request, user_profile, first_name, last_name):
        """
        Sends the verification email via our database-configured EmailBackend.
        Throw an exception to trigger rollback if email sending fails.
        """
        webdata = WebData.objects.first()
        if not webdata:
            raise ValueError("No WebData found - cannot send email without config.")

        verification_url = request.build_absolute_uri(
            reverse_lazy('verify_email', kwargs={'token': user_profile.verification_token})
        )

        latest_privacy_policy = None
        if PrivacyPolicy.objects.exists():
            latest_privacy_policy = request.build_absolute_uri(
                PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
            )
        latest_terms_and_conditions = None
        if TermsAndConditions.objects.exists():
            latest_terms_and_conditions = request.build_absolute_uri(
                TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
            )

        email_subject = 'Kindly Finish Setting Up Your New Account'
        email_context = {
            'verification_url': verification_url,
            'first_name': first_name,
            'last_name': last_name,
            'Organization': webdata.name,
            'About_Organization': webdata.about_description,
            'latest_privacy_policy': latest_privacy_policy,
            'latest_terms_and_conditions': latest_terms_and_conditions,
        }
        email_body = render_to_string('frontend/components/Emails/verification_email.html', email_context)

        # Send verification email using Resend
        send_html_email(
            to_email=user_profile.user.email,
            subject=email_subject,
            html_content=email_body,
            from_email=settings.DEFAULT_FROM_EMAIL
        )
        
        log_activity(
            None,
            'Signup Verification Email Sent',
            f'Verification email sent to {user_profile.user.email}',
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
        )

class AuthOwnerSignupView(View):
    template_name = 'frontend/auth/forms/OwnerSignUp.html'
    
    def get(self, request):
        """
        Handle the GET request - show the signup form.
        """
        context = self._get_context_data(request)
        return render(request, self.template_name, context)

    def post(self, request):
        # Extract form data
        first_name = request.POST.get('first_name')
        last_name = request.POST.get('last_name')
        business_name = request.POST.get('business_name')
        national_id_number = request.POST.get('national_id_number')
        billing_address = request.POST.get('billing_address')
        phone = request.POST.get('phone')
        email = request.POST.get('email')
        password = request.POST.get('password')
        confirm_password = request.POST.get('confirm_password')
        national_id_image = request.FILES.get("national_id_image")
        subscription_choice = request.POST.get('subscription_choice', 'free').lower()

        # Basic validations...
        if UserProfile.objects.filter(phone=phone).exists():
            messages.error(request, 'The phone number is registered with another account/user.')
            return redirect('auth_signup_o')
        
        if UserProfile.objects.filter(business_name=business_name).exists():
            messages.error(request, 'The Business Name is registered with another account/user.')
            return redirect('auth_signup_o')
        
        if UserProfile.objects.filter(national_id_number=national_id_number).exists():
            messages.error(request, 'The National ID Number is registered with another account/user.')
            return redirect('auth_signup_o')

        if User.objects.filter(email=email).exists():
            messages.error(request, 'Email is already taken.')
            return redirect('auth_signup_o')

        if password != confirm_password:
            messages.error(request, 'Passwords do not match.')
            return redirect('auth_signup_o')

        phone_number_pattern = r'^(\+\d{1,3})?\d{9}$'
        if not re.match(phone_number_pattern, phone):
            messages.error(request, 'Phone number should be in the format e.g. +254XXXXXXXXX.')
            return redirect('auth_signup_o')

        try:
            with transaction.atomic():
                # ------------------------------------------------------
                # CREATE USER & PROFILE
                # ------------------------------------------------------
                user = User.objects.create_user(
                    username=email,
                    email=email,
                    password=password,
                    first_name=first_name,
                    last_name=last_name,
                )
                user.is_active = True
                user.save()

                user_profile = UserProfile.objects.create(
                    user=user,
                    phone=phone,
                    business_name=business_name,
                    national_id_number=national_id_number,
                    billing_address=billing_address,
                    national_id_image=national_id_image,
                    verification_token=generate_verification_token(),
                    is_unknown=False,
                    is_active=True,
                    is_verified=False,
                    is_property_owner=True,
                    is_manager=False,
                )

                # ------------------------------------------------------
                # SEND VERIFICATION EMAIL INSIDE THE ATOMIC BLOCK
                # ------------------------------------------------------
                
                # self._send_verification_email(request, user_profile, first_name, last_name)
                try:
                    # Try to get the selected subscription package
                    selected_package = SubscriptionPackage.objects.get(name=subscription_choice)
                except SubscriptionPackage.DoesNotExist:
                    selected_package = SubscriptionPackage.objects.get(name='free')
                    
                is_subscription_active = True if selected_package.name == 'free' else False
                
                UserSubscription.objects.create(
                    user=user_profile,
                    subscription_package=selected_package,
                    is_active=is_subscription_active,
                    
                    # Calculate end_date when the subscription is activated.
                )

                # ------------------------------------------------------
                # LOG ACTIVITY ONLY IF EVERYTHING ABOVE SUCCEEDS
                # ------------------------------------------------------
                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                log_activity(
                    user,
                    'Account Creation Success',
                    f'User {first_name} {last_name}, {email}, created an account at {timezone.now()}',
                    ip_address=ip_address,
                    user_agent=user_agent,
                )

        except Exception as e:
            """
            If ANY exception occurs Django rolls back the entire
            transaction.
            """
            messages.error(request, f"An error occurred: {e}. Your account was not created.")
            
            # Log the error (separately from "Signup" success).
            log_activity(
                None,
                'Account Creation Error',
                f'Error during signup transaction: {e}',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )

            return redirect("auth_signup_o")

        # 3) If no exception was raised, everything was committed successfully
        # messages.success(request, "Registration successful. Please check your email for verification.")
        messages.success(request, "Registration successful. Proceed to Login.")
        # return redirect("wait_screen")
        return redirect("auth_signin")


    def _get_context_data(self, request):
        """
        Fetch data needed for the signup template (privacy policy, T&C, webdata, etc.).
        """
        webdata = WebData.objects.first()

        latest_privacy_policy = None
        if PrivacyPolicy.objects.exists():
            latest_privacy_policy = request.build_absolute_uri(
                PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
            )

        latest_terms_and_conditions = None
        if TermsAndConditions.objects.exists():
            latest_terms_and_conditions = request.build_absolute_uri(
                TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
            )

        latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
        subscription_packages = SubscriptionPackage.objects.filter(name__in=['free', 'standard', 'premium'])

        return {
            'webdata': webdata,
            'latest_blogs': latest_blogs,
            'subscription_packages': subscription_packages,
            'latest_privacy_policy': latest_privacy_policy,
            'latest_terms_and_conditions': latest_terms_and_conditions,
        }

    def _send_verification_email(self, request, user_profile, first_name, last_name):
        """
        Sends the verification email via our database-configured EmailBackend.
        Throw an exception to trigger rollback if email sending fails.
        """
        webdata = WebData.objects.first()
        if not webdata:
            raise ValueError("No WebData found - cannot send email without config.")

        verification_url = request.build_absolute_uri(
            reverse_lazy('verify_email', kwargs={'token': user_profile.verification_token})
        )

        latest_privacy_policy = None
        if PrivacyPolicy.objects.exists():
            latest_privacy_policy = request.build_absolute_uri(
                PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
            )
        latest_terms_and_conditions = None
        if TermsAndConditions.objects.exists():
            latest_terms_and_conditions = request.build_absolute_uri(
                TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
            )

        email_subject = 'Kindly Finish Setting Up Your New Account'
        email_context = {
            'verification_url': verification_url,
            'first_name': first_name,
            'last_name': last_name,
            'Organization': webdata.name,
            'About_Organization': webdata.about_description,
            'latest_privacy_policy': latest_privacy_policy,
            'latest_terms_and_conditions': latest_terms_and_conditions,
        }
        email_body = render_to_string('frontend/components/Emails/verification_email.html', email_context)

        # Send verification email using Resend
        send_html_email(
            to_email=user_profile.user.email,
            subject=email_subject,
            html_content=email_body,
            from_email=settings.DEFAULT_FROM_EMAIL
        )
        
        

def merge_saved_properties(request):
    """
    Merge temporarily saved properties from the session into the user's saved_properties.
    """
    if not request.user.is_authenticated:
        return  # No action needed for unauthenticated users

    saved_properties_ids = request.session.get('saved_properties', [])
    if not saved_properties_ids:
        return  # Nothing to merge

    user_profile = request.user.userprofile
    merged = False  # Flag to track if any property was merged

    for prop_id in saved_properties_ids:
        try:
            property_obj = get_object_or_404(Property, id=prop_id)
            if property_obj not in user_profile.saved_properties.all():
                user_profile.saved_properties.add(property_obj)
                merged = True
        except Exception as e:
            print()
            log_activity(
                request.user,
                'Error merging property',
                f"Error merging property ID {prop_id}: {e}",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'unknown')
            )

    if merged:
        # Optionally inform the user via messages
        from django.contrib import messages
        messages.success(request, 'Your previously saved properties have been added to your favorites.')

    # Clear the session after merging
    request.session['saved_properties'] = []


def auth_signin(request):
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    webdata = WebData.objects.first()
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    
    if request.method == 'POST':
        email = request.POST.get('email')
        password = request.POST.get('password')

        try:
            user = User.objects.get(email=email)
        except User.DoesNotExist:
            messages.error(request, 'No user found with this email address.')
            return render(request, 'frontend/auth/forms/SignIn.html')

        if user.check_password(password):
            if user.is_active:
                auth_user = authenticate(request, username=email, password=password)
                login(request, auth_user)
                messages.success(request, 'Login successful.')
                
                merge_saved_properties(request)

                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                

                return redirect('Dashboard')
            else:
                messages.error(request, 'Your account is not active.')
        else:
            messages.error(request, 'Incorrect password.')

    context = {
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }

    return render(request, 'frontend/auth/forms/SignIn.html', context)

def auth_wait_screen(request):
    return render(request, 'frontend/auth/waitscreen.html')

@user_authenticated
def auth_logout(request):
    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    logout(request)
    messages.success(request, 'You have logged out successfully.')
    return redirect('home')

def resend_verification_email(request):
    if request.method == 'POST':
        email = request.POST.get('email')

        try:
            # Get user and profile
            user = User.objects.get(email=email)
            profile = UserProfile.objects.get(user=user)

            if user.is_active:
                messages.info(request, 'Your email has already been verified.')
                return redirect('auth_signin')

            # Generate the verification URL
            verification_url = request.build_absolute_uri(
                reverse_lazy('verify_email', kwargs={'token': profile.verification_token})
            )

            # Email content
            webdata = WebData.objects.first()
            latest_privacy_policy = None
            latest_terms_and_conditions = None
            # Check if Privacy Policy exists and build absolute URL
            if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
            # Check if Terms and Conditions exists and build absolute URL
            if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
            email_subject = 'Kindly Finish Setting Up Your New Account'
            email_context = {
                'verification_url': verification_url,
                'first_name': first_name,
                'last_name': last_name,
                'Organization': webdata.name,
                'About_Organization': webdata.about_description,
                'latest_privacy_policy': latest_privacy_policy,
                'latest_terms_and_conditions': latest_terms_and_conditions,
            }
            email_body = render_to_string('frontend/components/Emails/verification_email.html', email_context)
            try:
                # Send verification email using Resend
                send_html_email(
                    to_email=user_profile.user.email,
                    subject=email_subject,
                    html_content=email_body,
                    from_email=settings.DEFAULT_FROM_EMAIL
                )
                messages.success(request, 'Verification email has been sent. Please check your email.')
            except Exception as e:
                messages.error(request, 'Failed to send verification email. Please try again later.')
                print(f"Error sending verification email: {str(e)}")

            # Log success and provide feedback
            messages.success(request, 'Verification email has been resent. Please check your email.')

            # Log activity
            
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                user,
                'ResendVerificationEmail',
                f'User {user.first_name} {user.last_name} ({user.email}) resent verification email successfully at {timezone.now()}, to {email}',
                ip_address=ip_address,
                user_agent=user_agent,
            )

        except UserProfile.DoesNotExist:
            messages.error(request, 'No user with this email address.')

        except Exception as e:
            messages.error(request, f'Error resending verification email: {str(e)}')

    return redirect('wait_screen')

def verify_email(request, token):
    try:
        profile = UserProfile.objects.get(verification_token=token)
    except UserProfile.DoesNotExist:
        messages.error(request, 'Invalid verification token.')
        return redirect('auth_signin')

    if profile.user.is_active:
        messages.info(request, 'You have been verified and account is active. You may now Proceed.')
        return redirect('auth_signin')

    profile.user.is_active = True
    profile.is_active = True
    profile.is_verified = True
    
    messages.success(request, 'You have been verified and account is active. Proceed to login')
    profile.user.save()
    profile.save()
    
    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    log_activity(
        profile.user,
        'EmailVerification',
        f'User {profile.user.first_name} verified email, {profile.user.email}, successfully at {timezone.now()}',
        ip_address=ip_address,
        user_agent=user_agent,
    )

    return redirect('auth_signin')

@user_authenticated
def change_password(request):
    if request.method == 'POST':
        form = PasswordChangeForm(request.user, request.POST)
        if form.is_valid():
            try:
                user = form.save()
                update_session_auth_hash(request, user)
                messages.success(request, 'Your password was successfully updated!')
                
                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                log_activity(
                    user,
                    'Password Change Success',
                    f'{request.user.first_name} {request.user.last_name} {request.user.email} changed Password successfully at {timezone.now()}',
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                logout(request)
                messages.info(request, 'You have been logged out. Please sign in again with new credentials.')
                return redirect('auth_signin')
                
            except Exception as e:
                messages.error(request, f'Error changing password: {str(e)}')
                
                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                log_activity(
                    request.user,
                    'PasswordChangeFailed',
                    f'Failed password change attempt for user {request.user.first_name} {request.user.last_name} {request.user.email} at {timezone.now()}',
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
        else:
            
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'Error in {field}: {error}')

            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                request.user,
                'PasswordChangeFailed',
                f'Failed password change attempt for user {request.user.first_name} {request.user.last_name} {request.user.email} at {timezone.now()}',
                ip_address=ip_address,
                user_agent=user_agent,
            )
    else:
        form = PasswordChangeForm(request.user)

    return render(request, 'frontend/auth/forms/change_password.html', {'form': form})

class AuthEmailPasswordResetLinkView(View):
    template_name = 'frontend/auth/forms/email_password_reset_link_page.html'

    def get(self, request):
        return render(request, self.template_name)

    def post(self, request):
        email = request.POST.get('email')
        user = User.objects.filter(email=email).first()

        if user is not None:
            token_generator = PasswordResetTokenGenerator()
            token = token_generator.make_token(user)
            webdata = WebData.objects.first()
            latest_privacy_policy = None
            latest_terms_and_conditions = None
            # Check if Privacy Policy exists and build absolute URL
            if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
            # Check if Terms and Conditions exists and build absolute URL
            if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
            uidb64 = urlsafe_base64_encode(force_bytes(user.pk))
            reset_link = reverse('password_reset_confirm', kwargs={'uidb64': uidb64, 'token': token})
            reset_url = request.build_absolute_uri(reset_link)

            # Prepare context for the email template
            context = {
                'username': user.username,
                'reset_url': reset_url,
                'Organization': webdata.name,
                'email_support': settings.SUPPORT_EMAIL,
                'latest_privacy_policy': latest_privacy_policy,
                'latest_terms_and_conditions': latest_terms_and_conditions,
            }
            
            # Render HTML message for the email
            html_message = render_to_string('frontend/components/Emails/password_reset_email.html', context)
            subject = 'Password Reset'
            
            try:
                send_html_email(
                    to_email=email,
                    subject=subject,
                    html_content=html_message,
                    from_email=settings.DEFAULT_FROM_EMAIL
                )
                messages.success(request, 'Password reset email has been sent. Please check your email.')
            except Exception as e:
                messages.error(request, 'Failed to send password reset email. Please try again later.')
                print(f"Error sending password reset email: {str(e)}")

            messages.success(request, 'We have sent you an email with a link to reset your password.')
            
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                user,
                'Password Link Sent',
                f'Password Link Sent for user {user.first_name} {user.last_name}, {user.email} at {timezone.now()}',
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return redirect('auth_signin') 

        else:
            messages.error(request, 'User with this email does not exist.')

        return render(request, self.template_name)

def auth_password_reset_confirm(request, uidb64, token):
    try:
        uid = urlsafe_base64_decode(uidb64).decode()
        user = User.objects.get(pk=uid)
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    if user is not None and PasswordResetTokenGenerator().check_token(user, token):
        if request.method == 'POST':
            new_password1 = request.POST.get('new_password1')
            new_password2 = request.POST.get('new_password2')
            if new_password1 == new_password2:
                user.set_password(new_password1)
                user.save()
                user = authenticate(username=user.username, password=new_password1)
                login(request, user)
                messages.success(request, 'Your password has been successfully reset.')
                
                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                log_activity(
                    user,
                    'Password Reset has been Confirmed',
                    f'Password Reset for user {user.first_name} {user.last_name}, {user.email} at {timezone.now()}',
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                return redirect('Dashboard')
            else:
                messages.error(request, 'The two password fields didn\'t match.')
        return render(request, 'frontend/auth/forms/change_password.html')
    else:
        messages.error(request, 'Invalid password reset link.')
        return redirect('email_password_reset_link')


@user_authenticated
def reset_password(request):
    webdata = WebData.objects.first()
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
    
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    context = {
    "webdata": webdata,
    'latest_blogs': latest_blogs,
    'Policy_Link': latest_privacy_policy,
    'Terms_Link': latest_terms_and_conditions,
    }
    return render(request, 'frontend/auth/forms/reset_password.html',context)

@user_authenticated
def dashboard(request):
    # ----------------------------
    # 1. Global / shared data for all roles
    # ----------------------------
    webdata = WebData.objects.first()
    user_profile = request.user.userprofile
    latest_subscription = user_profile.subscription.order_by('-start_date').first()
    context = {
        "webdata": webdata,
        "user_profile": user_profile,
        'latest_subscription': latest_subscription,
        'current_datetime': timezone.now(),
    }

    # ----------------------------
    # 2. Data for Property Managers (or Admins)
    # ----------------------------
    if user_profile.is_manager:
        context["all_properties_value"] = Property.objects.aggregate(total_value=Sum('property_price'))['total_value'] or 0
        
        # Value of properties that are sold, leased, rented, or invested
        context["sold_properties_value"] = Property.objects.filter(is_sold=True).aggregate(total_value=Sum('property_price'))['total_value'] or 0

        context["leased_properties_value"] = Property.objects.filter(is_leased=True).aggregate(total_value=Sum('property_price'))['total_value'] or 0

        context["rented_properties_value"] = Property.objects.filter(is_rented=True).aggregate(total_value=Sum('property_price'))['total_value'] or 0

        context["invested_properties_value"] = Property.objects.filter(is_invested=True).aggregate(total_value=Sum('property_price'))['total_value'] or 0

        # Value of properties based on their status
        context["for_sale_properties_value"] = Property.objects.filter(property_status='for_sale').aggregate(total_value=Sum('property_price'))['total_value'] or 0

        context["for_rent_properties_value"] = Property.objects.filter(property_status='for_rent').aggregate(total_value=Sum('property_price'))['total_value'] or 0

        context["for_lease_properties_value"] = Property.objects.filter(property_status='for_lease').aggregate(total_value=Sum('property_price'))['total_value'] or 0

        context["for_investment_properties_value"] = Property.objects.filter(property_status='for_investment').aggregate(total_value=Sum('property_price'))['total_value'] or 0
        
        # --- Property counts ---
        context["all_properties"] = Property.objects.all().count()
        context["featured_properties"] = Property.objects.filter(is_featured=True).count()
        context["non_featured_properties"] = Property.objects.filter(is_featured=False).count()
        context["active_properties"] = Property.objects.filter(is_active=True).count()
        context["inactive_properties"] = Property.objects.filter(is_active=False).count()
        context["reported_properties"] = Property.objects.filter(is_reported=True).count()

        # --- User counts ---
        context["all_users"] = UserProfile.objects.all().count()
        context["property_seekers"] = UserProfile.objects.filter(is_property_seeker=True).count()
        context["property_owners"] = UserProfile.objects.filter(is_property_owner=True).count()
        context["managers"] = UserProfile.objects.filter(is_manager=True).count()
        context["writers"] = UserProfile.objects.filter(is_writer=True).count()
        context["unknown_users"] = UserProfile.objects.filter(is_unknown=True).count()

        # --- Blog counts ---
        context["total_blogs"] = Blog.objects.count()
        context["active_blogs"] = Blog.objects.filter(is_active=True).count()
        context["inactive_blogs"] = Blog.objects.filter(is_active=False).count()
        context["reported_blogs"] = Blog.objects.filter(is_reported=True).count()

        # --- Subscription counts and income ---
        context["all_subscriptions"] = UserSubscription.objects.all().count()
        context["active_subscriptions"] = UserSubscription.objects.filter(is_active=True).count()
        context["expired_subscriptions"] = UserSubscription.objects.filter(is_active=False).count()

        now = timezone.now()
        # Calculate income for subscriptions that started in the current month
        income_this_month = UserSubscription.objects.filter(
            start_date__year=now.year,
            start_date__month=now.month
        ).aggregate(total_income=Sum('subscription_package__price'))["total_income"] or 0
        context["income_this_month"] = income_this_month

        # Total income from subscriptions (across all time)
        income_total = UserSubscription.objects.aggregate(
            total_income=Sum('subscription_package__price')
        )["total_income"] or 0
        context["income_total"] = income_total

        # You can also include additional context (e.g., cities) if needed
        context["cities"] = City.objects.all().order_by("name")

    # ----------------------------
    # 3. Data for Blog Writers
    # ----------------------------
    if user_profile.is_writer:
        blogs = Blog.objects.filter(owner=user_profile)
        payment_history = user_profile.payments.all().order_by('-created_at')
        
        total_blogs = blogs.count()
        average_rating = user_profile.average_rating()
        total_active_blogs = blogs.filter(is_active=True).count()
        total_inactive_blogs = blogs.filter(is_active=False).count()
        total_views = BlogView.objects.filter(blog__owner=user_profile).count()
        total_reports = blogs.aggregate(total_reports=Sum('report_count'))['total_reports'] or 0

        now = timezone.now()

        first_blog = blogs.order_by('id').first()
        if first_blog:
            # Calculate months since the first blog; at least 1 to avoid division by zero.
            months_since_first_blog = max((now.date() - first_blog.created_at.date()).days // 30, 1)
            monthly_views = BlogView.objects.filter(
                blog__owner=user_profile,
                viewed_at__gte=now - timedelta(days=30)
            ).count()
            monthly_avg_views = monthly_views / months_since_first_blog
        else:
            monthly_avg_views = 0

        context.update({
            "blogs": blogs,
            "total_blogs": total_blogs,
            "total_active_blogs": total_active_blogs,
            "total_inactive_blogs": total_inactive_blogs,
            "total_reports": total_reports,
            "average_rating": average_rating,
            "total_views": total_views,
            "monthly_avg_views": round(monthly_avg_views, 2),
            "payment_history": payment_history,
        })

    # ----------------------------
    # 4. Data for Property Seekers
    # ----------------------------
    if user_profile.is_property_seeker:
        seeker_favorite_properties = user_profile.saved_properties.filter(is_active=True, is_reported=False)
        context.update({
            "seeker_favorite_properties": seeker_favorite_properties,
            "seeker_favorites_count": seeker_favorite_properties.count(),
        })

    # ----------------------------
    # 5. Data for Property Owners
    # ----------------------------
    if user_profile.is_property_owner:
        latest_subscription = user_profile.subscription.order_by('-pesapal_payment_date').first()
        owned_properties = user_profile.properties.all()
        owned_active_properties = owned_properties.filter(is_active=True)
        owned_inactive_properties = owned_properties.filter(is_active=False)
        owned_reported_properties = owned_properties.filter(is_reported=True)

        sold_agg = owned_properties.filter(is_sold=True).aggregate(total=Sum('property_price'))
        unsold_agg = owned_properties.filter(is_sold=False).aggregate(total=Sum('property_price'))
        combined_agg = owned_properties.aggregate(total=Sum('property_price'))
        owner_favorite_properties = user_profile.saved_properties.filter(is_active=True, is_reported=False)
        
        context.update({
            "latest_subscription": latest_subscription,
            "owned_properties": owned_properties,
            "owner_favorite_properties":owner_favorite_properties,
            "owner_favorites_count": owner_favorite_properties.count(),
            "owned_properties_count": owned_properties.count(),
            "owned_active_properties": owned_active_properties,
            "owned_active_properties_count": owned_active_properties.count(),
            "owned_inactive_properties": owned_inactive_properties,
            "owned_inactive_properties_count": owned_inactive_properties.count(),
            "owned_reported_properties": owned_reported_properties,
            "total_value_sold": sold_agg['total'] or 0,
            "total_value_unsold": unsold_agg['total'] or 0,
            "combined_value": combined_agg['total'] or 0,
            "current_datetime": timezone.now(),
        })

    return render(request, 'dashboard/dashboard.html', context)

@user_authenticated
def dashboard_all_blogs(request):
    if not user_is_manager(request.user):
        messages.error(request, "You are not authorized to view this page.")
        return redirect("Dashboard")
    
    webdata = WebData.objects.first()
    
    # The user profile is needed in all cases.
    user_profile = request.user.userprofile
    all_blogs = Blog.objects.all().order_by('-updated_at')
    page = request.GET.get('page', 1)
    paginator = Paginator(all_blogs, 10)
    all_blogs_page = paginator.get_page(page)

    # Prepare the context with global data
    context = {
        "webdata": webdata,
        "all_blogs": all_blogs_page,
        "user_profile": user_profile,
    }
    
    return render(request, 'dashboard/Components/User/dashboard/admin/all_blogs.html', context)

@user_authenticated
def dashboard_all_properties(request):
    if not user_is_manager(request.user):
        messages.error(request, "You are not authorized to view this page.")
        return redirect("Dashboard")
    
    webdata = WebData.objects.first()
    
    # The user profile is needed in all cases.
    user_profile = request.user.userprofile
    
    # Retrieve page numbers from GET parameters (default to page 1)
    active_page = int(request.GET.get('active_page', 1))
    reported_page = int(request.GET.get('reported_page', 1))
    featured_page = int(request.GET.get('featured_page', 1))
    closed_page = int(request.GET.get('closed_page', 1))
    new_page = int(request.GET.get('new_page', 1))

    # Build querysets for each category without slicing so that pagination works correctly
    active_properties = Property.objects.filter(
        is_active=True, is_reported=False, is_sold=False,
        is_leased=False, is_rented=False, is_invested=False
    ).order_by('-updated_at')

    reported_properties = Property.objects.filter(is_reported=True).order_by('-updated_at')

    featured_properties = Property.objects.filter(
        is_featured=True, is_reported=False, is_sold=False,
        is_leased=False, is_rented=False, is_invested=False
    ).order_by('-updated_at')

    closed_properties = Property.objects.filter(
        Q(is_active=False) | Q(is_sold=True) | Q(is_leased=True) | Q(is_rented=True) | Q(is_invested=True)
    ).order_by('-updated_at')

    new_properties = Property.objects.filter(
        is_active=False, is_sold=False, is_leased=False,
        is_rented=False, is_invested=False
    ).order_by('-updated_at')

    # Helper function to paginate any queryset
    def paginate_queryset(queryset, page_number, per_page=10):
        paginator = Paginator(queryset, per_page)
        return paginator.get_page(page_number)

    # Paginate each category
    active_properties_page = paginate_queryset(active_properties, active_page)
    reported_properties_page = paginate_queryset(reported_properties, reported_page)
    featured_properties_page = paginate_queryset(featured_properties, featured_page)
    closed_properties_page = paginate_queryset(closed_properties, closed_page)
    new_properties_page = paginate_queryset(new_properties, new_page)

    # If the request is AJAX, return JSON for the requested category only
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        category = request.GET.get('category')
        page_obj = None

        if category == "active":
            page_obj = active_properties_page
        elif category == "reported":
            page_obj = reported_properties_page
        elif category == "featured":
            page_obj = featured_properties_page
        elif category == "closed":
            page_obj = closed_properties_page
        elif category == "new":
            page_obj = new_properties_page

        if page_obj is not None:
            return JsonResponse({
                'properties': [
                    {
                        'id': prop.id,
                        'title': prop.property_name,
                        'updated_at': prop.updated_at.strftime('%Y-%m-%d %H:%M:%S')
                    } for prop in page_obj
                ],
                'has_next': page_obj.has_next(),
                'has_previous': page_obj.has_previous(),
                'page_number': page_obj.number,
                'num_pages': page_obj.paginator.num_pages
            })


    # Prepare the context with global data
    context = {
        "webdata": webdata,
        "active_properties": active_properties_page,
        "reported_properties": reported_properties_page,
        "featured_properties": featured_properties_page,
        "closed_properties": closed_properties_page,
        "new_properties": new_properties_page,
        
        "user_profile": user_profile,
    }
    
    return render(request, 'dashboard/Components/User/dashboard/admin/all_properties.html', context)

@user_authenticated
def dashboard_all_users(request):
    if not user_is_manager(request.user):
        messages.error(request, "You are not authorized to view this page.")
        return redirect("Dashboard")
    
    webdata = WebData.objects.first()
    
    # The user profile is needed in all cases.
    user_profile = request.user.userprofile
    seekers_page_number = request.GET.get('seekers_page', 1)
    owners_page_number = request.GET.get('owners_page', 1)
    writers_page_number = request.GET.get('writers_page', 1)
    managers_page_number = request.GET.get('managers_page', 1)
    unknown_page_number = request.GET.get('unknown_page', 1)
    
    # Build querysets for each user type
    seekers_qs = UserProfile.objects.filter(
        is_property_seeker=True, is_property_owner=False,
        is_writer=False, is_manager=False, is_unknown=False
    ).order_by('-updated_at')

    owners_qs = UserProfile.objects.filter(
        is_property_owner=True, is_property_seeker=False,
        is_writer=False, is_unknown=False
    ).order_by('-updated_at')

    writers_qs = UserProfile.objects.filter(
        is_writer=True, is_property_seeker=False,
        is_property_owner=False, is_manager=False, is_unknown=False
    ).order_by('-updated_at')

    managers_qs = UserProfile.objects.filter(
        is_manager=True, is_property_seeker=False,
        is_property_owner=False, is_writer=False, is_unknown=False
    ).order_by('-updated_at')

    unknown_qs = UserProfile.objects.filter(
        is_unknown=True, is_property_seeker=False,
        is_property_owner=False, is_writer=False, is_manager=False
    ).order_by('-updated_at')
    
    # Define the number of items per page (adjust as needed)
    per_page = 10

    # Paginate each queryset
    seekers_page = Paginator(seekers_qs, per_page).get_page(seekers_page_number)
    owners_page = Paginator(owners_qs, per_page).get_page(owners_page_number)
    writers_page = Paginator(writers_qs, per_page).get_page(writers_page_number)
    managers_page = Paginator(managers_qs, per_page).get_page(managers_page_number)
    unknown_page = Paginator(unknown_qs, per_page).get_page(unknown_page_number)

    # Prepare the context with global data
    context = {
        "webdata": webdata,
        "seekers": seekers_page,
        "owners": owners_page,
        "writers": writers_page,
        "managers": managers_page,
        "unknown_users": unknown_page,
        
        "user_profile": user_profile,
    }
    
    return render(request, 'dashboard/Components/User/dashboard/admin/all_users.html', context)



@user_authenticated
def create_payment(request, writer_slug):
    # Only superusers or managers may record payments
    if not (request.user.is_superuser or (hasattr(request.user, 'userprofile') and request.user.userprofile.is_manager)):
        messages.error(request, 'You do not have permission to perform this action.')
        return redirect('Dashboard')
    
    user = request.user
    webdata = WebData.objects.first()
    
    # Get the writer using the slug
    writer = get_object_or_404(UserProfile, slug=writer_slug, is_writer=True)
    
    if request.method == 'POST':
        ip_address = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')
        
        try:
            amount = request.POST.get('amount')
            payment_date = request.POST.get('payment_date')
            payment_method = request.POST.get('payment_method')
            payment_reference = request.POST.get('payment_reference')
            payment_support_document = request.FILES.get('payment_support_document')

            # Validate required fields
            if not all([amount, payment_reference, payment_support_document, payment_method]):
                raise ValueError("All required fields must be filled.")

            # Validate amount
            amount = int(amount)
            if amount <= 0:
                raise ValueError("Amount must be a positive integer.")

            # Check unique payment reference
            if PaymentHistory.objects.filter(payment_reference=payment_reference).exists():
                raise ValueError("Payment reference must be unique.")

            # Create the payment record
            payment = PaymentHistory(
                writer=writer,
                amount=amount,
                is_confirmed=False,
                # is_sent=True,
                payment_status='pending',
                payment_made_by=request.user,
                payment_method=payment_method,
                payment_reference=payment_reference,
                payment_support_document=payment_support_document,
                payment_date=payment_date or timezone.now().date(),
            )
            payment.save()
            
            # Send notification email to the writer
            subject = "Payment Processed Successfully"
            message = (
                f"A payment of KES {amount} has been processed successfully for your account. "
                "Please log in to your dashboard to confirm the payment."
            )
            recipient_email = writer.user.email  # Email sent to the writer
            send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [recipient_email], fail_silently=False)


            messages.success(request, "Payment entry added successfully.")
            log_activity(
                request.user,
                'Payment Created',
                f"Payment of KES {amount} to {writer.user.email} (Ref: {payment_reference})",
                ip_address=ip_address,
                user_agent=user_agent
            )
            return redirect('Dashboard')

        except UserProfile.DoesNotExist:
            messages.error(request, "Invalid writer selected.")
        except ValueError as e:
            messages.error(request, str(e))
        except ValidationError as e:
            messages.error(request, ", ".join(e.messages))
        except Exception as e:
            log_activity(
                request.user,
                'Payment Creation Error',
                f"Error: {str(e)}",
                ip_address=ip_address,
                user_agent=user_agent
            )
            messages.error(request, "An error occurred. Please try again.")
        
        return redirect('create_payment', writer_slug=writer_slug)
    
    else:
        payment_methods = PaymentHistory.PAYMENT_METHOD_CHOICES
        context = {
            "webdata": webdata,
            "writer": writer,
            "payment_methods": payment_methods,
        }
        return render(request, 'dashboard/Components/Blog/create_payment.html', context)

@user_authenticated
def confirm_payment(request, payment_id):
    try:
        payment = get_object_or_404(PaymentHistory, pk=payment_id)
        ip_address = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')
        
        if payment.writer != request.user.userprofile:
            messages.error(request, "You are not authorized to confirm this payment.")
            return redirect('Dashboard')

        if payment.payment_status != 'pending' or payment.is_confirmed:
            messages.error(request, "Payment is already confirmed.")
            return redirect('Dashboard')

        # Check available earnings
        current_available = payment.writer.available_earnings()
        if current_available < payment.amount:
            messages.error(request, f"Insufficient earnings (KES {current_available}).")
            return redirect('Dashboard')

        # Confirm payment
        payment.payment_status = 'confirmed'
        payment.is_confirmed = True
        payment.save()

        messages.success(request, "Payment confirmed successfully.")
        log_activity(
            request.user,
            'Payment Confirmed',
            f"Payment #{payment.payment_reference} confirmed by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        return redirect('Dashboard')

    except Exception as e:
        log_activity(
            request.user,
            'Payment Confirmation Error',
            f"Error: {str(e)}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        messages.error(request, "Failed to confirm payment.")
        return redirect('Dashboard')

@login_required
@require_POST
def toggle_manager_role(request, user_slug):
    try:
        user_profile = get_object_or_404(UserProfile, slug=user_slug)
        active_value = request.POST.get('active', 'false').lower() == 'true'
        
        if active_value:
            # Assign manager role and remove other roles.
            user_profile.is_manager = True
            user_profile.is_writer = False
            user_profile.is_property_owner = False
            user_profile.is_property_seeker = False
            user_profile.is_unknown = False
        else:
            # Remove manager role and set as property seeker.
            user_profile.is_manager = False
            user_profile.is_property_seeker = True
            user_profile.is_writer = False
            user_profile.is_property_owner = False
            user_profile.is_unknown = False
        
        user_profile.save()
        messages.success(
            request, 
            f"User {user_profile.user.get_full_name()}'s roles updated successfully."
        )
    except Exception as e:
        messages.error(request, f"An error occurred while updating roles: Kindly Try again later.")
        log_activity(
            request.user,
            "User Role Update Error",
            f"{request.user.get_full_name()} encountered an error while updating roles for {user_profile.user.get_full_name() if 'user_profile' in locals() else 'an unknown user'}: {e}",
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown')
        )
    return redirect('dashboard_all_users')
    
@login_required
def download_property_data(request):
    """
    Allows a property seeker to download a CSV file of their favorite properties
    OR a property owner to download a CSV file containing both owned properties 
    and favorite properties.
    """
    user_profile = request.user.userprofile
    
    # Create the HTTP response with CSV headers
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = 'attachment; filename="property_data.csv"'
    
    # Prepare a CSV writer
    writer = csv.writer(response)

    # --- Handle PROPERTY OWNER scenario (Owned + Favorites) ---
    if user_profile.is_property_owner:
        # -------------------------
        # 1) OWNED PROPERTIES
        # -------------------------
        owned_properties = user_profile.properties.select_related('city').all()
        
        # Header row for owned properties
        writer.writerow(["Owned Properties"])
        writer.writerow([
            'Property Name',
            'Status',
            'Price',
            'Currency',
            'Location',
            'City',
            'Owner Full Name',
            'Owner Phone',
            'Owner Email',
        ])
        
        for prop in owned_properties:
            writer.writerow([
                prop.property_name,
                prop.property_status,
                prop.property_price,
                prop.property_currency,
                prop.location or "N/A",
                prop.city.name if prop.city else "N/A",
                f"{prop.owner.user.first_name} {prop.owner.user.last_name}",
                f"{prop.owner.phone}",
                prop.owner.user.email,
            ])
        
        # Blank line for readability
        writer.writerow([])
        
        # -------------------------
        # 2) FAVORITE PROPERTIES (as an owner, you can also have saved_properties)
        # -------------------------
        favorite_properties = user_profile.saved_properties.filter(is_active=True,is_reported=False).select_related('city', 'owner__user')


        writer.writerow(["Favorite Properties"])
        writer.writerow([
            'Property Name',
            'Status',
            'Price',
            'Currency',
            'Location',
            'City',
            'Property Owner Full Name',
            'Property Owner Phone',
            'Property Owner Email',
        ])

        for prop in favorite_properties:
            writer.writerow([
                prop.property_name,
                prop.property_status,
                prop.property_price,
                prop.property_currency,
                prop.location or "N/A",
                prop.city.name if prop.city else "N/A",
                f"{prop.owner.user.first_name} {prop.owner.user.last_name}",
                prop.owner.phone,
                prop.owner.user.email,
            ])

    # --- Handle PROPERTY SEEKER scenario (Favorites only) ---
    elif user_profile.is_property_seeker:
        # Header row for favorite properties
        writer.writerow(["Favorite Properties"])
        writer.writerow([
            'Property Name',
            'Status',
            'Price',
            'Currency',
            'Location',
            'City',
            'Property Owner Full Name',
            'Property Owner Phone',
            'Property Owner Email',
        ])
        
        favorite_properties = user_profile.saved_properties.filter(is_active=True,is_reported=False).select_related('city', 'owner__user')
        
        
        for prop in favorite_properties:
            writer.writerow([
                prop.property_name,
                prop.property_status,
                prop.property_price,
                prop.property_currency,
                prop.location or "N/A",
                prop.city.name if prop.city else "N/A",
                f"{prop.owner.user.first_name} {prop.owner.user.last_name}",
                prop.owner.phone,
                prop.owner.user.email,
            ])
    else:
        # If the user is_unknown or does not fit either role
        writer.writerow(['No data available for this user profile.'])
    return response


@user_authenticated
@login_required
def add_listings(request):
    user = request.user
    user_profile = user.userprofile
    webdata = WebData.objects.first()
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]


    # Get necessary data for dropdowns and options
    property_type_choices = Property.PROPERTY_TYPES
    property_status_choices = Property.PROPERTY_STATUSES
    property_currency_choices = Property._meta.get_field('property_currency').choices
    property_rate_choices = Property._meta.get_field('property_rate').choices
    property_tag_choices = Property.PROPERTY_TAGS
    cities = City.objects.all().order_by("name")
    amenities = Amenity.objects.all()
    
    # Get choices for the new fields
    landlord_type_choices = Property._meta.get_field('landlord_type').choices
    water_source_choices = Property._meta.get_field('water_source').choices
    gate_watchman_choices = Property._meta.get_field('gate_watchman').choices
    parking_type_choices = Property._meta.get_field('parking_type').choices

    
    def safe_int(value, default=0):
        try:
            return int(value) if value else default
        except (ValueError, TypeError):
            return default
    
    def safe_decimal(value, default=None):
        try:
            return Decimal(value) if value else default
        except (ValueError, InvalidOperation, TypeError):
            return default
    
    def truncate_field(value, max_length):
        """Truncate a string to max_length characters"""
        if value and len(value) > max_length:
            return value[:max_length]
        return value

    if request.method == "POST":
        # SERVER-SIDE DUPLICATE PREVENTION: Block submissions within 5 seconds of each other
        import time
        last_submission_time = request.session.get('last_property_submission_time', 0)
        current_time = time.time()
        
        if current_time - last_submission_time < 5:  # 5 second window
            logging.warning(f"[DUPLICATE BLOCKED] Property submission blocked - too soon after previous. User: {user.username}, Time diff: {current_time - last_submission_time:.2f}s")
            messages.warning(request, "Your property was already submitted. Please check your listings.")
            return redirect("Dashboard")
        
        # Mark the start of this submission
        request.session['last_property_submission_time'] = current_time
        request.session.modified = True
        
        try:
            # Collect required fields from the POST data using the correct names from the HTML
            property_name = request.POST.get("property_name")
            property_type = request.POST.get("property_type")
            property_status = request.POST.get("property_status")
            property_currency = request.POST.get("property_currency")
            property_price = request.POST.get("property_price")
            property_rate = request.POST.get("property_rate")
            property_tag = request.POST.get("property_tag")
            # Get the city ID using the HTML select name
            city_id = request.POST.get("city")
            # Use the field name as in the HTML for the brief description
            property_brief_description = request.POST.get("property_brief_description")
            property_detailed_description = request.POST.get("property_detailed_description")
            
            property_rooms = safe_int(request.POST.get("property_rooms", 0))
            property_balcony = safe_int(request.POST.get("property_balcony", 0))
            property_beds = safe_int(request.POST.get("property_beds", 0))
            property_baths = safe_int(request.POST.get("property_baths", 0))
            bedrooms_ensuite = safe_int(request.POST.get("bedrooms_ensuite", 0))
            property_area_sqft = safe_int(request.POST.get("property_area_sqft", 0))
            
            location = request.POST.get("location")
            landmark = request.POST.get("landmark")
            property_amenities = request.POST.getlist("property_amenities")
            
            # New fields with proper truncation for CharField fields
            youtube_url = request.POST.get("youtube_url")
            latitude = safe_decimal(request.POST.get("latitude"))
            longitude = safe_decimal(request.POST.get("longitude"))
            pets_allowed = request.POST.get("pets_allowed") == "on"
            is_gated = request.POST.get("is_gated") == "on"
            distance_from_tarmac = safe_int(request.POST.get("distance_from_tarmac"), None)
            distance_from_matatu_stage = safe_int(request.POST.get("distance_from_matatu_stage"), None)
            average_minutes_walking = safe_int(request.POST.get("average_minutes_walking"), None)
            bodaboda_charge = safe_int(request.POST.get("bodaboda_charge"), None)
            water_charges_per_unit = safe_int(request.POST.get("water_charges_per_unit"), None)
            number_of_floors = safe_int(request.POST.get("number_of_floors"), None)
            
            # Truncate fields to their max_length
            wifi_providers = truncate_field(request.POST.get("wifi_providers"), 255)
            landlord_type = request.POST.get("landlord_type")
            landlord_agent_name = truncate_field(request.POST.get("landlord_agent_name"), 100)
            master_bedroom_bed_size = request.POST.get("master_bedroom_bed_size")
            landlord_agent_phone = truncate_field(request.POST.get("landlord_agent_phone"), 15)
            water_source = request.POST.get("water_source")
            gate_watchman = request.POST.get("gate_watchman")
            parking_type = request.POST.get("parking_type")
            
            property_image_cover = request.FILES.get("property_image_cover")
            gallery_images = request.FILES.getlist("gallery_images")[:10]
            gallery_videos = request.FILES.getlist("gallery_videos")

            # Server-side video size validation (100 MB per file)
            VIDEO_SIZE_LIMIT = 250 * 1024 * 1024  # 250 MB
            for video in gallery_videos:
                if video.size > VIDEO_SIZE_LIMIT:
                    messages.error(request, f"Video '{video.name}' exceeds the 250 MB limit. Please upload a smaller file.")
                    return redirect("Dashboard")

            # Validate required fields
            if not all([property_name, property_type, property_status, property_currency, property_price, 
                        property_rate, property_tag, city_id, property_brief_description, property_detailed_description,
                        property_image_cover]):
                messages.error(request, "All required fields must be filled. Please complete the form.")
                return redirect("Dashboard")

            # Validate city based on the provided city_id
            try:
                city = City.objects.get(id=city_id)
            except City.DoesNotExist:
                messages.error(request, "Selected city does not exist.")
                return redirect("Dashboard")

            # Check if user has active paid subscription BEFORE creating property
            paid_subscription = user_profile.subscription.filter(
                subscription_package__price__gt=0, is_active=True
            ).first()
            is_featured = True if paid_subscription else False

            # --- Create and save the property instance in a single transaction ---
            with transaction.atomic():
                property_instance = Property(
                    owner=user_profile,
                    property_name=property_name,
                    property_type=property_type,
                    property_status=property_status,
                    property_currency=property_currency,
                    property_price=property_price,
                    property_rate=property_rate,
                    property_tag=property_tag,
                    property_rooms=property_rooms,
                    property_balcony=property_balcony,
                    property_beds=property_beds,
                    property_baths=property_baths,
                    bedrooms_ensuite=bedrooms_ensuite,
                    property_area_sqft=property_area_sqft,
                    property_brief_description=property_brief_description,
                    property_detailed_description=property_detailed_description,
                    location=location,
                    city=city,
                    landmark=landmark,
                    property_image_cover=property_image_cover,
                    youtube_url=youtube_url,
                    latitude=latitude,
                    longitude=longitude,
                    pets_allowed=pets_allowed,
                    is_gated=is_gated,
                    distance_from_tarmac=distance_from_tarmac,
                    distance_from_matatu_stage=distance_from_matatu_stage,
                    average_minutes_walking=average_minutes_walking,
                    bodaboda_charge=bodaboda_charge,
                    water_charges_per_unit=water_charges_per_unit,
                    number_of_floors=number_of_floors,
                    wifi_providers=wifi_providers,
                    landlord_type=landlord_type,
                    landlord_agent_name=landlord_agent_name,
                    master_bedroom_bed_size=master_bedroom_bed_size,
                    landlord_agent_phone=landlord_agent_phone,
                    water_source=water_source,
                    gate_watchman=gate_watchman,
                    parking_type=parking_type,
                    is_featured=is_featured,  # Set featured status before save
                )
                # Save the property instance ONCE (this assigns an ID)
                property_instance.save()

                # --- Now add amenities to the many-to-many field ---
                for amenity_id in property_amenities:
                    try:
                        amenity = Amenity.objects.get(id=amenity_id)
                        property_instance.property_amenities.add(amenity)
                    except Amenity.DoesNotExist:
                        continue

                # --- Add gallery images ---
                for image in gallery_images:
                    gallery_obj = PropertyGallery.objects.create(image=image)
                    property_instance.property_gallery.add(gallery_obj)
                    
                for video in gallery_videos:
                    gallery_obj = PropertyVideo.objects.create(video=video)
                    property_instance.property_video_gallery.add(gallery_obj)

            # Success message and logging
            messages.success(request, "Your Property has been added successfully and is waiting for review.")
            log_activity(
                user,
                "Property Added",
                f"{user.get_full_name()} added a new property '{property_name}' successfully.",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown')
            )
            # notify_support(user, "Added", "Property", property_name, webdata)
            return redirect(reverse("manager_property_detail", args=[property_instance.slug]))

        except Exception as e:
            # Log error and notify the user with more details
            error_message = str(e)
            messages.error(request, f"An error occurred while adding the property. Please check your input and try again.")
            log_activity(
                user,
                "Property Addition Failed",
                f"{user.get_full_name()} encountered an error while adding a property: {e}.",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown')
            )
            return redirect("Dashboard")
    

    # Render context for the form
    context = {
        "webdata": webdata,
        "property_type_choices": property_type_choices,
        "property_status_choices": property_status_choices,
        "property_currency_choices": property_currency_choices,
        "property_rate_choices": property_rate_choices,
        "property_tag_choices": property_tag_choices,
        "latest_blogs": latest_blogs,
        "cities": cities,
        "amenities": amenities,
        "landlord_type_choices": landlord_type_choices,
        "water_source_choices": water_source_choices,
        "gate_watchman_choices": gate_watchman_choices,
        "parking_type_choices": parking_type_choices,
    }
    return render(request, "dashboard/Components/listings/add_listing.html", context)


@login_required
def update_listing(request, slug):
    user = request.user
    user_profile = user.userprofile
    webdata = WebData.objects.first()
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    
    # Attempt to fetch the property instance belonging to the current user using the slug
    try:
        property_instance = Property.objects.get(slug=slug, owner=user_profile)
    except Property.DoesNotExist:
        messages.error(request, "Property not found or you are not authorized to edit it.")
        return redirect("Dashboard")

    # Get data for dropdowns and choices
    property_type_choices = Property.PROPERTY_TYPES
    property_status_choices = Property.PROPERTY_STATUSES
    property_currency_choices = Property._meta.get_field('property_currency').choices
    property_rate_choices = Property._meta.get_field('property_rate').choices
    property_tag_choices = Property.PROPERTY_TAGS
    cities = City.objects.all().order_by("name")
    amenities = Amenity.objects.all()
    
    # Get choices for the new fields
    landlord_type_choices = Property._meta.get_field('landlord_type').choices
    water_source_choices = Property._meta.get_field('water_source').choices
    gate_watchman_choices = Property._meta.get_field('gate_watchman').choices
    parking_type_choices = Property._meta.get_field('parking_type').choices

    
    def safe_int(value, default=0):
        try:
            return int(value) if value else default
        except (ValueError, TypeError):
            return default
    
    def safe_decimal(value, default=None):
        try:
            return Decimal(value) if value else default
        except (ValueError, InvalidOperation, TypeError):
            return default
    
    def truncate_field(value, max_length):
        """Truncate a string to max_length characters"""
        if value and len(value) > max_length:
            return value[:max_length]
        return value

    if request.method == "POST":
        try:
            # Collect required fields from POST data
            property_name = request.POST.get("property_name", "").strip()
            property_type = request.POST.get("property_type", "").strip()
            property_status = request.POST.get("property_status", "").strip()
            property_currency = request.POST.get("property_currency", "").strip()
            property_price = request.POST.get("property_price", "").strip()
            property_rate = request.POST.get("property_rate", "").strip()
            property_tag = request.POST.get("property_tag", "").strip()
            # Use "city" as defined in the HTML form
            city_id = request.POST.get("city")
            property_brief_description = request.POST.get("property_brief_description", "").strip()
            property_detailed_description = request.POST.get("property_detailed_description", "").strip()
            
            property_rooms = safe_int(request.POST.get("property_rooms", 0))
            property_balcony = safe_int(request.POST.get("property_balcony", 0))
            property_beds = safe_int(request.POST.get("property_beds", 0))
            property_baths = safe_int(request.POST.get("property_baths", 0))
            bedrooms_ensuite = safe_int(request.POST.get("bedrooms_ensuite", 0))
            property_area_sqft = safe_int(request.POST.get("property_area_sqft", 0))
            
            location = request.POST.get("location", "").strip()
            landmark = request.POST.get("landmark", "").strip()
            property_amenities = request.POST.getlist("property_amenities")
            
            # New fields with proper truncation for CharField fields
            youtube_url = request.POST.get("youtube_url", "").strip()
            latitude = safe_decimal(request.POST.get("latitude"))
            longitude = safe_decimal(request.POST.get("longitude"))
            pets_allowed = request.POST.get("pets_allowed") == "on"
            is_gated = request.POST.get("is_gated") == "on"
            distance_from_tarmac = safe_int(request.POST.get("distance_from_tarmac"), None)
            distance_from_matatu_stage = safe_int(request.POST.get("distance_from_matatu_stage"), None)
            average_minutes_walking = safe_int(request.POST.get("average_minutes_walking"), None)
            bodaboda_charge = safe_int(request.POST.get("bodaboda_charge"), None)
            water_charges_per_unit = safe_int(request.POST.get("water_charges_per_unit"), None)
            number_of_floors = safe_int(request.POST.get("number_of_floors"), None)
            
            # Truncate fields to their max_length
            wifi_providers = truncate_field(request.POST.get("wifi_providers", "").strip(), 255)
            landlord_type = request.POST.get("landlord_type", "").strip()
            landlord_agent_name = truncate_field(request.POST.get("landlord_agent_name", "").strip(), 100)
            master_bedroom_bed_size = request.POST.get("master_bedroom_bed_size", "").strip()
            landlord_agent_phone = truncate_field(request.POST.get("landlord_agent_phone", "").strip(), 15)
            water_source = request.POST.get("water_source", "").strip()
            gate_watchman = request.POST.get("gate_watchman", "").strip()
            parking_type = request.POST.get("parking_type", "").strip()
            
            property_image_cover = request.FILES.get("property_image_cover")
            remove_ids = request.POST.getlist("remove_gallery_images")
            remove_vid_ids = request.POST.getlist("remove_gallery_videos")
            
            if remove_ids:
                for gallery_id in remove_ids:
                    try:
                        gallery = PropertyGallery.objects.get(id=gallery_id)
                        # Remove the image from the property's gallery and delete the gallery object.
                        property_instance.property_gallery.remove(gallery)
                        gallery.delete()
                    except PropertyGallery.DoesNotExist:
                        continue
                    
            
            if remove_vid_ids:
                for gallery_id in remove_vid_ids:
                    try:
                        gallery = PropertyVideo.objects.get(id=gallery_id)
                        # Remove the Video from the property's gallery and delete the gallery object.
                        property_instance.property_video_gallery.remove(gallery)
                        gallery.delete()
                    except PropertyVideo.DoesNotExist:
                        continue
                    
            current_gallery_count = property_instance.property_gallery.count()
            allowed_new = 10 - current_gallery_count
            gallery_images = request.FILES.getlist("gallery_images")[:max(0, allowed_new)]
            gallery_videos = request.FILES.getlist("gallery_videos")

            # Server-side video size validation (100 MB per file)
            VIDEO_SIZE_LIMIT = 250 * 1024 * 1024  # 250 MB
            for video in gallery_videos:
                if video.size > VIDEO_SIZE_LIMIT:
                    messages.error(request, f"Video '{video.name}' exceeds the 250 MB limit. Please upload a smaller file.")

                    return redirect("update_listing", slug=slug)

            # Validate that the required fields are provided
            required_fields = [
                property_name, property_type, property_status, property_currency,
                property_price, property_rate, property_tag, city_id,
                property_brief_description, property_detailed_description
            ]
            
            if any(field == "" for field in required_fields):
                messages.error(request, "All required fields must be filled. Please complete the form.")
                return redirect("update_listing", slug=slug)

            # Validate city
            try:
                city = City.objects.get(id=city_id)
            except City.DoesNotExist:
                messages.error(request, "Selected city does not exist.")
                return redirect("update_listing", slug=slug)

            # Update the property_instance fields
            property_instance.property_name = property_name
            property_instance.property_type = property_type
            property_instance.property_status = property_status
            property_instance.property_currency = property_currency
            property_instance.property_price = property_price
            property_instance.property_rate = property_rate
            property_instance.property_tag = property_tag
            property_instance.city = city
            property_instance.property_brief_description = property_brief_description
            property_instance.property_detailed_description = property_detailed_description
            property_instance.property_rooms = property_rooms
            property_instance.property_balcony = property_balcony
            property_instance.property_beds = property_beds
            property_instance.property_baths = property_baths
            property_instance.bedrooms_ensuite = bedrooms_ensuite
            property_instance.property_area_sqft = property_area_sqft
            property_instance.location = location
            property_instance.landmark = landmark
            property_instance.is_active = False
            
            # Update new fields
            property_instance.youtube_url = youtube_url
            property_instance.latitude = latitude
            property_instance.longitude = longitude
            property_instance.pets_allowed = pets_allowed
            property_instance.is_gated = is_gated
            property_instance.distance_from_tarmac = distance_from_tarmac
            property_instance.distance_from_matatu_stage = distance_from_matatu_stage
            property_instance.average_minutes_walking = average_minutes_walking
            property_instance.bodaboda_charge = bodaboda_charge
            property_instance.water_charges_per_unit = water_charges_per_unit
            property_instance.number_of_floors = number_of_floors
            property_instance.wifi_providers = wifi_providers
            property_instance.landlord_type = landlord_type
            property_instance.landlord_agent_name = landlord_agent_name
            property_instance.master_bedroom_bed_size = master_bedroom_bed_size
            property_instance.landlord_agent_phone = landlord_agent_phone
            property_instance.water_source = water_source
            property_instance.gate_watchman = gate_watchman
            property_instance.parking_type = parking_type

            # If a new cover image was uploaded, update it; otherwise, keep the existing one.
            if property_image_cover:
                property_instance.property_image_cover = property_image_cover
                
            # Save the property instance first before updating m2m fields
            property_instance.save()

            # Update amenities: clear the current selection and add the new ones.
            property_instance.property_amenities.clear()
            for amenity_id in property_amenities:
                try:
                    amenity = Amenity.objects.get(id=amenity_id)
                    property_instance.property_amenities.add(amenity)
                except Amenity.DoesNotExist:
                    continue

            # If any new gallery images were provided, create and add them.
            if gallery_images:
                for image in gallery_images:
                    gallery_obj = PropertyGallery.objects.create(image=image)
                    property_instance.property_gallery.add(gallery_obj)
                    
            if gallery_videos:
                for video in gallery_videos:
                    gallery_obj = PropertyVideo.objects.create(video=video)
                    property_instance.property_video_gallery.add(gallery_obj)

            property_instance.save()  # Save again after updating keywords
            
            # --- Check for active paid subscription to mark as featured ---
            paid_subscription = user_profile.subscription.filter(
                subscription_package__price__gt=0, is_active=True
            ).first()
            if paid_subscription:
                property_instance.is_featured = True
            else:
                property_instance.is_featured = False
            property_instance.save(update_fields=["is_featured"])

            messages.success(request, "Property updated successfully and is waiting for review!")
            log_activity(
                user,
                "Property Updated",
                f"{user.get_full_name()} updated the property '{property_instance.property_name}' successfully.",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown')
            )
            # notify_support(user, "Updated", "Property", property_instance.property_name, webdata)
            return redirect(reverse("manager_property_detail", args=[property_instance.slug]))

        except Exception as e:
            messages.error(request, f"An error occurred while updating the property. Please check your input and try again.")
            log_activity(
                user,
                "Property Update Failed",
                f"{user.get_full_name()} encountered an error while updating the property: {e}.",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown')
            )
            return redirect("update_listing", slug=slug)

    # Prepare context with the property instance values
    context = {
        "property_instance": property_instance,
        "webdata": webdata,
        "latest_blogs": latest_blogs,
        "property_type_choices": property_type_choices,
        "property_status_choices": property_status_choices,
        "property_currency_choices": property_currency_choices,
        "property_rate_choices": property_rate_choices,
        "property_tag_choices": property_tag_choices,
        "cities": cities,
        "amenities": amenities,
        "landlord_type_choices": landlord_type_choices,
        "water_source_choices": water_source_choices,
        "gate_watchman_choices": gate_watchman_choices,
        "parking_type_choices": parking_type_choices,
    }
    return render(request, "dashboard/Components/listings/update_listing.html", context)

@login_required
def delete_listing(request, slug):
    user = request.user
    user_profile = user.userprofile

    try:
        # Get the property instance owned by the current user using the slug
        property_instance = get_object_or_404(Property, slug=slug, owner=user_profile)

        if request.method == "POST":
            property_name = property_instance.property_name  # Capture the name before deletion for logging
            property_instance.delete()
            messages.success(request, "Property deleted successfully.")
            
            # Log successful deletion
            log_activity(
                user,
                "Property Deleted",
                f"{user.get_full_name()} deleted the property '{property_name}' successfully.",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown')
            )
            return redirect("Dashboard")

        # If the request method is not POST, display an error message
        messages.error(request, "Invalid request method.")
        return redirect("Dashboard")

    except Exception as e:
        messages.error(request, f"An error occurred while deleting the property: {e}")
        log_activity(
            user,
            "Property Deletion Failed",
            f"{user.get_full_name()} encountered an error while deleting a property: {e}.",
            request.META.get("REMOTE_ADDR"),
            request.META.get("HTTP_USER_AGENT")
        )
        return redirect("Dashboard")

@user_authenticated
def mark_property_status(request, slug):
    """
    Mark the property as sold, leased, rented, or invested.
    Expects a POST request with a 'status' parameter whose value is one of:
      - sold
      - leased
      - rented
      - invested
    """
    user = request.user
    user_profile = user.userprofile
    property_instance = get_object_or_404(Property, slug=slug, owner=user_profile)

    if request.method == "POST":
        status = request.POST.get("status", "").strip().lower()
        valid_statuses = ["sold", "leased", "rented", "invested"]

        if status not in valid_statuses:
            messages.error(request, "Invalid status provided.")
            return redirect("Dashboard")

        # Update the property status.
        # According to our business rules in the model, only one of these may be True.
        property_instance.is_sold   = (status == "sold")
        property_instance.is_leased = (status == "leased")
        property_instance.is_rented = (status == "rented")
        property_instance.is_invested = (status == "invested")
        property_instance.is_active = False
        property_instance.save(
            update_fields=[
                "is_sold", 
                "is_leased", 
                "is_rented", 
                "is_invested", 
                "is_active"
            ]
        )

        messages.success(request, f"Property marked as {status} successfully!")
        log_activity(
            user,
            "Property Status Updated",
            f"{user.get_full_name()} marked property '{property_instance.property_name}' as {status}.",
            request.META.get("REMOTE_ADDR"),
            request.META.get("HTTP_USER_AGENT")
        )
        return redirect("Dashboard")
    else:
        messages.error(request, f"Invalid request method.")
    
@login_required
def toggle_property_active(request, slug):
    """
    Mark the property as active or deactivate it.
    Expects a POST request with an 'active' parameter whose value is 'true' or 'false'.
    """
    user = request.user
    user_profile = user.userprofile
    property_instance = get_object_or_404(Property, slug=slug)

    if request.method == "POST":
        active_value = request.POST.get("active", "").strip().lower()

        if active_value not in ["true", "false"]:
            messages.error(request, "Invalid active value provided.")
            return redirect("dashboard_all_properties")

        property_instance.is_active = (active_value == "true")
        property_instance.save()

        messages.success(request, "Property active status updated successfully!")
        log_activity(
            user,
            "Property Activation Updated",
            f"{user.get_full_name()} updated the active status for property '{property_instance.property_name}' to {property_instance.is_active}.",
            request.META.get("REMOTE_ADDR"),
            request.META.get("HTTP_USER_AGENT")
        )
        return redirect("dashboard_all_properties")
    else:
        messages.error(request, "Invalid request method")
        return redirect("dashboard_all_properties")



@user_authenticated
def user_profile(request):
    webdata = WebData.objects.first()
    user_profile = request.user.userprofile
    
    if request.method == 'POST':
        # Fetching data from POST request
        first_name = request.POST.get('first_name', request.user.first_name).strip()
        last_name = request.POST.get('last_name', request.user.last_name).strip()
        phone = request.POST.get('phone', user_profile.phone).strip()
        profile_picture = request.FILES.get('profile_picture', None)

        # Validating and saving user details
        errors = []
        if not first_name:
            errors.append("First name cannot be empty.")
        if not last_name:
            errors.append("Last name cannot be empty.")
        if not phone:
            errors.append("Phone number cannot be empty.")

        if errors:
            for error in errors:
                messages.error(request, error)
        else:
            try:
                # Update user model first name and last name
                request.user.first_name = first_name
                request.user.last_name = last_name
                request.user.save()

                # Update user profile details
                user_profile.phone = phone
                if profile_picture:
                    user_profile.profile_picture = profile_picture
                user_profile.save()
                messages.success(request, 'Profile updated successfully.')

                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                log_activity(
                    user_profile.user,
                    'Profile Update',
                    f'User {user_profile.user.first_name} {user_profile.user.last_name} ({user_profile.user.email}), Updated profile successfully at {timezone.now()}',
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
            except Exception as e:
                messages.error(request, f'Error occurred: {str(e)}')
                ip_address=get_client_ip(request)
                user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
                log_activity(
                    user_profile.user,
                    'Profile Update failed',
                    f'User {user_profile.user.first_name} {user_profile.user.last_name} ({user_profile.user.email}), profile update failed at {timezone.now()}',
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
        return redirect('user_profile')
    
    context = {
    "webdata": webdata,
    "user_profile": user_profile,
    
    }
    return render(request, 'dashboard/Components/User/profile.html',context)

@user_authenticated
def user_settings(request):
    webdata = WebData.objects.first()
    user_profile = request.user.userprofile
    
    context = {
        "webdata": webdata,
        "user_profile": user_profile,
        
    }
    return render(request, 'dashboard/Components/User/settings.html', context)


@user_authenticated
def deactivate_account(request):
    if request.method == 'POST':
        try:
            user = request.user
            user.is_active = False
            user.save()
            messages.success(request, 'Your account has been deactivated.')
            
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                user,
                'Account Deactivate Success',
                f'{user.first_name} {user.last_name} ({user.email}) deactivated account successfully at {timezone.now()}',
                ip_address=ip_address,
                user_agent=user_agent,
            )
        except Exception as e:
            messages.error(request, f'An error occurred: {str(e)}')
            log_activity(
                request.user,
                'Account Deactivate Failed',
                f'Account deactivation failed for {request.user.email} at {timezone.now()}',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
        return redirect('home')  
    return redirect('user_settings')

@user_authenticated
def delete_account(request):
    if request.method == 'POST':
        try:
            user = request.user
            user_email = user.email
            user.delete()
            messages.success(request, 'Your account has been permanently deleted.')

            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                None,  # No user object after deletion
                'Account Delete Success',
                f'Account with email {user_email} was deleted successfully at {timezone.now()}',
                ip_address=ip_address,
                user_agent=user_agent,
            )
        except Exception as e:
            messages.error(request, f'An error occurred: {str(e)}')
            log_activity(
                request.user,
                'Account Delete Failed',
                f'Account deletion failed for {request.user.email} at {timezone.now()}',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
        return redirect('home')
    return redirect('user_settings')

def reactivate_account_request(request):
    if request.method == 'POST':
        email = request.POST.get('email')
        try:
            user = User.objects.get(email=email)
            user_profile = user.userprofile
            if user.is_active:
                messages.info(request, 'Your account is already active.')
                return redirect('auth_signin')

            # Generate a new verification token
            user_profile.verification_token = generate_verification_token()
            user_profile.save()

            webdata = WebData.objects.first()
            latest_privacy_policy = None
            latest_terms_and_conditions = None
            # Check if Privacy Policy exists and build absolute URL
            if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
            # Check if Terms and Conditions exists and build absolute URL
            if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        

            # Send reactivation email
            reactivation_url = request.build_absolute_uri(
                reverse_lazy('reactivate_account_confirm', kwargs={'token': user_profile.verification_token})
            )
            email_subject = 'Reactivate Your Account'
            email_body = render_to_string('frontend/components/Emails/reactivation_email.html', {
                'reactivation_url': reactivation_url,
                'first_name': user.first_name,
                'last_name': user.last_name,
                'Organization': webdata.name,
                'latest_privacy_policy': latest_privacy_policy,
                'latest_terms_and_conditions': latest_terms_and_conditions,
            })
            try:
                send_html_email(
                    to_email=email,
                    subject=email_subject,
                    html_content=email_body,
                    from_email=settings.DEFAULT_FROM_EMAIL
                )
                messages.success(request, 'Reactivation email has been sent. Please check your email.')
            except Exception as e:
                messages.error(request, 'Failed to send reactivation email. Please try again later.')
                print(f"Error sending reactivation email: {str(e)}")

            messages.success(request, 'A reactivation link has been sent to your email.')
            return redirect('auth_signin')

        except User.DoesNotExist:
            messages.error(request, 'No account found with that email address.')
            return redirect('reactivate_account_request')

    return render(request, 'frontend/auth/forms/reactivate_account.html')

def reactivate_account_confirm(request, token):
    try:
        user_profile = UserProfile.objects.get(verification_token=token)
    except UserProfile.DoesNotExist:
        messages.error(request, 'Invalid or expired reactivation link.')
        return redirect('auth_signin')

    if user_profile.user.is_active:
        messages.info(request, 'Your account is already active. You can log in.')
        return redirect('auth_signin')

    # Reactivate the account
    user_profile.user.is_active = True
    user_profile.is_active = True
    user_profile.is_verified = True
    user_profile.verification_token = generate_verification_token()  # Invalidate the token
    user_profile.user.save()
    user_profile.save()

    messages.success(request, 'Your account has been successfully reactivated. You can now log in.')
    return redirect('auth_signin')

@login_required
def rate_user(request, user_id):
    rated_user = get_object_or_404(UserProfile, id=user_id)
    
    # Prevent users from rating themselves
    if rated_user == request.user.userprofile:
        log_activity(
            request.user,
            'Rate Attempt',
            f'User {request.user.username} attempted to rate themselves.',
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
        )
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'status': 'error', 'message': 'You cannot rate yourself.'}, status=400)
        else:
            messages.error(request, 'You cannot rate yourself.')
            return redirect(request.META.get('HTTP_REFERER', 'home'))

    if request.method == 'POST':
        score = request.POST.get('score')
        try:
            score = int(score)
            if not 1 <= score <= 5:
                raise ValueError("Invalid rating score.")
        except (ValueError, TypeError):
            log_activity(
                request.user,
                'Rating Error',
                f'Invalid rating score submitted by {request.user.username} for user {rated_user.user.username}.',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': 'Invalid rating score.'}, status=400)
            else:
                messages.error(request, 'Invalid rating score.')
                return redirect('user_profile', user_id=user_id)

        try:
            rating, created = Rating.objects.get_or_create(
                rater=request.user.userprofile,
                rated_user=rated_user,
                defaults={'score': score}
            )
            action = 'created' if created else 'updated'
            if not created:
                rating.score = score
                rating.save()
            
            log_activity(
                request.user,
                'Rate User',
                f'User {request.user.username} {action} a rating of {score} for user {rated_user.user.username}.',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
            
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success', 'message': 'Rating submitted successfully.', 'score': score}, status=200)
            else:
                messages.success(request, 'Your rating has been submitted.')
                return redirect('user_profile', user_id=user_id)
        
        except Exception as e:
            log_activity(
                request.user,
                'Rating Exception',
                f'Error rating user {rated_user.user.username}: {str(e)}',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': 'An error occurred while submitting your rating.'}, status=500)
            else:
                messages.error(request, 'An error occurred while submitting your rating.')
                return redirect('user_profile', user_id=user_id)

    # For non-POST requests, optionally handle accordingly
    return JsonResponse({'status': 'error', 'message': 'Invalid request method.'}, status=405)


def about(request):
    user_profile = None  

    if request.user.is_authenticated:
        try:
            user_profile = request.user.userprofile
        except AttributeError:  
            
            pass
    webdata = WebData.objects.first()
    # services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    blog_list = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')
    
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    blog_writers = UserProfile.objects.filter(is_writer=True).annotate(blog_count=Count('blog_owner'),avg_rating=Avg('ratings_received__score')).order_by('-avg_rating')
    paginator = Paginator(blog_list, 2)
    page = request.GET.get('page')
    blogs = paginator.get_page(page)
    # Round ratings to the nearest 0.5
    for writer in blog_writers:
        writer.avg_rating = round(writer.avg_rating * 2) / 2 if writer.avg_rating else 0
        
    context = {
        'blogs': blogs,
        'user_profile': user_profile,
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        # 'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/main/about.html', context)


def home(request):
    user_profile = None  

    if request.user.is_authenticated:
        try:
            user_profile = request.user.userprofile
        except AttributeError:  
            
            pass
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    featured_active_properties = Property.objects.filter(is_reported=False, is_active=True, is_featured=True, is_sold=False, is_leased=False, is_rented=False, is_invested=False).order_by('-created_at')
    cities = City.objects.annotate(property_count=Count('properties'))

    property_types = Property.PROPERTY_TYPES
    property_statuses = Property.PROPERTY_STATUSES
    groups = []
    for type_value, type_label in property_types:
        qs = featured_active_properties.filter(property_type=type_value)[:6]
        if qs.exists():
            groups.append((type_value, type_label, qs))
            
    
    saved_ids = []
    if request.user.is_authenticated:
        saved_ids = list(request.user.userprofile.saved_properties.values_list('id', flat=True))
        
    context = {
        'cities': cities,
        'property_types': property_types,
        'property_statuses': property_statuses,
        'saved_ids': saved_ids,
        'groups': groups,
        'latest_blogs': latest_blogs,
        
        'user_profile': user_profile,
        'webdata': webdata,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/main/index.html', context)


def add_city(request):
    webdata = WebData.objects.first()
    
    if request.method == 'POST':
        name = request.POST.get('name')

        # Basic validation: name is required.
        if not name:
            messages.error(request, 'City name is required.')
            return redirect('add_city')

        try:
            # The City model's save() method automatically creates the slug.
            city = City.objects.create(name=name)
            city.save()

            messages.success(request, f"City '{city.name}' added successfully.")
            # Optionally, add logging here similar to your blog views.
            return redirect('Dashboard')  # Adjust this to your city listing view.

        except Exception as e:
            messages.error(request, f"Error adding city: {str(e)}")
            return redirect('add_city')

    # Render the form template for GET requests.
    context = {
        'webdata': webdata,
    }
    return render(request, 'dashboard/Components/City/add_city.html', context)


def update_city(request, slug):
    webdata = WebData.objects.first()
    
    city = get_object_or_404(City, slug=slug)

    if request.method == 'POST':
        name = request.POST.get('name')

        if not name:
            messages.error(request, 'City name is required.')
            return redirect('update_city', slug=slug)

        try:
            city.name = name
            
            city.save()
            messages.success(request, f"City '{city.name}' updated successfully.")
            return redirect('Dashboard')  

        except Exception as e:
            messages.error(request, f"Error updating city: {str(e)}")
            return redirect('update_city', slug=slug)

    context = {
        'city': city,
        'webdata': webdata,
    }
    return render(request, 'dashboard/Components/City/update_city.html', context)


def delete_city(request, city_id):
    """
    View to delete an existing city.
    """
    city = get_object_or_404(City, id=city_id)

    try:
        city_name = city.name 
        city.delete()
        messages.success(request, f"City '{city_name}' deleted successfully.")
        return redirect('Dashboard')

    except Exception as e:
        messages.error(request, f"Error deleting city: {str(e)}")
        return redirect('Dashboard')
#################################################################################################################
########################################### BLOG VIEWS ##########################################################
#################################################################################################################
#################################################################################################################


def blog_list(request):
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    blog_list = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')
    
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    blog_writers = UserProfile.objects.filter(is_writer=True).annotate(blog_count=Count('blog_owner'),avg_rating=Avg('ratings_received__score')).order_by('-avg_rating')
    paginator = Paginator(blog_list, 4)
    page = request.GET.get('page')
    blogs = paginator.get_page(page)
    # Round ratings to the nearest 0.5
    for writer in blog_writers:
        writer.avg_rating = round(writer.avg_rating * 2) / 2 if writer.avg_rating else 0
        
    context = {
        'blogs': blogs,
        'blog_writers': blog_writers,
        'latest_blogs': latest_blogs,
        'webdata': webdata,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/Blog/blog_list.html', context)


def blog_detail(request, slug):
    blog = get_object_or_404(Blog, slug=slug, is_reported=False, is_active=True)
    user_profile = request.user.userprofile if request.user.is_authenticated and hasattr(request.user, 'userprofile') else None

    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None

    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():
        latest_privacy_policy = request.build_absolute_uri(
            PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
        )

    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():
        latest_terms_and_conditions = request.build_absolute_uri(
            TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
        )

    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    more_latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('created_at')[:3]

    # Track views by unique IP
    client_ip = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', '')

    view_exists = BlogView.objects.filter(
        blog=blog,
        ip_address=client_ip
    ).exists()

    if not view_exists:
        try:
            with transaction.atomic():
                # Increment view count atomically
                Blog.objects.filter(pk=blog.pk).update(views_count=F('views_count') + 1)
                
                # Create BlogView entry
                BlogView.objects.create(
                    blog=blog,
                    ip_address=client_ip,
                    user_agent=user_agent,
                    viewed_at=now()
                )
        except IntegrityError:
            
            pass

    # Fetch and paginate comments (3 per page)
    comments = blog.comments.select_related('user').order_by('-created_at')
    paginator = Paginator(comments, 3)
    page_number = request.GET.get('page', 1)
    comments_page = paginator.get_page(page_number)

    user_has_rated = False
    user_rating = None
    user_has_reported = False
    report_date = None
    
    if user_profile:
        # Check if the user has rated the blog owner
        rating = Rating.objects.filter(rater=user_profile, rated_user=blog.owner).first()
        if rating:
            user_has_rated = True
            user_rating = rating.score

        # Check if the user has reported the blog
        report = BlogReport.objects.filter(reporter=user_profile, blog=blog).first()
        if report:
            user_has_reported = True
            report_date = report.created_at.strftime('%Y-%m-%d')

    # Check if the request is an AJAX request (e.g., for "Load More")
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        comments_html = render_to_string(
            'frontend/components/Blog/comments_partial.html',
            {'comments': comments_page, 'user_profile': user_profile}
        )
        return JsonResponse({
            'comments_html': comments_html,
            'has_next': comments_page.has_next(),
            'next_page_number': comments_page.next_page_number() if comments_page.has_next() else None
        })
    
    average_rating = blog.owner.average_rating()
    rating_count = blog.owner.rating_count()
    
    featured_properties = Property.objects.filter(is_reported=False, is_featured=True, is_active=True).order_by('-created_at')[:6]
    more_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:6]
    cover_image_absolute_url = request.build_absolute_uri(blog.cover_image.url) if blog.cover_image else ''
    
    # Render the full page for non-AJAX requests
    context = {
        'blog': blog,
        'latest_blogs': latest_blogs,
        'user_profile': user_profile,
        'comments': comments_page,
        'more_latest_blogs': more_latest_blogs,
        'is_paginated': paginator.num_pages > 1,
        
        'user_rating': user_rating,
        'report_date': report_date,
        'rating_count': rating_count,
        'user_has_rated': user_has_rated,
        'average_rating': average_rating,
        'user_has_reported': user_has_reported,
        
        'webdata': webdata,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
        
        'more_blogs': more_blogs,
        'featured_properties': featured_properties,
        'cover_image_absolute_url': cover_image_absolute_url,
    }
    return render(request, 'frontend/components/Blog/blog_detail.html', context)


def manager_blog_detail(request, slug):
    if not user_is_manager_or_writer(request.user):
        messages.error(request, "You are not authorized to view this page.")
        return redirect("home")

    blog = get_object_or_404(Blog, slug=slug)
    user_profile = request.user.userprofile if request.user.is_authenticated and hasattr(request.user, 'userprofile') else None

    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None

    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():
        latest_privacy_policy = request.build_absolute_uri(
            PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
        )

    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():
        latest_terms_and_conditions = request.build_absolute_uri(
            TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
        )

    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    more_latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('created_at')[:3]

    # Track views by unique IP
    client_ip = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', '')

    view_exists = BlogView.objects.filter(
        blog=blog,
        ip_address=client_ip
    ).exists()

    if not view_exists:
        try:
            with transaction.atomic():
                # Increment view count atomically
                Blog.objects.filter(pk=blog.pk).update(views_count=F('views_count') + 1)
                
                # Create BlogView entry
                BlogView.objects.create(
                    blog=blog,
                    ip_address=client_ip,
                    user_agent=user_agent,
                    viewed_at=now()
                )
        except IntegrityError:
            
            pass

    # Fetch and paginate comments (3 per page)
    comments = blog.comments.select_related('user').order_by('-created_at')
    paginator = Paginator(comments, 3)
    page_number = request.GET.get('page', 1)
    comments_page = paginator.get_page(page_number)

    user_has_rated = False
    user_rating = None
    user_has_reported = False
    report_date = None
    
    if user_profile:
        # Check if the user has rated the blog owner
        rating = Rating.objects.filter(rater=user_profile, rated_user=blog.owner).first()
        if rating:
            user_has_rated = True
            user_rating = rating.score

        # Check if the user has reported the blog
        report = BlogReport.objects.filter(reporter=user_profile, blog=blog).first()
        if report:
            user_has_reported = True
            report_date = report.created_at.strftime('%Y-%m-%d')

    # Check if the request is an AJAX request (e.g., for "Load More")
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        comments_html = render_to_string(
            'frontend/components/Blog/comments_partial.html',
            {'comments': comments_page, 'user_profile': user_profile}
        )
        return JsonResponse({
            'comments_html': comments_html,
            'has_next': comments_page.has_next(),
            'next_page_number': comments_page.next_page_number() if comments_page.has_next() else None
        })
    
    average_rating = blog.owner.average_rating()
    rating_count = blog.owner.rating_count()
    
    featured_properties = Property.objects.filter(is_reported=False, is_featured=True, is_active=True).order_by('-created_at')[:6]
    more_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:6]
    
    
    # Render the full page for non-AJAX requests
    context = {
        'blog': blog,
        'latest_blogs': latest_blogs,
        'user_profile': user_profile,
        'comments': comments_page,
        'more_latest_blogs': more_latest_blogs,
        'is_paginated': paginator.num_pages > 1,
        
        'user_rating': user_rating,
        'report_date': report_date,
        'rating_count': rating_count,
        'user_has_rated': user_has_rated,
        'average_rating': average_rating,
        'user_has_reported': user_has_reported,
        
        'webdata': webdata,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
        
        'more_blogs': more_blogs,
        'featured_properties': featured_properties,
    }
    return render(request, 'frontend/components/Blog/blog_detail.html', context)


def delete_blog(request, blog_id):
    blog = get_object_or_404(Blog, id=blog_id)

    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')

    try:
        # Delete the blog instance
        blog_title = blog.title  # Store the title for logging purposes
        blog.delete()

        messages.success(request, f"Blog '{blog_title}' deleted successfully.")
        log_activity(
            request.user,
            'Blog Delete Success',
            f"Blog '{blog_title}' deleted successfully at {timezone.now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        return redirect('Dashboard')  # Adjust this to your blog listing view name

    except Exception as e:
        log_activity(
            request.user,
            'Blog Delete Error',
            f"Error deleting blog '{blog.title}': {str(e)} at {timezone.now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        messages.error(request, f"Error deleting blog: {str(e)}")
        return redirect('Dashboard')

@login_required
def report_blog(request, slug):
    blog = get_object_or_404(Blog, slug=slug)

    if not blog.is_active:
        log_activity(
            request.user,
            'Report Attempt',
            f'User {request.user.username} attempted to report an already inactive blog "{blog.title}".',
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
        )
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'status': 'error', 'message': 'This blog is NOT active you cannot Report it!.'}, status=400)
        else:
            messages.warning(request, 'This blog is already inactive.')
            return redirect('blog_detail', slug=slug)

    # Check if the user has already reported this blog
    if BlogReport.objects.filter(reporter=request.user.userprofile, blog=blog).exists():
        log_activity(
            request.user,
            'Duplicate Report',
            f'User {request.user.username} attempted to report blog "{blog.title}" multiple times.',
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
        )
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'status': 'error', 'message': 'You have already reported this blog.'}, status=400)
        else:
            messages.warning(request, 'You have already reported this blog.')
            return redirect('blog_detail', slug=slug)

    if request.method == 'POST':
        reason = request.POST.get('reason', '').strip() or 'No reason provided.'

        try:
            BlogReport.objects.create(
                reporter=request.user.userprofile,
                blog=blog,
                reason=reason
            )
            log_activity(
                request.user,
                'Report Blog',
                f'User {request.user.username} reported blog "{blog.title}" for reason: {reason}.',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
            report_date = BlogReport.objects.get(reporter=request.user.userprofile, blog=blog).created_at.strftime('%Y-%m-%d')
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'status': 'success', 'message': 'Blog reported successfully.', 'report_date': report_date}, status=200)
            else:
                messages.success(request, 'You have reported this blog.')
                return redirect('blog_detail', slug=slug)
        
        except Exception as e:
            log_activity(
                request.user,
                'Report Blog Exception',
                f'Error reporting blog "{blog.title}": {str(e)}',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({'status': 'error', 'message': 'An error occurred while reporting the blog.'}, status=500)
            else:
                messages.error(request, 'An error occurred while reporting the blog.')
                return redirect('blog_detail', slug=slug)

    return JsonResponse({'status': 'error', 'message': 'Invalid request method.'}, status=405)

def blog_writer_detail(request, slug):
    blog_writer = get_object_or_404(UserProfile, slug=slug, is_writer=True)
    webdata = WebData.objects.first()
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
       
    # Get writer's blogs
    blogs = Blog.objects.filter(owner=blog_writer, is_reported=False, is_active=True)

    # Get writer's average rating and round it to 0.5 steps
    avg_rating = blog_writer.ratings_received.aggregate(Avg('score'))['score__avg']
    avg_rating = round(avg_rating * 2) / 2 if avg_rating else 0
    rating_count = blog_writer.ratings_received.count()
    
    featured_properties = Property.objects.filter(is_reported=False, is_featured=True, is_active=True).order_by('-created_at')[:6]
    more_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:6]
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    


    context = {
        'blogs': blogs,
        'avg_rating': avg_rating,
        'blog_writer': blog_writer,
        'rating_count': rating_count,
        'latest_blogs': latest_blogs,
        
        'more_blogs': more_blogs,
        'featured_properties': featured_properties,
        
        'webdata': webdata,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }

    return render(request, 'frontend/components/Blog/blog_writer_detail.html', context)

@user_authenticated
def add_blog(request):
    user = request.user
    user_profile = user.userprofile
    webdata = WebData.objects.first()
    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    if request.method == 'POST':
        title = request.POST.get('title')
        details = request.POST.get('details')
        cover_image = request.FILES.get('cover_image')
        gallery_images = request.FILES.getlist('gallery_images')
        meta_title = request.POST.get('meta_title')
        meta_description = request.POST.get('meta_description')
        meta_keywords = request.POST.get('meta_keywords')

        try:
            if not title or not details:
                messages.error(request, 'Title and details are required.')
                return redirect('add_blog')

            blog = Blog.objects.create(
                owner=user_profile,
                title=title,
                details=details,
                cover_image=cover_image,
                is_active=False,
                meta_title=meta_title,
                meta_description=meta_description,
                meta_keywords=meta_keywords
            )

            for image in gallery_images:
                gallery_image = BlogGallery.objects.create(image=image)
                blog.gallery_images.add(gallery_image)

            blog.save()
            messages.success(request, "Your Blog has been added successfully and is waiting for review. You are currently viewing a test page.")
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                request.user,
                'Blog Add Success',
                f"Blog '{title}' added successfully at {timezone.now()} by {request.user.email}",
                ip_address=ip_address,
                user_agent=user_agent
            )
            # notify_support(user, "Added", "Blog", title, webdata)
            return redirect(reverse('manager_blog_detail', args=[blog.slug]))

        except Exception as e:
            log_activity(
                request.user,
                'Blog Add Error',
                f"Error adding blog: {str(e)} at {timezone.now()} by {request.user.email}",
                ip_address=get_client_ip(request),
                user_agent=user_agent
            )
            messages.error(request, f"Error adding blog. Kindly try again. If the issue persists, please contact the administrator.")
            return redirect('add_blog')
    context={
        'webdata':webdata,
        'user_profile':user_profile,
    }

    return render(request, 'dashboard/Components/Blog/add_blog.html', context)


def update_blog(request, slug):
    user = request.user
    user_profile = user.userprofile
    webdata = WebData.objects.first()
    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    # Get the blog instance or return a 404 with authorization check
    blog_instance = get_object_or_404(Blog, slug=slug, owner=user_profile)

    if request.method == 'POST':
        title = request.POST.get('title')
        details = request.POST.get('details')
        cover_image = request.FILES.get('cover_image')
        gallery_images = request.FILES.getlist('gallery_images')
        remove_ids = request.POST.getlist("remove_gallery_images")
        meta_title = request.POST.get('meta_title')
        meta_description = request.POST.get('meta_description')
        meta_keywords = request.POST.get('meta_keywords')
        
        if remove_ids:
                for gallery_id in remove_ids:
                    try:
                        gallery = BlogGallery.objects.get(id=gallery_id)
                        # Remove the image from the property's gallery and delete the gallery object.
                        blog_instance.gallery_images.remove(gallery)
                        gallery.delete()
                    except BlogGallery.DoesNotExist:
                        continue

        if not title or not details:
            messages.error(request, 'Title and details are required.')
            return redirect('update_blog', slug=slug)

        try:
            # Update blog details
            blog_instance.title = title
            blog_instance.details = details
            blog_instance.is_active = False
            blog_instance.meta_title = meta_title
            blog_instance.meta_description = meta_description
            blog_instance.meta_keywords = meta_keywords
            if cover_image:
                blog_instance.cover_image = cover_image
            blog_instance.save()

            # Update gallery images (replace existing ones if new images are uploaded)
            if gallery_images:
                for image in gallery_images:
                    gallery_image = BlogGallery.objects.create(image=image)
                    blog_instance.gallery_images.add(gallery_image)

            messages.success(request, "Your Blog has been Updated successfully and is waiting for review.")
            ip_address=get_client_ip(request)
            user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
            log_activity(
                request.user,
                'Blog Update Success',
                f"Blog '{title}' updated successfully at {timezone.now()} by {request.user.email}",
                ip_address=ip_address,
                user_agent=user_agent
            )
            # notify_support(user, "Updated", "Blog", blog_instance.title, webdata)
            
            return redirect('Dashboard')

        except Exception as e:
            log_activity(
                request.user,
                'Blog Update Error',
                f"Error updating blog: {str(e)} at {timezone.now()} by {request.user.email}",
                ip_address=ip_address,
                user_agent=user_agent
            )
            messages.error(request, "An error occurred while updating the blog. Please try again later.")
            return redirect('update_blog', slug=slug)

    context = {
        "blog": blog_instance,
        "webdata": webdata,
        
    }

    return render(request, 'dashboard/Components/Blog/update_blog.html', context)

def deactivate_blog(request, blog_id):
    blog = get_object_or_404(Blog, id=blog_id)

    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')

    try:
        if not blog.is_active:
            messages.info(request, f"Blog '{blog.title}' is already deactivated.")
            return redirect('dashboard_all_blogs')  

        blog.is_active = False
        blog.save()

        messages.success(request, f"Blog '{blog.title}' has been deactivated successfully.")
        log_activity(
            request.user,
            'Blog Deactivate Success',
            f"Blog '{blog.title}' deactivated successfully at {now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        return redirect('dashboard_all_blogs')  

    except Exception as e:
        log_activity(
            request.user,
            'Blog Deactivate Error',
            f"Error deactivating blog '{blog.title}': {str(e)} at {now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        messages.error(request, f"Error deactivating blog: {str(e)}")
        return redirect('dashboard_all_blogs')
    
@user_authenticated
def download_blog_analytics(request):
    user_profile = request.user.userprofile

    # Create a new workbook and sheet
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Blog Analytics"

    # Define header row
    headers = [
        "Title",
        "Total Views",
        "Unique Visitors",
        "Monthly Average Views",
        "Total Comments",
        "Last Comment Date",
        "Total Reports",
        "Last Viewed Date",
        "Active Status",
        "Created At",
        "Updated At"
    ]
    ws.append(headers)

    # Apply bold font to header row
    for col in ws.iter_cols(min_row=1, max_row=1, min_col=1, max_col=len(headers)):
        for cell in col:
            cell.font = Font(bold=True)

    # Fetch all blogs owned by the logged-in user
    blogs = Blog.objects.filter(owner=user_profile)

    for blog in blogs:
        # Total views
        total_views = blog.blog_views.count()

        # Unique visitors
        unique_visitors_count = blog.blog_views.values("ip_address").distinct().count()

        # Monthly Average Views
        first_blog_date = blog.created_at.date()
        months_since_first_blog = max((now().date() - first_blog_date).days // 30, 1)
        monthly_avg_views = blog.blog_views.filter(
            viewed_at__gte=now() - timedelta(days=30)
        ).count() / months_since_first_blog

        # Total comments
        total_comments = blog.comments.count()

        # Last comment date
        last_comment = blog.comments.order_by('-created_at').first()
        last_comment_date = last_comment.created_at.strftime("%Y-%m-%d %H:%M:%S") if last_comment else "No comments"

        # Total reports
        total_reports = blog.report_count

        # Last viewed date
        last_view = blog.blog_views.order_by('-viewed_at').first()
        last_viewed_date = last_view.viewed_at.strftime("%Y-%m-%d %H:%M:%S") if last_view else "Never Viewed"

        # Append blog data to the sheet
        ws.append([
            blog.title,
            total_views,
            unique_visitors_count,
            round(monthly_avg_views, 2),
            total_comments,
            last_comment_date,
            total_reports,
            last_viewed_date,
            "Active" if blog.is_active else "Inactive",
            blog.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            blog.updated_at.strftime("%Y-%m-%d %H:%M:%S"),
        ])

    # Set response headers
    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = 'attachment; filename="blog_analytics.xlsx"'

    # Save workbook to response
    wb.save(response)
    return response

def activate_blog(request, blog_id):
    blog = get_object_or_404(Blog, id=blog_id)

    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')

    try:
        if blog.is_active:
            messages.info(request, f"Blog '{blog.title}' is already active.")
            return redirect('dashboard_all_blogs')  

        blog.is_active = True
        blog.save()

        messages.success(request, f"Blog '{blog.title}' has been activated successfully.")
        log_activity(
            request.user,
            'Blog Activate Success',
            f"Blog '{blog.title}' activated successfully at {now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        return redirect('dashboard_all_blogs')  

    except Exception as e:
        log_activity(
            request.user,
            'Blog Activate Error',
            f"Error activating blog '{blog.title}': {str(e)} at {now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        messages.error(request, f"Error activating blog: {str(e)}")
        return redirect('dashboard_all_blogs')
    
def reset_blog_report(request, blog_id):
    blog = get_object_or_404(Blog, id=blog_id)

    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')

    try:
        if not blog.is_reported:
            messages.info(request, f"Blog '{blog.title}' is not flagged as reported.")
            return redirect('dashboard_all_blogs') 

        blog.is_reported = False
        blog.report_count = 0
        blog.save()

        messages.success(request, f"The report status for your blog '{blog.title}' has been reset successfully.")
        log_activity(
            request.user,
            'Blog Report Status Reset',
            f"Blog '{blog.title}' Report Status Reset successfully at {now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        return redirect('dashboard_all_blogs')

    except Exception as e:
        log_activity(
            request.user,
            'Blog Report Status Reset Error',
            f"Error Reseting Report Status  for the blog: '{blog.title}': {str(e)} at {now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        messages.error(request, f"There was an error resetting the blog report status.")
        return redirect('dashboard_all_blogs')

@csrf_exempt
@user_authenticated
def add_comment(request, slug):
    if request.method == 'POST':
        blog = get_object_or_404(Blog, slug=slug)
        comment_text = request.POST.get('comment')
        if not comment_text:
            return JsonResponse({'error': 'Comment cannot be empty'}, status=400)

        try:
            user_profile = request.user.userprofile  # Access related UserProfile
        except UserProfile.DoesNotExist:
            return JsonResponse({'error': 'User profile not found'}, status=400)

        # Create the comment
        comment = BlogComment.objects.create(blog=blog, user=user_profile, comment=comment_text)

        response_data = {
            'username': comment.user.user.first_name,
            'comment': comment.comment,
            'created_at': comment.created_at.strftime('%b %d, %Y'),
            'comment_count': blog.comments.count(),
            'profile_picture': comment.user.profile_picture.url if comment.user.profile_picture else None,
            'is_owner': True, 
            'comment_id': comment.id,
        }
        return JsonResponse(response_data)


@login_required
def delete_comment(request, comment_id):
    if request.method == 'POST':
        # Get the UserProfile instance for the logged-in user
        user_profile = get_object_or_404(UserProfile, user=request.user)

        # Filter the comment by the UserProfile
        comment = get_object_or_404(BlogComment, id=comment_id, user=user_profile)

        # Delete the comment
        comment.delete()
        return JsonResponse({'success': True, 'message': 'Comment deleted successfully.'})
    return JsonResponse({'success': False, 'message': 'Invalid request.'}, status=400)

#################################################################################################################
########################################### PROPERTY VIEWS ######################################################
#################################################################################################################
#################################################################################################################

def property_detail(request, slug):
    # Fetch the main active property using the slug.
    property_instance = get_object_or_404(
        Property, 
        slug=slug, 
        is_reported=False, 
        is_active=True, 
        is_sold=False, 
        is_leased=False, 
        is_rented=False, 
        is_invested=False
    )
    
    user_profile = request.user.userprofile if request.user.is_authenticated and hasattr(request.user, 'userprofile') else None
    
    # Check if user can view property details
    can_view_details = False
    needs_payment = False
    has_existing_payment = False
    
    if user_profile:
        can_view_details = user_profile.can_view_property_details(property_instance)
        
        # Check if this is a property seeker or writer who needs to pay
        if (user_profile.is_property_seeker or user_profile.is_writer) and not can_view_details:
            needs_payment = True
            # Check if there's a pending payment
            has_existing_payment = PropertyAccessPayment.objects.filter(
                user=user_profile,
                property=property_instance,
                is_paid=False
            ).exists()
    
    # Fetch additional context data.
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]

    latest_privacy_policy = None
    latest_terms_and_conditions = None
    if PrivacyPolicy.objects.exists():
        latest_privacy_policy = request.build_absolute_uri(
            PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
        )
    if TermsAndConditions.objects.exists():
        latest_terms_and_conditions = request.build_absolute_uri(
            TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
        )

    # Fetch similar active properties
    similar_properties = Property.objects.filter(is_reported=False, is_active=True).exclude(id=property_instance.id)[:4]
    
    similar_featured_properties = Property.objects.filter(is_reported=False, is_active=True, is_featured=True).exclude(id=property_instance.id).order_by('-created_at')
    
    similar_featured_propertiesB = Property.objects.filter(is_reported=False, is_active=True, is_featured=True).exclude(id=property_instance.id).order_by('created_at')[:3]
    
    user_has_reported = False
    report_date = None
    if user_profile:
        report = PropertyReport.objects.filter(
            reporter=user_profile, 
            property=property_instance
        ).order_by('-created_at').first()
        if report:
            user_has_reported = True
            report_date = report.created_at.strftime('%Y-%m-%d')
            
    context = {
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'user_profile': user_profile,
        'user_x_profile': user_profile,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
        'report_date': report_date,
        'property': property_instance,
        'user_has_reported': user_has_reported,        
        'similar_properties': similar_properties,
        'similar_featured_properties': similar_featured_properties,
        'similar_featured_propertiesB': similar_featured_propertiesB,
        
        # Access control
        'can_view_details': can_view_details,
        'needs_payment': needs_payment,
        'has_existing_payment': has_existing_payment,
    }
    return render(request, 'frontend/components/Property/property_detail.html', context)


def manager_property_detail(request, slug):
    
    if not user_is_manager_or_is_property_owner(request.user):
        messages.error(request, "You are not authorized to view this page.")
        return redirect("home")
    # Fetch the main active property using the slug.
    property_instance = get_object_or_404(Property, slug=slug)
    user_x_profile = request.user.userprofile if request.user.is_authenticated and hasattr(request.user, 'userprofile') else None
    user_profile = request.user.userprofile if request.user.is_authenticated and hasattr(request.user, 'userprofile') else None

    # Fetch additional context data.
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]

    latest_privacy_policy = None
    latest_terms_and_conditions = None
    if PrivacyPolicy.objects.exists():
        latest_privacy_policy = request.build_absolute_uri(
            PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
        )
    if TermsAndConditions.objects.exists():
        latest_terms_and_conditions = request.build_absolute_uri(
            TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
        )

    # Fetch similar active properties (exclude the current one) to display on the detail page.
    similar_properties = Property.objects.filter(is_reported=False, is_active=True).exclude(id=property_instance.id)[:4]
    similar_featured_properties = Property.objects.filter(is_reported=False, is_active=True, is_featured=True).exclude(id=property_instance.id).order_by('-created_at')
    similar_featured_propertiesB = Property.objects.filter(is_reported=False, is_active=True, is_featured=True).exclude(id=property_instance.id).order_by('created_at')[:3]
    user_has_reported = False
    report_date = None
    if request.user.is_authenticated and hasattr(request.user, 'userprofile'):
        user_profile = request.user.userprofile

        # Correct field name in filter: 'property' instead of 'property_instance'
        report = PropertyReport.objects.filter(reporter=user_profile, property=property_instance).order_by('-created_at').first()
        if report:
            user_has_reported = True
            report_date = report.created_at.strftime('%Y-%m-%d')
    else:
        user_profile = None
            
    context = {
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'user_profile':user_profile,
        'user_x_profile':user_x_profile,
        
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
        
        'report_date': report_date,
        'property': property_instance,
        'user_has_reported': user_has_reported,        
        'similar_properties': similar_properties,
        'similar_featured_properties': similar_featured_properties,
        'similar_featured_propertiesB': similar_featured_propertiesB,
    }
    return render(request, 'frontend/components/Property/property_detail.html', context)

def property_list(request):
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None

    if PrivacyPolicy.objects.exists():
        latest_privacy_policy = request.build_absolute_uri(
            PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
        )
    if TermsAndConditions.objects.exists():
        latest_terms_and_conditions = request.build_absolute_uri(
            TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
        )

    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    
    # Base queryset: active, non-reported properties
    qs = Property.objects.filter(
        is_reported=False, is_active=True,
        is_sold=False, is_leased=False, is_rented=False, is_invested=False
    )
    
    # Get search parameters
    country = request.GET.get('country')
    status = request.GET.get('status')
    property_type = request.GET.get('propertyType')

    # Filter by country if provided.
    if country and country != "Select County":
        # Assuming your City model has a name field that matches the form value.
        qs = qs.filter(city__name__iexact=country)
    
    # Filter by property status.
    if status:
        # Map display value to model value.
        status_mapping = {"For Sale": "for_sale", "For Rent": "for_rent"}
        status_val = status_mapping.get(status)
        if status_val:
            qs = qs.filter(property_status=status_val)
    
    # Filter by property type.
    if property_type and property_type != "Any property type":
        # Map form value to the stored value.
        type_mapping = {"Office": "office", "Apartment": "apartments", "House": "house", "Villa": "villas"}
        qs = qs.filter(property_type=type_mapping.get(property_type, property_type.lower()))
    
    page_number = request.GET.get('page', 1)
    paginator = Paginator(qs.order_by('-created_at'), 10)
    properties_page = paginator.get_page(page_number)
    
    context = {
        'properties': properties_page,
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    
    return render(request, 'frontend/components/Property/property_list.html', context)


def property_ai_search(request):
    """
    Advanced AI-powered property search with fuzzy matching, spell correction,
    and natural language understanding.
    """
    user_profile = None
    if request.user.is_authenticated:
        try:
            user_profile = request.user.userprofile
        except AttributeError:
            pass
    
    # Base queryset: active, non-reported, available properties
    qs = Property.objects.filter(
        is_reported=False,
        is_active=True,
        is_sold=False,
        is_leased=False,
        is_rented=False,
        is_invested=False
    )
    
    # Get search parameters
    property_id = request.GET.get('property_id', '').strip()
    fuzzy_description = request.GET.get('property_fuzzy_description', '').strip()
    
    search_performed = False
    search_type = None
    ai_messages = []
    corrected_query = ""
    extracted_info = {}
    
    # Search by property ID
    if property_id:
        search_performed = True
        search_type = 'id'
        qs = qs.filter(id__iexact=property_id)
        
        # Save search query
        if request.user.is_authenticated:
            PropertySearchLog.objects.create(
                user=user_profile,
                original_query=property_id,
                corrected_query=property_id,
                search_type='id',
                results_count=qs.count()
            )
    
    # Fuzzy AI search
    elif fuzzy_description:
        search_performed = True
        search_type = 'fuzzy'
        
        # Preprocess the query
        processed = preprocess_query(fuzzy_description)
        corrected_query = processed['corrected']
        extracted_info = processed
        
        # Build intelligent query
        query = Q()
        
        # 1. Text field matching (with corrected query and variations)
        search_terms = [corrected_query] + processed['variations']
        for term in search_terms:
            query |= Q(property_name__icontains=term)
            query |= Q(property_brief_description__icontains=term)
            query |= Q(property_detailed_description__icontains=term)
            query |= Q(keywords__icontains=term)
            query |= Q(location__icontains=term)
            query |= Q(landmark__icontains=term)
        
        # 2. City matching with fuzzy logic
        cities = City.objects.all()
        extracted_city = extract_city(corrected_query, cities)
        if extracted_city:
            query |= Q(city__name__icontains=extracted_city)
            extracted_info['city'] = extracted_city
        
        # 3. Property type matching
        property_type = extract_property_type(corrected_query, Property.PROPERTY_TYPES)
        if property_type:
            query |= Q(property_type=property_type)
            extracted_info['property_type'] = property_type
        
        # 4. Property status matching
        description_lower = corrected_query.lower()
        for status_code, status_label in Property.PROPERTY_STATUSES:
            if status_label.lower() in description_lower:
                query |= Q(property_status=status_code)
        
        # 5. Boolean features matching
        keywords_map = {
            'pet': Q(pets_allowed=True),
            'gated': Q(is_gated=True),
            'featured': Q(is_featured=True),
            'luxury': Q(property_type__icontains='luxury'),
            'beach': Q(property_type__icontains='beach'),
            'student': Q(property_type__icontains='student'),
        }
        
        for keyword, q_obj in keywords_map.items():
            if keyword in description_lower:
                query |= q_obj
        
        # 6. Bedroom/Bathroom matching
        if processed['bedrooms']:
            query |= Q(property_beds=processed['bedrooms'])
        if processed['bathrooms']:
            query |= Q(property_baths=processed['bathrooms'])
        
        # 7. Price range matching
        price_range = processed['price_range']
        if price_range['min'] or price_range['max']:
            if price_range['min']:
                query |= Q(property_price__gte=price_range['min'])
            if price_range['max']:
                query |= Q(property_price__lte=price_range['max'])
        
        # 8. Area matching (for larger numbers)
        for num in processed['numbers']:
            if num > 20:  # Likely area in sqft
                query |= Q(
                    property_area_sqft__gte=num * 0.8,
                    property_area_sqft__lte=num * 1.2
                )
        
        # Apply the combined query
        qs = qs.filter(query).distinct()
        
        # Apply PostgreSQL full-text search for better ranking
        if corrected_query:
            search_vector = (
                SearchVector('property_name', weight='A') +
                SearchVector('property_brief_description', weight='B') +
                SearchVector('keywords', weight='B') +
                SearchVector('location', weight='C')
            )
            search_query = SearchQuery(corrected_query)
            
            # Try to apply search ranking
            try:
                qs = qs.annotate(
                    search=search_vector,
                    rank=SearchRank(search_vector, search_query)
                ).filter(search=search_query).order_by('-rank')
            except Exception:
                # Fallback if full-text search fails
                pass
        
        # Generate property highlights for AI response
        property_highlights = {}
        if qs.exists():
            # Get common bedrooms count
            bedroom_counts = qs.values('property_beds').annotate(
                count=Count('property_beds')
            ).order_by('-count').first()
            if bedroom_counts and bedroom_counts['property_beds']:
                property_highlights['bedrooms'] = bedroom_counts['property_beds']
            
            # Get price range
            prices = qs.values_list('property_price', flat=True)
            if prices:
                property_highlights['price_range'] = {
                    'min': min(prices),
                    'max': max(prices)
                }
            
            # Get most common location
            location_counts = qs.values('city__name').annotate(
                count=Count('city__name')
            ).order_by('-count').first()
            if location_counts:
                property_highlights['location'] = location_counts['city__name']
            
            # Get property type
            if extracted_info.get('property_type'):
                type_label = dict(Property.PROPERTY_TYPES).get(
                    extracted_info['property_type'], 
                    extracted_info['property_type']
                )
                property_highlights['type'] = type_label
        
        # Generate AI messages
        try:
            ai_messages = AIResponseGenerator.generate_messages(
                user_name=request.user.first_name if request.user.is_authenticated else "",
                is_authenticated=request.user.is_authenticated,
                total_results=qs.count(),
                search_query=fuzzy_description,
                corrected_query=corrected_query,
                corrections=processed['corrections'],
                extracted_info=extracted_info,
                property_highlights=property_highlights
            )
        except Exception:
            # Fallback to simple messages
            ai_messages = AIResponseGenerator.generate_simple_message(
                qs.count(), 
                fuzzy_description
            )
        
        # Save search query to database
        search_record = PropertySearchLog(
            user=user_profile if request.user.is_authenticated else None,
            original_query=fuzzy_description,
            corrected_query=corrected_query,
            search_type='fuzzy',
            results_count=qs.count(),
            extracted_bedrooms=processed.get('bedrooms'),
            extracted_bathrooms=processed.get('bathrooms'),
            extracted_price_min=price_range.get('min'),
            extracted_price_max=price_range.get('max'),
            extracted_city=extracted_info.get('city', ''),
            extracted_property_type=extracted_info.get('property_type', ''),
        )
        search_record.save()
    
    # Paginate results
    page_number = request.GET.get('page', 1)
    paginator = Paginator(qs.order_by('-created_at'), 10)
    properties_page = paginator.get_page(page_number)
    
    # Build additional context
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    if PrivacyPolicy.objects.exists():
        latest_privacy_policy = request.build_absolute_uri(
            PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
        )
    if TermsAndConditions.objects.exists():
        latest_terms_and_conditions = request.build_absolute_uri(
            TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
        )
    
    latest_blogs = Blog.objects.filter(
        is_reported=False, 
        is_active=True
    ).order_by('-created_at')[:2]
    
    # Data for dynamic dropdowns
    cities = City.objects.annotate(property_count=Count('properties'))
    property_types = Property.PROPERTY_TYPES
    
    context = {
        'cities': cities,
        'webdata': webdata,
        'services': services,
        'property_id': property_id,
        'search_type': search_type,
        'user_profile': user_profile,
        'latest_blogs': latest_blogs,
        'properties': properties_page,
        'property_types': property_types,
        'search_performed': search_performed,
        'fuzzy_description': fuzzy_description,
        'corrected_query': corrected_query,
        'ai_messages': json.dumps(ai_messages), 
        'extracted_info': extracted_info,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
        'total_results': paginator.count if search_performed else 0,
    }
    
    return render(request, 'frontend/components/Property/property_list.html', context)




def property_search(request):
    user_profile = None  

    if request.user.is_authenticated:
        try:
            user_profile = request.user.userprofile
        except AttributeError:  
            
            pass
    # Base queryset: active, non-reported, unsold/leased/rented/invested properties.
    qs = Property.objects.filter(
        is_reported=False,
        is_active=True,
        is_sold=False,
        is_leased=False,
        is_rented=False,
        is_invested=False
    )
    
    # Retrieve search parameters.
    country = request.GET.get('country', '')
    beds = request.GET.get('beds', '')
    property_type = request.GET.get('propertyType', '')
    
    # Filter by County/City.
    if country:
        qs = qs.filter(city__name__iexact=country)
    
    # Filter by number of bedrooms.
    if beds:
        try:
            beds_value = int(beds)
        except ValueError:
            beds_value = None
        if beds_value is not None:
            # If the value is 5, assume it means 5 or more bedrooms.
            if beds_value == 5:
                qs = qs.filter(property_beds__gte=5)
            else:
                qs = qs.filter(property_beds=beds_value)
    
    # Filter by property type.
    if property_type:
        qs = qs.filter(property_type=property_type)
    
    # Paginate the filtered results.
    page_number = request.GET.get('page', 1)
    paginator = Paginator(qs.order_by('-created_at'), 10)
    properties_page = paginator.get_page(page_number)
    
    # Build additional context.
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    if PrivacyPolicy.objects.exists():
        latest_privacy_policy = request.build_absolute_uri(
            PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url
        )
    if TermsAndConditions.objects.exists():
        latest_terms_and_conditions = request.build_absolute_uri(
            TermsAndConditions.objects.order_by('-uploaded_at').first().document.url
        )
    
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    
    # Data for dynamic dropdowns in the search form.
    cities = City.objects.annotate(property_count=Count('properties'))
    property_types = Property.PROPERTY_TYPES

    context = {
        'cities': cities,
        'webdata': webdata,
        'services': services,
        'user_profile':user_profile,
        'latest_blogs': latest_blogs,
        'properties': properties_page,
        'property_types': property_types,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    
    return render(request, 'frontend/components/Property/property_list.html', context)

def save_property(request, property_id):
    if request.method != 'POST' and not request.headers.get('x-requested-with') == 'XMLHttpRequest':
        # If not POST and not AJAX, redirect back to property detail or list
        property_obj = get_object_or_404(Property, id=property_id)
        messages.info(request, "Property favorite status can only be toggled via the heart icon.")
        return redirect('property_detail', slug=property_obj.slug)
    
    if request.user.is_authenticated:
        try:
            property_obj = get_object_or_404(Property, id=property_id)
            user_profile = request.user.userprofile

            if property_obj in user_profile.saved_properties.all():
                user_profile.saved_properties.remove(property_obj)
                action = 'removed'
                message = f"You have removed '{property_obj.property_name}' from your saved properties."
                # Log activity
                log_activity(
                    request.user,
                    'Property Removed from Favorites',
                    f"Property '{property_obj.property_name}' was removed from favorites by {request.user.email}.",
                    ip_address=get_client_ip(request),
                    user_agent=request.META.get('HTTP_USER_AGENT', 'unknown')
                )
            else:
                user_profile.saved_properties.add(property_obj)
                action = 'added'
                message = f"'{property_obj.property_name}' has been added to your saved properties."
                # Log activity
                log_activity(
                    request.user,
                    'Property Saved to Favorites',
                    f"Property '{property_obj.property_name}' was saved to favorites by {request.user.email}.",
                    ip_address=get_client_ip(request),
                    user_agent=request.META.get('HTTP_USER_AGENT', 'unknown')
                )

            return JsonResponse({'status': 'success', 'action': action, 'message': message})

        except Exception as e:
            # Log the error
            log_activity(
                request.user,
                'Error in saving property',
                f"Error in save_property function: {str(e)}",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'unknown')
            )
            return JsonResponse({
                'status': 'error',
                'message': "An error occurred while saving the property. Please try again."
            }, status=500)
    else:
        # User is not authenticated
        saved_properties = request.session.get('saved_properties', [])

        property_id_str = str(property_id)  # Convert to string for consistency

        if property_id_str in saved_properties:
            saved_properties.remove(property_id_str)
            action = 'removed'
            message = "Property removed from your temporary favorites."
        else:
            saved_properties.append(property_id_str)
            action = 'added'
            message = "Property added to your temporary favorites."

        request.session['saved_properties'] = saved_properties

        return JsonResponse({
            'status': 'success',
            'action': action,
            'message': message,
            'temporary': True  # Flag to indicate session-based save
        })

def property_favorite(request):
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    user_profile = request.user.userprofile
    saved_properties = user_profile.saved_properties.all()
    context = {
        'saved_properties':saved_properties,
        'user_profile': user_profile,
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/Property/property_favorite.html', context)

@login_required
def report_property(request, slug):
    property_obj = get_object_or_404(Property, slug=slug)

    # If the property is already inactive, redirect to a safe URL.
    if not property_obj.is_active:
        log_activity(
            request.user,
            'Report Attempt',
            f'User {request.user.username} attempted to report an already inactive property "{property_obj.property_name}".',
            ip_address=get_client_ip(request),
            user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
        )
        messages.info(request, "This property has already been reported and is no longer available.")
        return redirect('property_list')  # Use a safe URL.

    # Check if the user has already reported this property.
    if PropertyReport.objects.filter(reporter=request.user.userprofile, property=property_obj).exists():
        log_activity(
            request.user,
            'Duplicate Report',
            f'User {request.user.username} attempted to report property "{property_obj.property_name}" multiple times.',
            ip_address=get_client_ip(request),  
            user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
        )
        messages.info(request, "You have already reported this property.")
        return redirect('property_list')

    if request.method == 'POST':
        reason = request.POST.get('reason', '').strip() or 'No reason provided.'

        try:
            # Create the property report.
            PropertyReport.objects.create(
                reporter=request.user.userprofile,
                property=property_obj,
                reason=reason
            )
            # Refresh the property from the DB to pick up any changes made by the signal.
            property_obj.refresh_from_db()
            
            # Log the report.
            log_activity(
                request.user,
                'Report Property',
                f'User {request.user.username} reported property "{property_obj.property_name}" for reason: {reason}.',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
            
            # Notify the user. If the property became inactive due to reaching the threshold,
            # let them know that it’s now been removed.
            if not property_obj.is_active:
                messages.info(
                    request, 
                    "Thank you for reporting this property. It has now reached the report threshold and is no longer available."
                )
            else:
                messages.success(request, "Thank you for reporting the property.")
                
        except Exception as e:
            # Log any unexpected errors.
            log_activity(
                request.user,
                'Report Property Exception',
                f'Error reporting property "{property_obj.property_name}": {str(e)}',
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
            )
            messages.error(request, "There was an error reporting the property. Please try again.")
            return redirect('property_list')

        # Redirect to a safe URL.
        return redirect('property_list')
    return redirect('property_list')

def reset_property_report(request, property_id):
    property = get_object_or_404(Property, id=property_id)

    ip_address=get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')

    try:
        if not property.is_reported:
            messages.info(request, f"Property '{property.property_name}' is not flagged as reported.")
            return redirect('Dashboard') 

        property.is_reported = False
        property.is_active = True
        property.report_count = 0
        property.save()

        messages.success(request, f"The report status for the Property '{property.property_name}' has been reset successfully.")
        log_activity(
            request.user,
            'Property Report Status Reset',
            f"Property '{property.property_name}' Report Status Reset successfully at {now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        return redirect('Dashboard')

    except Exception as e:
        log_activity(
            request.user,
            'Property Report Status Reset Error',
            f"Error Reseting Report Status  for the Property: '{property.property_name}': {str(e)} at {now()} by {request.user.email}",
            ip_address=ip_address,
            user_agent=user_agent
        )
        messages.error(request, f"There was an error resetting the Property report status.")
        return redirect('Dashboard')

def buy_or_sell (request):
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    context = {
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/Bridge/buy_or_sell.html', context)

def jobs (request):
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    context = {
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/Bridge/jobs.html', context)

def Invest(request):
    webdata = WebData.objects.first()
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
    investment_active_properties = Property.objects.filter(property_status='for_investment', is_reported=False, is_active=True, is_featured=True, is_sold=False, is_leased=False, is_rented=False, is_invested=False).order_by('-created_at')
    property_types = Property.PROPERTY_TYPES
    groups = []
    for type_value, type_label in property_types:
        qs = investment_active_properties.filter(property_type=type_value)
        # Include only types that have properties
        if qs.exists():
            groups.append((type_value, type_label, qs))
        
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    context = {
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'groups': groups,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/Invest/invest.html', context)


def Donate(request):
    webdata = WebData.objects.first()
    services = Service.objects.order_by('-created_at')[:3]
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
    context = {
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'services': services,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/Donate/donate.html', context)


def contact(request):
    from django.core.cache import cache
    
    webdata = WebData.objects.first()
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    latest_blogs = Blog.objects.filter(is_reported=False, is_active=True).order_by('-created_at')[:2]
        
    user = request.user if request.user.is_authenticated else None
    
    if request.method == 'POST':
        # ==============================================================
        # RATE LIMITING - Prevent contact form abuse
        # ==============================================================
        ip_address = get_client_ip(request) or 'unknown'
        
        # Rate limit keys
        short_term_key = f"contact_rate_limit_short_{ip_address}"  # 5-minute window
        daily_key = f"contact_rate_limit_daily_{ip_address}"       # 24-hour window
        
        # Get current counts
        short_term_count = cache.get(short_term_key, 0)
        daily_count = cache.get(daily_key, 0)
        
        # Rate limit thresholds
        SHORT_TERM_LIMIT = 2   # Max 2 messages per 5 minutes
        DAILY_LIMIT = 5        # Max 5 messages per day
        SHORT_TERM_WINDOW = 5 * 60       # 5 minutes in seconds
        DAILY_WINDOW = 24 * 60 * 60      # 24 hours in seconds
        
        # Check daily limit first (more restrictive)
        if daily_count >= DAILY_LIMIT:
            # Log the rate limit hit
            ActivityLog.objects.create(
                user=user,
                action="Contact Form Rate Limited (Daily)",
                details=f"IP {ip_address} exceeded daily contact limit ({daily_count} attempts)",
                ip_address=ip_address,
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
                status_code=429  # Too Many Requests
            )
            messages.error(
                request, 
                f"You have reached the daily message limit. "
                f"Please call us at {webdata.phone_inquiries if webdata else 'our office'} or "
                f"email us directly at {webdata.email_support if webdata else 'support@mirakohomes.com'}. "
                f"You can also try again tomorrow."
            )
            return redirect('contact')
        
        # Check short-term limit
        if short_term_count >= SHORT_TERM_LIMIT:
            # Log the rate limit hit
            ActivityLog.objects.create(
                user=user,
                action="Contact Form Rate Limited (Short-term)",
                details=f"IP {ip_address} exceeded short-term contact limit ({short_term_count} attempts in 5 min)",
                ip_address=ip_address,
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
                status_code=429  # Too Many Requests
            )
            messages.warning(
                request, 
                f"You are sending messages too quickly. Please wait a few minutes and try again, "
                f"or call us at {webdata.phone_inquiries if webdata else 'our office'} or "
                f"email us directly at {webdata.email_support if webdata else 'support@mirakohomes.com'}."
            )
            return redirect('contact')
        
        # ==============================================================
        # END RATE LIMITING
        # ==============================================================
        
        full_name = request.POST.get('full_name')
        phone_number = request.POST.get('phone_number')
        email = request.POST.get('email')
        message_text = request.POST.get('message')
        
        # ==============================================================
        # HONEYPOT VALIDATION - Block bots
        # ==============================================================
        honeypot = request.POST.get('website', '')
        if honeypot:
            # Bot detected - honeypot field was filled
            ActivityLog.objects.create(
                user=user,
                action="Contact Form Bot Detected",
                details=f"Honeypot triggered from IP {ip_address}. Honeypot value: {honeypot[:100]}",
                ip_address=ip_address,
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
                status_code=403  # Forbidden
            )
            # Silently reject (don't give bots feedback)
            messages.error(request, 'There was an error processing your request.')
            return redirect('contact')
        # ==============================================================

        # Basic validation
        if not full_name or not phone_number or not email or not message_text:
            messages.error(request, 'All fields are required.')
            return redirect('contact')  # Redirect back to the contact page

        try:
            # Save the contact message
            contact = Contact(full_name=full_name, phone_number=phone_number, email=email, message=message_text)
            contact.full_clean()  # Validate the model before saving
            contact.save()
            
            # ==============================================================
            # INCREMENT RATE LIMIT COUNTERS
            # ==============================================================
            # Increment short-term counter (5-minute window)
            if cache.get(short_term_key) is None:
                cache.set(short_term_key, 1, SHORT_TERM_WINDOW)
            else:
                cache.incr(short_term_key)
            
            # Increment daily counter (24-hour window)
            if cache.get(daily_key) is None:
                cache.set(daily_key, 1, DAILY_WINDOW)
            else:
                cache.incr(daily_key)
            # ==============================================================

            # Log the successful contact form submission
            ActivityLog.objects.create(
                user=user,
                action="Contact Form Submission",
                details=f"Contact form submitted by {full_name} ({email})",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
                status_code=200  # OK
            )
            # Add newsletter subscription if not exists
            if not NewsletterSubscription.objects.filter(email=email).exists():
                NewsletterSubscription.objects.create(email=email)

            # Prepare context for admin email
            admin_context = {
                'Senders_Name': full_name,
                'Senders_Email': email,  
                'Senders_Phone': phone_number,  
                'Senders_Message': message_text,
                'latest_privacy_policy': latest_privacy_policy,
                'latest_terms_and_conditions': latest_terms_and_conditions,
                'Senders_Message_date': contact.created_at.strftime('%Y-%m-%d')
            }

            # Send notification email to admin
            email_subject_admin = 'New inquiry from Mirako Homes'
            email_body_admin = render_to_string('frontend/components/Emails/alert_contact_form_message_to_admin.html', admin_context)
            send_html_email(
                to_email=settings.SUPPORT_EMAIL,  
                subject=email_subject_admin,
                html_content=email_body_admin,
                from_email=settings.DEFAULT_FROM_EMAIL
            )

            messages.success(request, 'Thank you for contacting us!')
            return redirect('contact')  # Redirect to avoid resubmission

        except ValidationError as ve:
            messages.error(request, f"Validation error: {', '.join(ve.messages)}")
            return redirect('contact')

        except Exception as e:
            ActivityLog.objects.create(
                user=user,
                action="Error Saving Contact Form",
                details=f"Error: {str(e)}",
                ip_address=get_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', 'Unknown'),
                status_code=500  # Internal Server Error
            )
            
            messages.error(request, f"Something went wrong: {str(e)}")  # Return the exception message
            return redirect('contact')

    context = {
        'webdata': webdata,
        'latest_blogs': latest_blogs,
        'latest_privacy_policy': latest_privacy_policy,
        'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/main/contact.html', context)

def admin_email(request):
    webdata = WebData.objects.first()
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    context = {
    "webdata": webdata,
    'latest_privacy_policy': latest_privacy_policy,
    'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/Emails/alert_contact_form_message_to_admin.html',context)

def sender_email(request):
    webdata = WebData.objects.first()
    latest_privacy_policy = None
    latest_terms_and_conditions = None
    # Check if Privacy Policy exists and build absolute URL
    if PrivacyPolicy.objects.exists():latest_privacy_policy = request.build_absolute_uri(PrivacyPolicy.objects.order_by('-uploaded_at').first().document.url)
    # Check if Terms and Conditions exists and build absolute URL
    if TermsAndConditions.objects.exists():latest_terms_and_conditions = request.build_absolute_uri(TermsAndConditions.objects.order_by('-uploaded_at').first().document.url)
        
    context = {
    "webdata": webdata,
    'latest_privacy_policy': latest_privacy_policy,
    'latest_terms_and_conditions': latest_terms_and_conditions,
    }
    return render(request, 'frontend/components/Emails/thank_you_contact_form_to_senders.html',context)


def robots_txt(request):
    """Serve robots.txt from the root directory."""
    try:
        with open(os.path.join(settings.BASE_DIR, 'robots.txt'), 'r') as f:
            content = f.read()
        return HttpResponse(content, content_type="text/plain")
    except FileNotFoundError:
        return HttpResponse("User-agent: *\nDisallow:", content_type="text/plain")


def sitemap_xml(request):
    """Serve sitemap.xml from the root directory."""
    try:
        with open(os.path.join(settings.BASE_DIR, 'sitemap.xml'), 'r') as f:
            content = f.read()
        return HttpResponse(content, content_type="application/xml")
    except FileNotFoundError:
        return HttpResponse(status=404)


def favicon(request):
    """Serve favicon.ico if it exists in the static directory."""
    # Try to find favicon in static files or from WebData
    webdata = WebData.objects.first()
    if webdata and webdata.favicon:
        return redirect(webdata.favicon.url)
    
    # Fallback to static/favicon.ico
    return redirect(settings.STATIC_URL + 'assets/images/favicon.ico')


def asset_links(request):
    """Serve .well-known/assetlinks.json for Android App Links."""
    file_path = os.path.join(settings.BASE_DIR, '.well-known', 'assetlinks.json')
    if os.path.exists(file_path):
        with open(file_path, 'r') as f:
            return HttpResponse(f.read(), content_type="application/json")
    
    # Return empty list if not found
    return JsonResponse([], safe=False)

