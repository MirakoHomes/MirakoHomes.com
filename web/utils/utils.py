import requests
from django.core.mail import send_mail
from django.conf import settings
from django.utils import timezone
from django.core.cache import cache
from django.shortcuts import redirect
from django.core.mail.backends.smtp import EmailBackend
from django.core.files.storage import FileSystemStorage

from ..models.WebData import WebData
from ..models.ActivityLog import ActivityLog
from ..models.property.Property import Property
from ..models.users.UserProfile import UserProfile, UserSubscription

import os
import resend
import ipaddress


resend.api_key = os.environ.get("RESEND_API_KEY") or settings.RESEND_API_KEY




def get_pesapal_access_token():
    auth_url = f"{settings.PESAPAL_API_BASE_URL}/v3/api/Auth/RequestToken"
    headers = {'Content-Type': 'application/json', 'Accept': 'application/json'}
    data = {
        'consumer_key': settings.PESAPAL_CONSUMER_KEY,
        'consumer_secret': settings.PESAPAL_CONSUMER_SECRET,
    }
    
    try:
        response = requests.post(auth_url, json=data, headers=headers)
        print(f"Auth Response: {response.status_code} - {response.text}")  # Debug logging
        response.raise_for_status()
        json_response = response.json()
        
        # Only treat it as an error if the error key has a non-null, truthy value
        if json_response.get('error'):
            print(f"Pesapal Auth Error: {json_response}")
            return None
            
        # Return the token using the correct key name
        return json_response.get('token')
    except Exception as e:
        error_message = str(e)
        print(f"Auth Exception: {str(e)}")
        return None

def submit_pesapal_payment(access_token, payment_data):
    # Update the endpoint to match Pesapal's documentation for payment submission
    submit_url = f"{settings.PESAPAL_API_BASE_URL}/v3/api/Transactions/SubmitOrderRequest"
    headers = {
        'Authorization': f'Bearer {access_token}',
        'Content-Type': 'application/json',
        'Accept': 'application/json',
    }
    
    try:
        response = requests.post(submit_url, json=payment_data, headers=headers)
        print(f"Payment Response: {response.status_code} - {response.text}")  # Debug logging
        response.raise_for_status()
        return response.json().get('redirect_url')
    except Exception as e:
        print(f"Payment Exception: {str(e)}")
        return None

def register_ipn(access_token, ipn_url, ipn_notification_type="GET"):
    register_url = f"{settings.PESAPAL_API_BASE_URL}/v3/api/URLSetup/RegisterIPN"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = {
        "url": ipn_url,  
        "ipn_notification_type": ipn_notification_type 
    }
    try:
        response = requests.post(register_url, json=payload, headers=headers)
        response.raise_for_status()
        json_response = response.json()
        if json_response.get("error"):
            print("IPN Registration error:", json_response.get("error"))
            return None
        return json_response.get("ipn_id")
    except requests.exceptions.RequestException as e:
        print("IPN Registration exception:", e)
        return None
        

def update_property_featured_status(user_profile, is_featured):
    Property.objects.filter(owner=user_profile).update(is_featured=is_featured)

def run_once_a_day(func):
    """
    Decorator that ensures the wrapped function runs only once every 24 hours.
    It uses Django's cache framework to store the last run timestamp.
    """
    def wrapper(*args, **kwargs):
        cache_key = f"{func.__name__}_last_run"
        last_run = cache.get(cache_key)
        now = timezone.now()
        if last_run:
            time_since_last = now - last_run
            if time_since_last.total_seconds() < 24 * 60 * 60:
                log_activity(
                    action=f"{func.__name__} Skipped",
                    details="Function already executed within the last 24 hours.",
                    status_code=200
                )
                return
        result = func(*args, **kwargs)
        cache.set(cache_key, now, 24 * 60 * 60)  # Cache expires in 24 hours
        return result
    return wrapper

def send_expiration_email(user):
    """
    Sends an email notification to the user about their expired subscription using Resend.
    """
    subject = "Your Subscription Has Expired"
    html_message = f"""
    <div style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
        <p>Dear {user.username},</p>
        
        <p>Your subscription has expired. As a result, your properties are no longer featured 
        and are not being boosted for visibility.</p>
        
        <p>To continue featuring your properties and boost their visibility, please renew 
        your subscription at your earliest convenience.</p>
        
        <p>Best regards,<br>
        The Mirako Homes Team</p>
    </div>
    """
    
    params: resend.Emails.SendParams = {
        "from": settings.DEFAULT_FROM_EMAIL,  # e.g., "Mirako Homes <noreply@mirakohomes.com>"
        "to": [user.email],
        "subject": subject,
        "html": html_message,
    }
    
    try:
        email = resend.Emails.send(params)
        return email
    except Exception as e:
        error_msg = str(e)
        print(f"Failed to send expiration email to {user.email}: {error_msg}")
        if "quota" in error_msg.lower():
            return None
        raise


