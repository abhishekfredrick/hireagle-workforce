"""
Django settings for recruitmentassistant project.
"""

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-prod')

IS_PRODUCTION = True

if IS_PRODUCTION:
    DEBUG = False
    ALLOWED_HOSTS = ['app.hireagle.com', '34.253.12.98', '127.0.0.1', 'localhost']
else:
    DEBUG = True
    ALLOWED_HOSTS = ['*']

if IS_PRODUCTION:
    SITE_URL = 'https://app.hireagle.com'
else:
    SITE_URL = 'http://localhost:8000'

CSRF_TRUSTED_ORIGINS = ['https://app.hireagle.com']

if IS_PRODUCTION:
    CSRF_COOKIE_SECURE = True
    SESSION_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
# ---------------------------------------------------------------------------
# Installed Apps
# ---------------------------------------------------------------------------
INSTALLED_APPS = [
    'django.contrib.admin',
    'storages',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    # Project apps
    'accounts',
    'jobs',
    'candidates',
    'analytics',
    'bulk_ops',
    'feedback',
    'agent',
    'pipeline',
]

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------
MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'accounts.middleware.OnboardingMiddleware',      # gates dashboard until onboarding complete
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'recruitmentassistant.middleware.Custom404Middleware',  # branded 404 page in all environments
]

ROOT_URLCONF = 'recruitmentassistant.urls'

# Disable APPEND_SLASH to prevent redirect errors on POST/DELETE/PUT requests
APPEND_SLASH = False

# CSRF settings — allow JavaScript to read csrftoken cookie
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = 'Lax'

# ---------------------------------------------------------------------------
# Templates
# ---------------------------------------------------------------------------
TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],  # shared templates (base.html)
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'accounts.context_processors.user_role_context',
            ],
        },
    },
]

WSGI_APPLICATION = 'recruitmentassistant.wsgi.application'

# ---------------------------------------------------------------------------
# Database — MySQL
# ---------------------------------------------------------------------------
if IS_PRODUCTION:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': os.environ.get('PROD_DATABASE_NAME'),
            'USER': os.environ.get('PROD_DATABASE_USER'),
            'PASSWORD': os.environ.get('PROD_DATABASE_PASSWORD'),
            'HOST': os.environ.get('PROD_DATABASE_HOST'),
            'PORT': os.environ.get('PROD_DATABASE_PORT'),
            'OPTIONS': {
                'charset': 'utf8mb4',
                'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
            },
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.mysql',
            'NAME': os.environ.get('DATABASE_NAME', 'recruitment_db'),
            'USER': os.environ.get('DATABASE_USER', 'root'),
            'PASSWORD': os.environ.get('DATABASE_PASSWORD', ''),
            'HOST': os.environ.get('DATABASE_HOST', 'localhost'),
            'PORT': os.environ.get('DATABASE_PORT', '3306'),
            'CONN_MAX_AGE': 60,        # reuse connections — avoids reconnect overhead per request
            'OPTIONS': {
                'charset': 'utf8mb4',
                'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
            },
        }
    }


# ---------------------------------------------------------------------------
# Custom User Model
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = 'accounts.User'

# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/login/'

AUTHENTICATION_BACKENDS = [
    'accounts.backends.EmailBackend',
]

# ---------------------------------------------------------------------------
# Password validation
# ---------------------------------------------------------------------------
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# ---------------------------------------------------------------------------
# Internationalization
# ---------------------------------------------------------------------------
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static files & Media
# ---------------------------------------------------------------------------
STATICFILES_DIRS = [BASE_DIR / 'static']

if IS_PRODUCTION:
    AWS_ACCESS_KEY_ID       = os.environ.get('AWS_ACCESS_KEY_ID')
    AWS_SECRET_ACCESS_KEY   = os.environ.get('AWS_SECRET_ACCESS_KEY')
    AWS_STORAGE_BUCKET_NAME = os.environ.get('AWS_STORAGE_BUCKET_NAME')
    AWS_S3_REGION_NAME      = os.environ.get('AWS_S3_REGION_NAME', 'us-east-1')
    AWS_S3_CUSTOM_DOMAIN    = f'{AWS_STORAGE_BUCKET_NAME}.s3.amazonaws.com'
    AWS_DEFAULT_ACL         = None          # use bucket policy, not per-object ACLs
    AWS_S3_FILE_OVERWRITE   = False
    AWS_QUERYSTRING_AUTH    = False         # public URLs (no signed expiry)

    STORAGES = {
        'default': {                        # uploaded files → S3 uploads/
            'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage',
            'OPTIONS': {'location': 'uploads'},
        },
        'staticfiles': {                    # collected static files → S3 static/
            'BACKEND': 'storages.backends.s3boto3.S3Boto3Storage',
            'OPTIONS': {'location': 'static'},
        },
    }

    STATIC_URL  = f'https://{AWS_S3_CUSTOM_DOMAIN}/static/'
    MEDIA_URL   = f'https://{AWS_S3_CUSTOM_DOMAIN}/uploads/'
    STATIC_ROOT = BASE_DIR / 'staticfiles'
    MEDIA_ROOT  = BASE_DIR / 'uploads'      # not used for storage in prod, but keeps manage.py happy
else:
    STORAGES = {
        'default': {                        # uploaded files → local uploads/
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
        },
        'staticfiles': {                    # static files → local staticfiles/
            'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage',
        },
    }

    STATIC_URL  = '/static/'
    STATIC_ROOT = BASE_DIR / 'staticfiles'
    MEDIA_URL   = '/uploads/'
    MEDIA_ROOT  = BASE_DIR / 'uploads'

