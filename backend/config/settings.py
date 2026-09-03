"""
Django settings for the AI Knowledge Space backend.

SQLite for the prototype; swap DATABASES for PostgreSQL when scaling.
"""

from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent.parent

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get('NEWS_DASHBOARD_SECRET_KEY', 'django-insecure-local-dev-only')

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get('DJANGO_DEBUG', '0').lower() in {'1', 'true', 'yes', 'on'}


def _csv_env(name, default=''):
    return [item.strip() for item in os.environ.get(name, default).split(',') if item.strip()]


ALLOWED_HOSTS = _csv_env('ALLOWED_HOSTS', 'localhost,127.0.0.1')
CSRF_TRUSTED_ORIGINS = _csv_env('CSRF_TRUSTED_ORIGINS')

# Application definition
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'corsheaders',
    'brain',
    'ingest',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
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

WSGI_APPLICATION = 'config.wsgi.application'

# Database — SQLite for the prototype; production path is supplied by Compose.
DATABASE_PATH = Path(os.environ.get('DATABASE_PATH', str(BASE_DIR / 'db.sqlite3')))
DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': DATABASE_PATH,
        'OPTIONS': {
            'timeout': 60,
        },
    }
}

# --- SQLite concurrency hardening (NAS/FUSE) ---
# The dev DB lives on a NAS FUSE mount. In rollback journal mode SQLite allows
# only ONE writer at a time and a write takes an exclusive whole-file lock, so
# concurrent workers (moderation/content/briefing) hit `database is locked` on
# slow storage. WAL mode lets readers and a single writer proceed concurrently
# and is far more tolerant of slow disks. We enable it on every new connection
# (the journal mode is persistent in the DB file, but this guarantees it even
# for a freshly created DB) and raise the per-connection busy timeout so a
# transient writer does not instantly fail other connections.
from django.db.backends.signals import connection_created  # noqa: E402


def _sqlite_connection_created(sender, connection, **kwargs):
    if connection.vendor != 'sqlite':
        return
    try:
        cursor = connection.cursor()
        cursor.execute('PRAGMA journal_mode=WAL;')
        cursor.execute('PRAGMA busy_timeout=60000;')
        cursor.execute('PRAGMA synchronous=NORMAL;')
    except Exception:
        # Never let a PRAGMA failure break app startup.
        pass


connection_created.connect(_sqlite_connection_created, dispatch_uid='sqlite_wal_hook')

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = '/static/'
STATIC_ROOT = Path(os.environ.get('STATIC_ROOT', str(BASE_DIR / 'static')))

# Media (AI-generated thumbnails)
MEDIA_URL = '/media/'
MEDIA_ROOT = Path(os.environ.get('MEDIA_ROOT', str(BASE_DIR / 'media')))

# Email
MAILERS = {
    'default': {
        'BACKEND': 'django.core.mail.backends.console.EmailBackend',
    },
}

# ── CORS: allow the Vite dev server and optional deployment origins ────────
CORS_ALLOWED_ORIGINS = _csv_env(
    'CORS_ALLOWED_ORIGINS',
    'http://localhost:5173,http://127.0.0.1:5173',
)

# ── Brain (Pi Hermes bridge with provider fallbacks) ─────────
# Provider credentials stay on the Pi. The dashboard authenticates only to the
# loopback-protected WireGuard/Caddy bridge using a dedicated bearer token.
BRAIN_MODEL = os.environ.get('BRAIN_MODEL', 'gpt-5.6-luna')
BRAIN_BASE_URL = os.environ.get('BRAIN_BASE_URL', 'https://10.8.0.1/hermes-brain/v1')
BRAIN_API_KEY = os.environ.get('BRAIN_API_KEY', '')  # resolved from ~/.hermes/pi-hermes-bridge.env
BRAIN_CA_CERT = os.environ.get('BRAIN_CA_CERT', str(Path.home() / '.hermes' / 'pi-caddy-root.crt'))
BRAIN_TIMEOUT = int(os.environ.get('BRAIN_TIMEOUT', '240'))
BRAIN_MAX_TOKENS = int(os.environ.get('BRAIN_MAX_TOKENS', '1200'))
BRAIN_RETRIES = int(os.environ.get('BRAIN_RETRIES', '1'))

# ── Moderation (durable batch pipeline, plan Tasks 12-16) ─────────────
# Model pinning lives in ingest/moderation_contract (MODEL); the endpoint and
# key file below are the only provider facts Django holds. No fallbacks.
MODERATION_SERVICE_URL = os.environ.get('MODERATION_SERVICE_URL', 'http://moderation-service:8090')
MODERATION_SERVICE_TOKEN_FILE = os.environ.get('MODERATION_SERVICE_TOKEN_FILE', '/run/secrets/moderation-service-token')
MODERATION_EXPECTED_MODEL = os.environ.get('MODERATION_EXPECTED_MODEL', 'deepseek-v4-flash:0731')
MODERATION_POLICY_VERSION = os.environ.get('MODERATION_POLICY_VERSION', 'signal-desk-v1')
MODERATION_WRITES_ENABLED = os.environ.get('MODERATION_WRITES_ENABLED', '0').lower() in {'1', 'true', 'yes', 'on'}
# The durable moderation worker loop is enabled only by its dedicated Compose
# service (env MODERATION_WORKER_ENABLED); the heartbeat file proves the loop
# is alive (review amendment M3b — the healthcheck watches its mtime).
MODERATION_WORKER_ENABLED = os.environ.get('MODERATION_WORKER_ENABLED', '0').lower() in {'1', 'true', 'yes', 'on'}
MODERATION_WORKER_HEARTBEAT = os.environ.get('MODERATION_WORKER_HEARTBEAT', '/data/moderation-worker-heartbeat')
# S4: provider key file is mounted ONLY in the moderation-service container.
MODERATION_PROVIDER_URL = os.environ.get('MODERATION_PROVIDER_URL', 'https://ollama.com/v1')
MODERATION_PROVIDER_KEY_FILE = os.environ.get('MODERATION_PROVIDER_KEY_FILE', '')

# Durable daily briefing worker is explicitly enabled only by development Compose.
BRIEFING_JOBS_ENABLED = os.environ.get('BRIEFING_JOBS_ENABLED', '0').lower() in {'1', 'true', 'yes', 'on'}

BRIEFING_TTS_PREFER_HOST = os.environ.get('AKS_BRIEFING_TTS_PREFER_HOST', 'auto').strip().lower() or 'auto'
BRIEFING_TTS_DEFAULT_MANUAL_HOST = os.environ.get('AKS_BRIEFING_TTS_MANUAL_HOST', 'pc').strip().lower() or 'pc'