@run_once_a_day
def deactivate_expired_subscriptions():
    """
    Checks all subscriptions that were paid via Pesapal and have reached their end date.
    For each such subscription:
      - If active, set subscription.is_active to False and update properties.
      - Send an email notification to the user if not notified in the last 3 days.
    Activity and errors are logged using the log_activity function.
    """
    now = timezone.now()
    expired_subscriptions = UserSubscription.objects.filter(
        pesapal_payment_date__isnull=False,
        end_date__lte=now
    ).select_related('user__user')  # Optimize by selecting related UserProfile and User

    processed_count = 0
    emailed_users = set()  # Track users who have been emailed in this run

    for subscription in expired_subscriptions:
        user_profile = subscription.user
        user = user_profile.user  # Django User instance
        try:
            # Deactivate the subscription if it's still active
            if subscription.is_active:
                subscription.is_active = False
                subscription.save(update_fields=['is_active'])
                
                # Unfeature all properties owned by the user
                Property.objects.filter(owner=user_profile, is_featured=True).update(is_featured=False)
                
                processed_count += 1
                
        except Exception as e:
            
            continue  # Skip further processing for this subscription if deactivation failed

        try:
            cache_key = f"user_{user.id}_expiration_email_last_sent"
            last_sent = cache.get(cache_key)
            
            if last_sent:
                time_since_last = now - last_sent
                if time_since_last.total_seconds() < 3 * 24 * 60 * 60:
                    continue
                send_expiration_email(user)
                # Update cache with current time, set timeout to 30 days to retain the timestamp
                cache.set(cache_key, now, 30 * 24 * 60 * 60)
                emailed_users.add(user.id)
                log_activity(
                    user=user,
                    action="Expiration Email Sent",
                    details=f"Expiration email sent to user {user.username}.",
                    status_code=200
                )
        except Exception as e:
            log_activity(
                user=user,
                action="Expiration Email Error",
                details=f"Failed to send email for user {user.username}: {str(e)}",
                status_code=500
            )
    pass
    
def notify_support(user, action, entity_type, entity_name, support_email=None):
    """
    Sends an email notification to the support team for various events using Resend.
    
    :param user: The user who triggered the event.
    :param action: A string describing the action, e.g. "Added" or "Updated".
    :param entity_type: The type of entity, e.g. "Property", "Blog".
    :param entity_name: The name or title of the entity.
    :param support_email: Support email address (optional, falls back to settings).
    """
    # Get support email from parameter or settings
    recipient_email = support_email or getattr(settings, 'SUPPORT_EMAIL', None)
    
    if not recipient_email:
        print("No support email configured. Skipping notification.")
        return
    
    subject = f"{entity_type} {action}: {entity_name}"
    html_message = f"""
    <div style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
        <p>Dear Support Team,</p>
        
        <p>A {entity_type.lower()} has been {action.lower()} by 
        <strong>{user.get_full_name()}</strong>.</p>
        
        <h3>{entity_type} Details:</h3>
        <ul>
            <li><strong>Name:</strong> {entity_name}</li>
        </ul>
        
        <p>Please log in to the admin panel to review the details.</p>
        
        <p>Best regards,<br>
        Mirako Support System</p>
    </div>
    """
    
    params: resend.Emails.SendParams = {
        "from": "Mirako Homes <no-reply@mirakohomes.com>",
        "to": [recipient_email],
        "subject": subject,
        "html": html_message,
    }
    
    try:
        email = resend.Emails.send(params)
        return email
    except Exception as e:
        error_msg = str(e)
        print(f"Failed to send support notification: {error_msg}")
        if "quota" in error_msg.lower():
            return None
        raise

class CustomStorage(FileSystemStorage):
    def __init__(self, *args, **kwargs):
        kwargs["location"] = "media/ckeditor"  
        super().__init__(*args, **kwargs)

def log_activity(user=None, action='', details='', ip_address=None, user_agent=None, status_code=None):
    
    activity = ActivityLog(
        user=user,
        action=action,
        details=details,
        ip_address=ip_address,
        user_agent=user_agent,
        status_code=status_code
    )
    activity.save()

