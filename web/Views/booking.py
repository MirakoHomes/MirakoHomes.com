import uuid
import requests
from datetime import timedelta
from urllib.parse import quote
from django.conf import settings
from django.utils import timezone
from decimal import Decimal, InvalidOperation
from django.http import JsonResponse, HttpResponse
from django.views.decorators.csrf import csrf_exempt
from django.shortcuts import render, redirect, get_object_or_404

from ..models.WebData import WebData
from ..forms import PropertyBookingForm
from ..models.users.UserProfile import PropertyBooking
from ..utils.utils import log_activity,user_authenticated, send_html_email, get_client_ip, user_is_manager, user_is_manager_or_writer, user_is_manager_or_is_property_owner, get_pesapal_access_token, submit_pesapal_payment, register_ipn, update_property_featured_status, notify_support


def property_booking(request):
    """Handle property booking form submission and payment initiation"""
    ip_address = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    if request.method == 'POST':
        form = PropertyBookingForm(request.POST)
        
        if form.is_valid():
            booking = form.save(commit=False)
            
            # Set amount based on booking type
            booking.amount = settings.BOOKING_PRICE_BY_TYPE.get(
                booking.booking_type,
                settings.BOOKING_PRICE_BY_TYPE["full_tour"]  
            )
            
            # Generate unique payment reference
            payment_id = uuid.uuid4().hex
            booking.pesapal_payment_reference = payment_id
            booking.booking_id = f"BK{uuid.uuid4().hex[:8].upper()}"
            booking.save()
            
            # Get Pesapal access token
            access_token = get_pesapal_access_token()
            if not access_token:
                log_activity(
                    None,
                    'Error',
                    f"Payment service unavailable - token_error for booking {booking.booking_id}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                return JsonResponse({
                    'success': False,
                    'message': 'Payment service unavailable. Please try again later.'
                }, status=500)
            
            # Register IPN
            ipn_notification_type = "GET"
            ipn_id = register_ipn(access_token, settings.PESAPAL_IPN_URL, ipn_notification_type)
            if not ipn_id:
                log_activity(
                    None,
                    'Error',
                    f"Failed to register IPN URL for booking {booking.booking_id}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                return JsonResponse({
                    'success': False,
                    'message': 'Failed to register payment notification.'
                }, status=500)
            
            # Format phone number
            if booking.phone.startswith("+254"):
                phone = "0" + booking.phone[4:]
            elif booking.phone.startswith("254"):
                phone = "0" + booking.phone[3:]
            else:
                phone = booking.phone
            
            # Prepare payment data
            payment_data = {
                'id': payment_id,
                'currency': 'KES',
                'amount': str(booking.amount),
                'description': f'{booking.get_booking_type_display_short()} - {booking.booking_id}',
                'callback_url': settings.PESAPAL_BOOKING_CALLBACK_URL,
                'cancellation_url': settings.PESAPAL_BOOKING_CANCEL_URL,
                'redirect_mode': "",
                'notification_id': ipn_id,
                'branch': "Mirako Homes - HQ",
                "billing_address": {
                    "email_address": booking.email,
                    "phone_number": phone,
                    "country_code": "KE",
                    "first_name": booking.first_name,
                    "middle_name": "",
                    "last_name": booking.last_name,
                    "line_1": "",
                    "line_2": "",
                    "city": "",
                    "state": "",
                    "postal_code": "",
                    "zip_code": ""
                }
            }
            
            # Submit payment to Pesapal
            pesapal_url = submit_pesapal_payment(access_token, payment_data)
            if not pesapal_url:
                log_activity(
                    None,
                    'Error',
                    f"Failed to initiate payment for booking {booking.booking_id}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                return JsonResponse({
                    'success': False,
                    'message': 'Failed to initiate payment. Please try again.'
                }, status=500)
            
            log_activity(
                None,
                'Info',
                f"Payment initiated for booking {booking.booking_id} with payment ID {payment_id}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
            return JsonResponse({
                'success': True,
                'redirect_url': pesapal_url
            })
        else:
            # Return form errors
            errors = {}
            for field, error_list in form.errors.items():
                errors[field] = [str(error) for error in error_list]
            
            return JsonResponse({
                'success': False,
                'errors': errors
            }, status=400)
    
    # GET request - show form
    form = PropertyBookingForm()
    webdata = WebData.objects.first()
    
    context = {
        'form': form,
        'webdata': webdata,
    }
    return render(request, 'frontend/components/property_booking.html', context)


@csrf_exempt
def pesapal_booking_ipn(request):
    """Handle Pesapal IPN notifications for bookings"""
    try:
        data = request.POST if request.method == 'POST' else request.GET
        ip_address = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
        
        log_activity(
            None,
            'Pesapal Booking IPN Info',
            f"Incoming IPN Request: {data}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        
        notification_type = data.get('OrderNotificationType')
        if not notification_type:
            log_activity(
                None,
                'Pesapal Booking IPN Error',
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
                'Pesapal Booking IPN Error',
                "Missing tracking ID or merchant reference in IPN request",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Missing tracking data", status=400)
        
        # Fetch the booking
        try:
            booking = PropertyBooking.objects.get(pesapal_payment_reference=merchant_reference)
        except PropertyBooking.DoesNotExist:
            log_activity(
                None,
                'Pesapal Booking IPN Error',
                f"Booking not found for merchant reference: {merchant_reference}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            return HttpResponse("Booking not found", status=404)
        
        # Get Pesapal access token
        access_token = get_pesapal_access_token()
        if not access_token:
            log_activity(
                None,
                'Pesapal Booking IPN Error',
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
                'Pesapal Booking IPN Info',
                f"Transaction status data: {status_data}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
        except requests.exceptions.RequestException as e:
            log_activity(
                None,
                'Pesapal Booking IPN Error',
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
        
        # Update booking based on payment status
        payment_status = status_data.get('payment_status_description')
        booking.pesapal_transaction_status = payment_status
        
        if payment_status and payment_status.upper() == 'COMPLETED':
            booking.status = 'completed'
            booking.pesapal_payment_date = timezone.now()
            booking.pesapal_status_data = status_data
            booking.order_tracking_id = tracking_id
            booking.order_merchant_reference = merchant_reference
            booking.order_notification_type = notification_type
            booking.save()
            
            log_activity(
                None,
                'Pesapal Booking IPN Info',
                f"Booking {booking.booking_id} payment completed",
                ip_address=ip_address,
                user_agent=user_agent,
            )
        else:
            booking.save()
        
        response_data = {
            "orderNotificationType": notification_type,
            "orderTrackingId": tracking_id,
            "orderMerchantReference": merchant_reference,
            "status": 200
        }
        
        return JsonResponse(response_data)
    
    except Exception as e:
        ip_address = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
        log_activity(
            None,
            'Pesapal Booking IPN Error',
            f"Unexpected error in pesapal_booking_ipn: {e}",
            ip_address=ip_address,
            user_agent=user_agent,
        )
        return JsonResponse({
            "status": 500
        }, status=500)
    
    
@csrf_exempt
def pesapal_booking_callback(request):
    """Handle Pesapal callback for bookings"""
    order_tracking_id = request.GET.get('OrderTrackingId')
    order_merchant_reference = request.GET.get('OrderMerchantReference')
    order_notification_type = request.GET.get('OrderNotificationType')
    
    ip_address = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', 'Unknown')
    
    log_activity(
        None,
        'Pesapal Booking Callback Info',
        f"Incoming callback: OrderTrackingId={order_tracking_id}, OrderMerchantReference={order_merchant_reference}",
        ip_address=ip_address,
        user_agent=user_agent,
    )
    
    payment_success = False
    message = "Booking not found or payment is pending."
    booking = None
    whatsapp_link = "#"
    
    try:
        booking = PropertyBooking.objects.get(pesapal_payment_reference=order_merchant_reference)
        
        booking.order_tracking_id = order_tracking_id
        booking.order_merchant_reference = order_merchant_reference
        booking.order_notification_type = order_notification_type
        
        # Query Pesapal API to get the actual transaction status
        try:
            # Get access token
            access_token = get_pesapal_access_token()
            
            if not access_token:
                raise Exception("Failed to get Pesapal access token")
            
            headers = {
                'Authorization': f'Bearer {access_token}',
                'Content-Type': 'application/json',
            }
            
            # Query transaction status - Use the same URL format as IPN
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
                
                # Update booking with the status
                booking.pesapal_transaction_status = transaction_status
                booking.pesapal_status_data = status_data
                booking.save()
                
                log_activity(
                    None,
                    'Pesapal Status Query',
                    f"Status retrieved for booking {booking.booking_id}: {transaction_status}, Full data: {status_data}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                
                # Check if payment is completed
                if transaction_status in ['COMPLETED', 'SUCCESS']:
                    payment_success = True
                    booking.status = 'completed'
                    booking.pesapal_payment_date = timezone.now()
                    booking.save()
                    
                    message = "Your booking payment was successful! We will contact you shortly to confirm your appointment."
                    
                    # Generate WhatsApp message
                    whatsapp_message = f"""🏡 BOOKING CONFIRMATION

                    Booking ID: {booking.booking_id}
                    Name: {booking.first_name} {booking.last_name}
                    Email: {booking.email}
                    Phone: {booking.phone}
                    Property Location: {booking.property_location}
                    Scheduled Date: {booking.preferred_date.strftime('%B %d, %Y')} at {booking.preferred_time.strftime('%I:%M %p')}
                    Service Type: {booking.get_booking_type_display()}
                    Amount Paid: KES {booking.amount:.2f}

                    Order Tracking ID: {order_tracking_id or 'N/A'}
                    Order Reference: {order_merchant_reference or 'N/A'}

                    Payment Status: COMPLETED ✅"""
                    
                    # Get booking WhatsApp number from settings
                    booking_whatsapp_number = settings.BOOKING_OFFICE_WHATSAPP_NUMBER
                    
                    # Remove any non-numeric characters from phone number
                    clean_number = ''.join(filter(str.isdigit, booking_whatsapp_number))
                    
                    # Generate WhatsApp link
                    whatsapp_link = f"https://wa.me/{clean_number}?text={quote(whatsapp_message)}"
                    
                    log_activity(
                        None,
                        'Pesapal Booking Callback Info',
                        f"Payment successful for booking {booking.booking_id}",
                        ip_address=ip_address,
                        user_agent=user_agent,
                    )
                else:
                    message = f"Your booking payment status is: {transaction_status}. Please contact support if you believe this is an error."
                    log_activity(
                        None,
                        'Pesapal Booking Callback Warning',
                        f"Payment status '{transaction_status}' for booking {booking.booking_id}",
                        ip_address=ip_address,
                        user_agent=user_agent,
                    )
            else:
                # If status query fails, save booking anyway
                booking.save()
                message = "Payment received but status verification pending. We will contact you shortly."
                log_activity(
                    None,
                    'Pesapal Booking Callback Error',
                    f"Failed to query status for booking {booking.booking_id}. Response code: {response.status_code}, Response: {response.text}",
                    ip_address=ip_address,
                    user_agent=user_agent,
                )
                
        except requests.exceptions.Timeout:
            # If API call times out, save booking anyway
            booking.save()
            message = "Payment received but status verification pending. We will contact you shortly."
            log_activity(
                None,
                'Pesapal Booking Callback Error',
                f"Timeout querying status for booking {booking.booking_id}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
        except requests.exceptions.RequestException as e:
            # If API call fails, save booking anyway
            booking.save()
            message = "Payment received but status verification pending. We will contact you shortly."
            log_activity(
                None,
                'Pesapal Booking Callback Error',
                f"Request exception querying status for booking {booking.booking_id}: {str(e)}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
        except Exception as e:
            # If any other error occurs, save booking anyway
            booking.save()
            message = "Payment received but status verification pending. We will contact you shortly."
            log_activity(
                None,
                'Pesapal Booking Callback Error',
                f"Exception querying status for booking {booking.booking_id}: {str(e)}",
                ip_address=ip_address,
                user_agent=user_agent,
            )
            
    except PropertyBooking.DoesNotExist:
        message = "Booking not found."
        log_activity(
            None,
            'Pesapal Booking Callback Error',
            f"Booking not found for merchant reference: {order_merchant_reference}",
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
        "booking": booking,
        "whatsapp_link": whatsapp_link,
    }
    
    return render(request, 'frontend/components/booking_payment_status.html', context)









