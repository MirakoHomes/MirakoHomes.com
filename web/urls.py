from django.conf import settings
from django.urls import path, re_path
from django.conf.urls.static import static
from django.views.static import serve as static_serve
from django.contrib.staticfiles.urls import staticfiles_urlpatterns

from . import views
from .views import *
from .Views import booking



urlpatterns = [
    path('', views.home, name='home'),
    path('about/', views.about, name='about'),
    path('contact-us/', views.contact, name='contact'),
    
    path('book-property/', booking.property_booking, name='property_booking'),
    path('pesapal/booking/ipn/', booking.pesapal_booking_ipn, name='pesapal_booking_ipn'),
    path('pesapal/booking/callback/', booking.pesapal_booking_callback, name='pesapal_booking_callback'),
    
    
    # Authentication 
    path('logout/', views.auth_logout, name='auth_logout'),
    path('auth/signin/', views.auth_signin, name='auth_signin'),
    path('auth/signup/register-find-property/', AuthSeekerSignupView.as_view(), name='auth_signup_s'),
    path('auth/signup/register-list-property/', AuthOwnerSignupView.as_view(), name='auth_signup_o'),
    path('auth/signup/register/jobs/writing/', WriterSignupView.as_view(), name='auth_signup_Writer'),
    
    path('verify/<str:token>/', views.verify_email, name='verify_email'),
    path('auth/pending-verification/', views.auth_wait_screen, name='wait_screen'),
    path('auth/resend-verification-email/', views.resend_verification_email, name='resend_verification_email'),
    path('auth/change-password/', views.change_password, name='change_password'),
    path('deactivate-account/', views.deactivate_account, name='deactivate_account'),
    path('delete-account/', views.delete_account, name='delete_account'),
    path('auth/password-reset/', AuthEmailPasswordResetLinkView.as_view(), name='email_password_reset_link'),
    path('auth/password-reset/<uidb64>/<token>/', views.auth_password_reset_confirm, name='password_reset_confirm'),
    path('reactivate-account/', views.reactivate_account_request, name='reactivate_account_request'),
    path('reactivate-account/<str:token>/', views.reactivate_account_confirm, name='reactivate_account_confirm'),
    
    
    path('dashboard/', views.dashboard, name='Dashboard'),
    path('dashboard/all/users/', views.dashboard_all_users, name="dashboard_all_users"),
    path('dashboard/all/properties/', views.dashboard_all_properties, name="dashboard_all_properties"),
    path('dashboard/all/blogs/', views.dashboard_all_blogs, name="dashboard_all_blogs"),
    
    path('favorite-listings/', views.property_favorite, name='property_favorite'),
    path('dashboard/User/Profile/', views.user_profile, name='user_profile'),
    path('dashboard/User/settings/', views.user_settings, name='user_settings'),
    
    path('dashboard/add-listing/', views.add_listings, name='add_listing'),
    path('dashboard/listings/update/<slug:slug>/', update_listing, name="update_listing"),
    path('dashboard/listings/delete/<slug:slug>/', delete_listing, name="delete_listing"),
    
    path('dashboard/listings/mark_status/<slug:slug>/', mark_property_status, name="mark_property_status"),
    path('dashboard/listings/toggle_active/<slug:slug>/', toggle_property_active, name="toggle_property_active"),
    path('toggle-manager/<slug:user_slug>/', toggle_manager_role, name='toggle_manager_role'),
    
    
    path('blogs/', views.blog_list, name='blogs'),
    path('add-blog/', views.add_blog, name='add_blog'),
    path('blog/detail/<slug:slug>/', blog_detail, name='blog_detail'),
    path('blog/update/<slug:slug>/', views.update_blog, name='update_blog'),
    path('delete_blog/<int:blog_id>/', views.delete_blog, name='delete_blog'),
    path('blog/activate/<int:blog_id>/', views.activate_blog, name='activate_blog'),
    path('blog/reset/report/<int:blog_id>/', views.reset_blog_report, name='reset_blog_report'),
    path('blog/deactivate/<int:blog_id>/', views.deactivate_blog, name='deactivate_blog'),
    path('blog/download-analytics/', views.download_blog_analytics, name='download_blog_analytics'),

    
    path('blog/<slug:slug>/add-comment/', add_comment, name='add_comment'),
    path('comment/<int:comment_id>/delete/', delete_comment, name='delete_comment'),
    path('writers/<slug:slug>/', blog_writer_detail, name='blog_writer_detail'),

    path('download-property_data/', views.download_property_data, name='download_property_data'),
    
    path('rate_user/<int:user_id>/', views.rate_user, name='rate_user'),
    path('report_blog/<slug:slug>/', views.report_blog, name='report_blog'),
    path('report_property/<slug:slug>/', views.report_property, name='report_property'),
    
    
    path('property/detail/<slug:slug>/', views.property_detail, name='property_detail'),
    path('property/admin/detail/<slug:slug>/', views.manager_property_detail, name='manager_property_detail'),
    path('blog/admin/detail/<slug:slug>/', manager_blog_detail, name='manager_blog_detail'),
    
    
    path('property/list/', views.property_list, name='property_list'),
    path('property/<int:property_id>/save/', views.save_property, name='save_property'),
    path('property/reset/report/<int:property_id>/', views.reset_property_report, name='reset_property_report'),
    
    path('city/add/', views.add_city, name='add_city'),
    path('city/update/<slug:slug>/', views.update_city, name='update_city'),
    path('city/delete/<int:city_id>/', views.delete_city, name='delete_city'),
    
    path('buy-or-sell/', views.buy_or_sell, name='buy_or_sell'),
    path('career/jobs/', views.jobs, name='jobs'),
    path('invest/', views.Invest, name='invest'),
    
    
    path('donate/', views.Donate, name='donate'),
    path('reset/password/', views.reset_password, name='reset_password'),
    # path('unauthorized/', unauthorized_access, name='unauthorized_access'),
    path('Support/maintenance', views.maintenance, name='maintenance'),
    path('admins/email/', views.admin_email, name='admin_email'),
    path('sender/email/', views.sender_email, name='sender_email'),
    
    
    path('subscription/', views.change_subscription, name='change_subscription'),
    path('pesapal/callback/', views.pesapal_callback, name='pesapal_callback'),
    path('pesapal/ipn/', views.pesapal_ipn, name='pesapal_ipn'),
    
    path('property/<slug:slug>/pay-access/', views.pay_for_property_access, name='pay_for_property_access'),
    path('pesapal/property-access-callback/', views.pesapal_property_access_callback, name='pesapal_property_access_callback'),
    path('pesapal/property-access-ipn/', views.pesapal_property_access_ipn, name='pesapal_property_access_ipn'),
    
    path('blog/payments/create/<slug:writer_slug>/', create_payment, name='create_payment'),
    path('blog/payments/confirm/<int:payment_id>/', confirm_payment, name='confirm_payment'),
    
    path('search/', property_search, name='property_search'),
    path('ai-search/', views.property_ai_search, name='property_ai_search'),
    
    # Static SEO and System Files
    path('robots.txt', views.robots_txt, name='robots_txt'),
    path('sitemap.xml', views.sitemap_xml, name='sitemap_xml'),
    path('favicon.ico', views.favicon, name='favicon'),
    path('.well-known/assetlinks.json', views.asset_links, name='asset_links'),
]