def user_is_manager(user):
    if not user.is_authenticated:
        return False
    try:
        user_profile = UserProfile.objects.get(user=user)
        return user_profile.is_manager
    except UserProfile.DoesNotExist:
        return False
    
def user_is_manager_or_writer(user):
    if not user.is_authenticated:
        return False
    try:
        user_profile = UserProfile.objects.get(user=user)
        return user_profile.is_manager or user_profile.is_writer
    except UserProfile.DoesNotExist:
        return False
    
def user_is_manager_or_is_property_owner(user):
    if not user.is_authenticated:
        return False
    try:
        user_profile = UserProfile.objects.get(user=user)
        return user_profile.is_manager or user_profile.is_property_owner
    except UserProfile.DoesNotExist:
        return False


def user_authenticated(view_func):
    def _wrapped_view(request, *args, **kwargs):
        if request.user.is_authenticated and request.user.is_active:
            return view_func(request, *args, **kwargs)
        return redirect('auth_signin')

    return _wrapped_view


def _clean_ip(raw: str | None) -> str | None:
    if not raw:
        return None
    s = raw.strip()
    if s.startswith('[') and ']' in s:          # [IPv6]:port
        s = s[1:s.index(']')]
    elif '.' in s and s.count(':') == 1:        # IPv4:port
        s = s.split(':', 1)[0]
    try:
        return str(ipaddress.ip_address(s))
    except ValueError:
        return None

def get_client_ip(request) -> str | None:
    # 1) Cloudflare original IP
    cand = _clean_ip(request.META.get('HTTP_CF_CONNECTING_IP'))
    if cand:
        return cand

    # 2) X-Forwarded-For (take the first valid)
    xff = request.META.get('HTTP_X_FORWARDED_FOR')
    if xff:
        for part in (p.strip() for p in xff.split(',') if p.strip()):
            cand = _clean_ip(part)
            if cand:
                return cand

    # 3) X-Real-IP / REMOTE_ADDR
    for key in ('HTTP_X_REAL_IP', 'REMOTE_ADDR'):
        cand = _clean_ip(request.META.get(key))
        if cand:
            return cand

    return None

def get_email_backend():
    """
    Returns a configured instance of the custom email backend.
    """
    webdata = WebData.objects.first()
    if not webdata:
        raise ValueError("WebData configuration is missing.")

    if not all([
        webdata.email_host,
        webdata.email_port,
        webdata.email_host_user,
        webdata.email_host_password
    ]):
        raise ValueError("Incomplete email configuration in WebData.")

    # Configure the backend based on SSL/TLS settings
    return EmailBackend(
        host=webdata.email_host,
        port=webdata.email_port,
        username=webdata.email_host_user,
        password=webdata.email_host_password,
        use_ssl=webdata.email_use_ssl,  
        use_tls=webdata.email_use_tls,  
        fail_silently=False,       
    )
    
    
def send_resend_email(to_email, subject, html_content, from_email=None):
    """
    Generic helper function to send emails via Resend.
    
    :param to_email: Recipient email address (string or list)
    :param subject: Email subject
    :param html_content: HTML content of the email
    :param from_email: Sender email (optional, uses default if not provided)
    """
    if isinstance(to_email, str):
        to_email = [to_email]
    
    params: resend.Emails.SendParams = {
        "from": from_email or settings.DEFAULT_FROM_EMAIL,
        "to": to_email,
        "subject": subject,
        "html": html_content,
    }
    
    try:
        email = resend.Emails.send(params)
        return email
    except Exception as e:
        error_msg = str(e)
        print(f"Failed to send email to {to_email}: {error_msg}")
        if "quota" in error_msg.lower():
            # If it's a quota error, don't re-raise, just log it.
            return None
        raise
    
def send_html_email(to_email, subject, html_content, from_email=None):
    """
    Send HTML email using Resend.
    
    :param to_email: Recipient email (string or list)
    :param subject: Email subject
    :param html_content: HTML content
    :param from_email: Sender email (optional)
    :return: Resend response
    """
    if isinstance(to_email, str):
        to_email = [to_email]
    
    params: resend.Emails.SendParams = {
        "from": from_email or settings.DEFAULT_FROM_EMAIL,
        "to": to_email,
        "subject": subject,
        "html": html_content,
    }
    
    try:
        email = resend.Emails.send(params)
        return email
    except Exception as e:
        error_msg = str(e)
        print(f"Failed to send email to {to_email}: {error_msg}")
        if "quota" in error_msg.lower():
            return None
        raise