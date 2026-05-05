import os

import logging
from pathlib import Path
from dotenv import load_dotenv
from urllib.parse import urlparse
from urllib.parse import urlparse, parse_qs
from decimal import Decimal, InvalidOperation

USE_TZ = True
USE_I18N = True
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'Africa/Nairobi'
BASE_DIR = Path(__file__).resolve().parent.parent

env = os.getenv('DJANGO_ENV', 'local')
if env == 'local':
    load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / f'.env.{env}')

print(f"----- LOADING ENVIRONMENT: {env} -----")


logger = logging.getLogger(__name__)
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / f'.env.{env}')

TEMPLATE_DIR = os.path.join(BASE_DIR,'templates')
STATIC_DIR=os.path.join(BASE_DIR,'static')
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY")
DEBUG = os.getenv("DEBUG", "False").lower() in ("1", "true", "yes")

if not DEBUG:
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https') 
    
SECURE_SSL_REDIRECT = not DEBUG            
CSRF_COOKIE_SECURE = not DEBUG            
SESSION_COOKIE_SECURE = not DEBUG

# print debug status
print(f"DEBUG mode is {'on' if DEBUG else 'off'}")

ALLOWED_HOSTS = [host.strip()for host in os.getenv("DJANGO_ALLOWED_HOSTS", "").split(",")if host.strip()]
CSRF_TRUSTED_ORIGINS = [origin.strip()for origin in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",")if origin.strip()]


INSTALLED_APPS = [
    "unfold",
    "unfold.contrib.filters",
    "unfold.contrib.forms",
    "unfold.contrib.inlines",
    "django.contrib.admin",
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'django_cleanup.apps.CleanupConfig',
    'django_ckeditor_5',
    'compressor',
    'web',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]



TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [TEMPLATE_DIR],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

# ──────────────────────────────────────────────────────────────────────────────
# Database
# ──────────────────────────────────────────────────────────────────────────────
def _build_db_cfg() -> dict:
    url = os.getenv("DATABASE_URL")
    if url:
        p = urlparse(url)
        qs = {k: v[-1] for k, v in parse_qs(p.query, keep_blank_values=True).items()}

        # Default engine + basics
        cfg = {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": (p.path or "").lstrip("/"),
            "USER": p.username,
            "PASSWORD": p.password,
            "HOST": p.hostname,
            "PORT": p.port or 5432,
            "CONN_MAX_AGE": int(os.getenv("CONN_MAX_AGE", 0)),  # e.g. 300 in prod
            "CONN_HEALTH_CHECKS": True,
            "OPTIONS": {},
        }

        # Respect sslmode (or allow override via env)
        if "sslmode" in qs:
            cfg["OPTIONS"]["sslmode"] = qs["sslmode"]
        elif os.getenv("DB_SSLMODE"):
            cfg["OPTIONS"]["sslmode"] = os.getenv("DB_SSLMODE")

        # Pass through any other URL query params to OPTIONS (e.g. target_session_attrs, options)
        for k, v in qs.items():
            if k != "sslmode":  # already handled above
                cfg["OPTIONS"][k] = v

        # PgBouncer (transaction pooling) safe defaults if enabled
        if os.getenv("PGBOUNCER", "0") == "1":
            # Avoid server-side cursors with transaction pooling
            cfg["DISABLE_SERVER_SIDE_CURSORS"] = True
            # Django recommends 0 with transaction pooling to avoid sticky connections issues
            cfg["CONN_MAX_AGE"] = 0

        return cfg

    # Fallback explicit envs (useful in Docker)
    if os.getenv("DB_NAME"):
        return {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("DB_NAME"),
            "USER": os.getenv("DB_USER"),
            "PASSWORD": os.getenv("DB_PASS"),
            "HOST": os.getenv("DB_HOST", "localhost"),
            "PORT": os.getenv("DB_PORT", "5432"),
            "CONN_MAX_AGE": int(os.getenv("CONN_MAX_AGE", 0)),
            "CONN_HEALTH_CHECKS": True,
        }

    # return alert message if no DB config found
    raise Exception("No DATABASE_URL or DB_NAME environment variable found for database configuration.")

DATABASES = {"default": _build_db_cfg()}

# Optional: don't leak DB details in prod logs
if os.getenv("DJANGO_DEBUG", "1") == "1":
    cfg = DATABASES["default"]
    print(f"Using database '{cfg.get('NAME')}' at {cfg.get('HOST')}:{cfg.get('PORT')}")




AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator',
    },
    {
        'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator',
    },
]

ROOT_URLCONF = 'website.urls'
WSGI_APPLICATION = 'website.wsgi.application'
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
LOGIN_URL = 'auth_signin'
LOGIN_REDIRECT_URL = 'Dashboard'




# Cloudflare R2 Settings
AWS_ACCESS_KEY_ID = os.environ.get('AWS_ACCESS_KEY_ID')
AWS_SECRET_ACCESS_KEY = os.environ.get('AWS_SECRET_ACCESS_KEY')
AWS_STORAGE_BUCKET_NAME = os.environ.get('AWS_STORAGE_BUCKET_NAME')
AWS_S3_REGION_NAME = 'auto'
AWS_S3_ENDPOINT_URL = os.environ.get('AWS_S3_ENDPOINT_URL')
AWS_S3_SIGNATURE_VERSION = 's3v4'
AWS_DEFAULT_ACL = None
AWS_S3_FILE_OVERWRITE = False
AWS_S3_VERIFY = True
AWS_S3_ADDRESSING_STYLE = 'path'
AWS_S3_CUSTOM_DOMAIN = os.environ.get('AWS_S3_CUSTOM_DOMAIN')