# ---------------------------------------------------------------------------
# Default primary key field type
# ---------------------------------------------------------------------------
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ---------------------------------------------------------------------------
# Email — SendGrid SMTP relay
# ---------------------------------------------------------------------------
DEFAULT_FROM_EMAIL = 'notifications@hireagle.com'
DEFAULT_SUPPORT_EMAIL = 'support@hireagle.com'
SERVER_EMAIL       = DEFAULT_FROM_EMAIL

if IS_PRODUCTION:
    # Use SendGrid's SMTP relay in production.
    # Add SENDGRID_API_KEY to your .env file (and production environment).
    EMAIL_BACKEND = 'django.core.mail.backends.smtp.EmailBackend'
    EMAIL_HOST    = 'smtp.sendgrid.net'
    EMAIL_PORT    = 587
    EMAIL_USE_TLS = True
    EMAIL_HOST_USER     = 'apikey'                              # literal string — SendGrid requires this
    EMAIL_HOST_PASSWORD = os.environ.get('SENDGRID_API_KEY', '') # your SendGrid API key
else:
    # Development: print emails to the console instead of sending them.
    # Swap to smtp backend + EMAIL_HOST_PASSWORD to test real delivery locally.
    EMAIL_BACKEND = 'django.core.mail.backends.console.EmailBackend'

# ---------------------------------------------------------------------------
# App-specific settings
# ---------------------------------------------------------------------------
ANTHROPIC_API_KEY = os.environ.get('ANTHROPIC_API_KEY', '')
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY', '')

# LiteLLM model config
LITELLM_PRIMARY_MODEL = 'anthropic/claude-sonnet-4-5'
LITELLM_FALLBACK_MODEL = 'gemini/gemini-3.1-pro-preview'

# Upload config
MAX_UPLOAD_SIZE = 16 * 1024 * 1024  # 16 MB (single-file upload guard)
ALLOWED_EXTENSIONS = {'pdf', 'doc', 'docx'}

# Django multipart upload limit — must cover 100 files × 1 MB + ZIP overhead
DATA_UPLOAD_MAX_MEMORY_SIZE = 120 * 1024 * 1024   # 120 MB
FILE_UPLOAD_MAX_MEMORY_SIZE = 120 * 1024 * 1024   # 120 MB

# Bulk upload limits
BULK_MAX_FILES = 10
BULK_MAX_FILE_SIZE_MB = 1        # 1 MB per file — ATS standard
BULK_MAX_WORKERS = 8             # kept for reference; Celery concurrency is set per-worker at startup

# ---------------------------------------------------------------------------
# Celery — background task processing
# ---------------------------------------------------------------------------
_REDIS_URL = os.environ.get('REDIS_URL', 'redis://localhost:6379/0')

CELERY_BROKER_URL              = _REDIS_URL
CELERY_RESULT_BACKEND          = _REDIS_URL
CELERY_TASK_SERIALIZER         = 'json'
CELERY_RESULT_SERIALIZER       = 'json'
CELERY_ACCEPT_CONTENT          = ['json']
CELERY_TIMEZONE                = 'UTC'
CELERY_TASK_TRACK_STARTED      = True
CELERY_TASK_ACKS_LATE          = True      # re-queue task if worker crashes mid-execution
CELERY_WORKER_PREFETCH_MULTIPLIER = 1      # one task per worker at a time — fair for long AI calls
CELERY_TASK_SOFT_TIME_LIMIT    = 120       # warn after 2 min per task
CELERY_TASK_TIME_LIMIT         = 180       # kill after 3 min per task

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
import os as _os
_LOG_DIR = BASE_DIR / 'logs'
_os.makedirs(_LOG_DIR, exist_ok=True)

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'verbose': {
            'format': '[{levelname}] {asctime} {name}: {message}',
            'style': '{',
        },
        'simple': {
            'format': '[{levelname}] {message}',
            'style': '{',
        },
    },
    'handlers': {
        'console': {
            'class': 'logging.StreamHandler',
            'formatter': 'verbose',
        },
        'file_django': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': BASE_DIR / 'logs/django.log',
            'maxBytes': 10 * 1024 * 1024,   # 10 MB per file
            'backupCount': 5,
            'formatter': 'verbose',
        },
        'file_bulk': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': BASE_DIR / 'logs/bulk_ops.log',
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 5,
            'formatter': 'verbose',
        },
        'file_celery': {
            'class': 'logging.handlers.RotatingFileHandler',
            'filename': BASE_DIR / 'logs/celery.log',
            'maxBytes': 10 * 1024 * 1024,
            'backupCount': 5,
            'formatter': 'verbose',
        },
    },
    'root': {
        'handlers': ['console'],
        'level': 'WARNING',
    },
    'loggers': {
        'django': {
            'handlers': ['console', 'file_django'],
            'level': 'WARNING',
            'propagate': False,
        },
        'bulk_ops': {
            'handlers': ['console', 'file_bulk'],
            'level': 'DEBUG',
            'propagate': False,
        },
        'services': {
            'handlers': ['console', 'file_bulk'],
            'level': 'DEBUG',
            'propagate': False,
        },
        'celery': {
            'handlers': ['console', 'file_celery'],
            'level': 'INFO',
            'propagate': False,
        },
    },
}
