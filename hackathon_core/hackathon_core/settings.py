"""Django settings for PraxisGuard.

All deployment configuration is supplied through environment variables. A local
SQLite database is used only when DATABASE_URL is absent.
"""

import json
import logging
import os
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv
from django.core.exceptions import ImproperlyConfigured

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR.parent / ".env")


def _csv_setting(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


def _bool_setting(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


DEBUG = _bool_setting("DJANGO_DEBUG", False)
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "").strip()
if not SECRET_KEY and not DEBUG:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY is required when DJANGO_DEBUG=false")
if not SECRET_KEY:
    SECRET_KEY = "django-insecure-local-development-only"

ALLOWED_HOSTS = _csv_setting("ALLOWED_HOSTS", "localhost,127.0.0.1")
CSRF_TRUSTED_ORIGINS = _csv_setting("PRAXIS_CORS_ORIGINS")
PRAXIS_CORS_ORIGINS = CSRF_TRUSTED_ORIGINS
if "*" in PRAXIS_CORS_ORIGINS:
    raise ImproperlyConfigured("PRAXIS_CORS_ORIGINS must not contain '*'")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "core_db",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "hackathon_core.urls"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "DIRS": [],
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
    ]},
}]
WSGI_APPLICATION = "hackathon_core.wsgi.application"

DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
if DATABASE_URL:
    DATABASES = {"default": dj_database_url.parse(
        DATABASE_URL,
        conn_max_age=600,
        conn_health_checks=True,
        ssl_require=DATABASE_URL.lower().startswith(("postgres://", "postgresql://")),
    )}
else:
    SQLITE_PATH = BASE_DIR / "db.sqlite3"
    logger.warning("DATABASE_URL is absent; using SQLite fallback at %s", SQLITE_PATH)
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": SQLITE_PATH}}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
STATIC_URL = "static/"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

PRAXIS_HOME_HOSPITAL_ID = os.getenv("PRAXIS_HOME_HOSPITAL_ID", "MH-HOME")
PRAXIS_DEFAULT_MACHINE_MODEL = os.getenv("PRAXIS_DEFAULT_MACHINE_MODEL", "VentPro-V500")
PRAXIS_SIMULATOR_SCENARIOS = os.getenv("PRAXIS_SIMULATOR_SCENARIOS", "")
_thresholds = os.getenv("PRAXIS_THRESHOLDS", "").strip()
PRAXIS_THRESHOLDS = json.loads(_thresholds) if _thresholds else {
    "vibration_mm_s": (2.0, 7.1),
    "temperature_c": (40.0, 75.0),
    "pressure_kpa": (2.5, 5.0),
}
STALE_AFTER_SECONDS = int(os.getenv("STALE_AFTER_SECONDS", "30"))
PRAXIS_DEMO_MODE = _bool_setting("PRAXIS_DEMO_MODE", True)
PRAXIS_ALLOW_SELF_APPROVE = _bool_setting("PRAXIS_ALLOW_SELF_APPROVE", False)
PRAXIS_AUTH_SECRET = os.getenv("PRAXIS_AUTH_SECRET", "").strip() or SECRET_KEY
PRAXIS_AUTH_TOKEN_TTL_SECONDS = int(os.getenv("PRAXIS_AUTH_TOKEN_TTL_SECONDS", "900"))
PRAXIS_AUTH_DISABLED = _bool_setting("PRAXIS_AUTH_DISABLED", False)
if PRAXIS_AUTH_DISABLED and not DEBUG:
    raise ImproperlyConfigured("PRAXIS_AUTH_DISABLED=true is only allowed when DJANGO_DEBUG=true")
if PRAXIS_AUTH_DISABLED:
    logger.warning("!!! PRAXIS AUTHENTICATION DISABLED: DEBUG-ONLY DEVELOPMENT MODE !!!")
PRAXIS_INGEST_KEY = os.getenv("PRAXIS_INGEST_KEY", "").strip()
PRAXIS_RUN_TIMEOUT_S = int(os.getenv("PRAXIS_RUN_TIMEOUT_S", "120"))
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
N8N_WEBHOOK_URL = os.getenv("N8N_WEBHOOK_URL", "")