# Media files (user uploads) - stored on R2
MEDIA_URL = f'https://{AWS_S3_CUSTOM_DOMAIN}/' if AWS_S3_CUSTOM_DOMAIN else '/media/'
MEDIA_ROOT = ''  # Empty for R2

# Static files (CSS, JS, images) - served by WhiteNoise
STATIC_URL = '/static/'
STATIC_ROOT = os.path.join(BASE_DIR, 'staticfiles')
STATICFILES_DIRS = [
    os.path.join(BASE_DIR, 'static'),
]

# Static files finders
STATICFILES_FINDERS = [
    'django.contrib.staticfiles.finders.FileSystemFinder',
    'django.contrib.staticfiles.finders.AppDirectoriesFinder',
    'compressor.finders.CompressorFinder',
]

DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000
DATA_UPLOAD_MAX_MEMORY_SIZE = 367001600  # 350MB (supports up to 3×100MB videos + overhead)
FILE_UPLOAD_MAX_MEMORY_SIZE = 10485760   # 10MB (large files are spooled to disk)

COMPRESS_ENABLED = True
COMPRESS_OFFLINE = True
COMPRESS_URL = STATIC_URL
COMPRESS_ROOT = STATIC_ROOT

# Storage backends (Django 4.2+ style)
STORAGES = {
    "default": {  # Media files -> R2
        "BACKEND": "storages.backends.s3boto3.S3Boto3Storage",
        "OPTIONS": {
            "access_key": AWS_ACCESS_KEY_ID,
            "secret_key": AWS_SECRET_ACCESS_KEY,
            "bucket_name": AWS_STORAGE_BUCKET_NAME,
            "region_name": AWS_S3_REGION_NAME,
            "endpoint_url": AWS_S3_ENDPOINT_URL,
            "signature_version": AWS_S3_SIGNATURE_VERSION,
            "default_acl": AWS_DEFAULT_ACL,
            "file_overwrite": AWS_S3_FILE_OVERWRITE,
            "custom_domain": AWS_S3_CUSTOM_DOMAIN,
        },
    },
    "staticfiles": {  # Static files -> WhiteNoise
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

# Pesapal Configuration
PESAPAL_CONSUMER_KEY = os.getenv('PESAPAL_CONSUMER_KEY')
PESAPAL_CONSUMER_SECRET = os.getenv('PESAPAL_CONSUMER_SECRET')
PESAPAL_ENVIRONMENT = os.getenv('PESAPAL_ENVIRONMENT', 'live')
PESAPAL_CALLBACK_URL = os.getenv('PESAPAL_CALLBACK_URL')
PESAPAL_CANCEL_URL = os.getenv('PESAPAL_CANCEL_URL')
PESAPAL_IPN_URL = os.getenv('PESAPAL_IPN_URL')
PESAPAL_API_BASE_URL = os.getenv('PESAPAL_API_BASE_URL')
PESAPAL_BOOKING_CALLBACK_URL= os.getenv('PESAPAL_BOOKING_CALLBACK_URL')
PESAPAL_BOOKING_CANCEL_URL= os.getenv('PESAPAL_BOOKING_CANCEL_URL')
#new
PESAPAL_PROPERTY_ACCESS_CALLBACK_URL= os.getenv('PESAPAL_PROPERTY_ACCESS_CALLBACK_URL')
PESAPAL_PROPERTY_ACCESS_IPN_URL = os.getenv('PESAPAL_PROPERTY_ACCESS_IPN_URL')


def _to_decimal(val: str | float | int | None, fallback: str) -> Decimal:
    try:
        if val is None:
            raise InvalidOperation
        return Decimal(str(val))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(fallback)

# Defaults are just examples; set your .env accordingly.
BOOKING_PRICE_BY_TYPE = {
    "search_confirm": _to_decimal(os.getenv("BOOKING_SEARCH_CONFIRMATION", "1000.00"), "1000.00"),
    "full_tour":      _to_decimal(os.getenv("BOOKING_FULL_TOUR", "2000.00"), "2000.00"),
}

PROPERTY_ACCESS_PRICE = _to_decimal(os.getenv("PROPERTY_ACCESS_PRICE", "300.00"), "300.00")

BOOKING_OFFICE_WHATSAPP_NUMBER=os.getenv('BOOKING_OFFICE_WHATSAPP_NUMBER')
# Resend Email Service Configuration
DEFAULT_FROM_EMAIL = os.getenv('DEFAULT_FROM_EMAIL')
RESEND_API_KEY = os.getenv('RESEND_API_KEY')
SUPPORT_EMAIL = os.getenv('SUPPORT_EMAIL')






# ──────────────────────────────────────────────────────────────────────────────
# Unfold Admin Configuration
# ──────────────────────────────────────────────────────────────────────────────
UNFOLD = {
    "SITE_TITLE": "Mirako Homes Admin",
    "SITE_HEADER": "Mirako Homes Admin",
    "INDEX_TITLE": "Mirako Homes Admin",
    "SITE_SYMBOL": "home",  # Font Awesome icon name
    "SHOW_HISTORY": True, # show history button in model admin
    "SHOW_VIEW_ON_SITE": True, # show view on site button in model admin
}
