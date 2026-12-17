"""Django settings for Wipetrail.

Every deployment-specific value comes from the environment (see
``.env.example``). Defaults are safe for local development only when
``DJANGO_DEBUG=true``; production refuses to start without a secret key.
"""

from __future__ import annotations

import os
from pathlib import Path

import dj_database_url
from django.core.exceptions import ImproperlyConfigured

PACKAGE_DIR = Path(__file__).resolve().parent
BASE_DIR = PACKAGE_DIR.parent


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


def env_int(name: str, default: int) -> int:
    value = os.environ.get(name)
    return int(value) if value not in (None, "") else default


DEBUG = env_bool("DJANGO_DEBUG", False)

SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is off.")

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]" if DEBUG else "")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "wipetrail.core",
    "wipetrail.erasure",
    "wipetrail.certificates",
    "wipetrail.reports",
    "wipetrail.pwa",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "wipetrail.core.middleware.SecurityHeadersMiddleware",
]

ROOT_URLCONF = "wipetrail.urls"
WSGI_APPLICATION = "wipetrail.wsgi.application"
ASGI_APPLICATION = "wipetrail.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [PACKAGE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "wipetrail.core.context_processors.wipetrail",
            ],
        },
    },
]

DATABASES = {
    "default": dj_database_url.parse(
        env("DATABASE_URL", "postgres://wipetrail:wipetrail@localhost:5432/wipetrail"),
        conn_max_age=env_int("DATABASE_CONN_MAX_AGE", 60),
        conn_health_checks=True,
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "core:dashboard"
LOGOUT_REDIRECT_URL = "login"

LANGUAGE_CODE = "en-us"
TIME_ZONE = env("WIPETRAIL_TIME_ZONE", "America/New_York")
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATICFILES_DIRS = [PACKAGE_DIR / "static"]
STATIC_ROOT = Path(env("WIPETRAIL_STATIC_ROOT", str(BASE_DIR / "staticfiles")))
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DEBUG
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}

# nwipe logs from long multi-pass wipes can be large; allow up to 16 MiB bodies.
DATA_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 16 * 1024 * 1024

# --- Security -----------------------------------------------------------------
PUBLIC_URL = env("WIPETRAIL_PUBLIC_URL", "http://localhost:8000").rstrip("/")
_https = PUBLIC_URL.startswith("https://")
SESSION_COOKIE_SECURE = env_bool("WIPETRAIL_SECURE_COOKIES", _https)
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SECURE_SSL_REDIRECT = env_bool("WIPETRAIL_SSL_REDIRECT", False)
SECURE_HSTS_SECONDS = env_int("WIPETRAIL_HSTS_SECONDS", 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("WIPETRAIL_HSTS_INCLUDE_SUBDOMAINS", False)
SECURE_HSTS_PRELOAD = env_bool("WIPETRAIL_HSTS_PRELOAD", False)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if env_bool("WIPETRAIL_BEHIND_PROXY", False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True

# --- Wipetrail ------------------------------------------------------------------
WIPETRAIL = {
    # Shown on certificates, reports and the public verification page.
    "ORG_NAME": env("WIPETRAIL_ORG_NAME", "Community Tech Refurbishers"),
    "ORG_ADDRESS": env("WIPETRAIL_ORG_ADDRESS", ""),
    "ORG_EMAIL": env("WIPETRAIL_ORG_EMAIL", ""),
    "ORG_WEBSITE": env("WIPETRAIL_ORG_WEBSITE", ""),
    "PUBLIC_URL": PUBLIC_URL,
    # Ed25519 certificate signing key: a PEM file path or the PEM text itself.
    "SIGNING_KEY_FILE": env("WIPETRAIL_SIGNING_KEY_FILE"),
    "SIGNING_KEY": env("WIPETRAIL_SIGNING_KEY"),
    # In DEBUG, a development key is generated here if none is configured.
    "DEV_SIGNING_KEY_PATH": BASE_DIR / "var" / "dev-signing-key.pem",
    "DEFAULT_COUNTRY": env("WIPETRAIL_DEFAULT_COUNTRY", "US"),
    # A wipe only sanitizes a drive if nwipe also verified it (--verify=last or all).
    "REQUIRE_VERIFICATION": env_bool("WIPETRAIL_REQUIRE_VERIFICATION", True),
    "BATCH_PREFIX": env("WIPETRAIL_BATCH_PREFIX", "WT"),
    "CERTIFICATE_PREFIX": env("WIPETRAIL_CERTIFICATE_PREFIX", "WTC"),
    # Paper size for certificates and reports: "letter" or "a4".
    "PAPER": env("WIPETRAIL_PAPER", "letter"),
    # Average device weight used for the "e-waste diverted" estimate in reports.
    "AVERAGE_DEVICE_KG": float(env("WIPETRAIL_AVERAGE_DEVICE_KG", "2.0")),
    # Maximum distance for "use my location" to match a known town.
    "NEAREST_TOWN_MAX_KM": float(env("WIPETRAIL_NEAREST_TOWN_MAX_KM", "40")),
    # Hardware grading thresholds (see wipetrail/core/grading.py).
    # RAM thresholds sit below the nominal size because the kernel reports a
    # little less than what is installed (an 8 GB laptop shows ~7.6 GB).
    "GRADING": {
        "A": {"min_ram_mb": 7000, "min_battery_pct": 80, "max_cosmetic": 1, "max_minor_failures": 0},
        "B": {"min_ram_mb": 3500, "min_battery_pct": 50, "max_cosmetic": 2, "max_minor_failures": 1},
        "C": {"min_ram_mb": 1800, "min_battery_pct": 0, "max_cosmetic": 3, "max_minor_failures": 2},
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"},
    },
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": env("WIPETRAIL_LOG_LEVEL", "INFO")},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
    },
}
