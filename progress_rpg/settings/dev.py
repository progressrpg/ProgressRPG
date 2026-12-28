"""
LOCAL DEVELOPMENT SETTINGS
Django settings for progress_rpg project.

For the full list of settings and their values, see
https://docs.djangoproject.com/en/5.1/ref/settings/
"""

from .base import *
from .utils import (
    get_dev_email_backend,
    get_redis_url,
)
import sys

ROOT_URLCONF = "progress_rpg.urls"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "request_context": {
            "()": "progress_rpg.middleware.logging_context.RequestContextFilter",
        },
    },
    "formatters": {
        "verbose": {
            "format": "[%(asctime)s] [%(request_id)s] [%(user_id)s] [%(levelname)s] [%(name)s:%(lineno)d] %(message)s",
            "datefmt": "%Y-%m-%d %H:%M:%S",
        },
        "simple": {
            "format": "[%(levelname)s] %(message)s",
        },
    },
    "handlers": {
        "console": {
            "level": "DEBUG",
            "class": "logging.StreamHandler",
            "formatter": "simple",
        },
        # "file_info": {
        #     "level": "INFO",
        #     "class": "logging.handlers.RotatingFileHandler",
        #     "filename": os.path.join(BASE_DIR, "logs/general.log"),
        #     "formatter": "verbose",
        #     "filters": ["request_context"],
        #     "maxBytes": 5 * 1024 * 1024,  # 5MB per file
        #     "backupCount": 3,  # Keep last 3 log files
        # },
        # "file_errors": {
        #     "level": "ERROR",
        #     "class": "logging.handlers.RotatingFileHandler",
        #     "filename": os.path.join(BASE_DIR, "logs/errors.log"),
        #     "formatter": "verbose",
        #     "filters": ["request_context"],
        #     "maxBytes": 5 * 1024 * 1024,  # 5MB per file
        #     "backupCount": 3,  # Keep last 3 log files
        # },
        # "file_debug": {
        #     "level": "DEBUG",
        #     "class": "logging.handlers.RotatingFileHandler",
        #     "filename": os.path.join(BASE_DIR, "logs/activity.log"),
        #     "formatter": "verbose",
        #     "filters": ["request_context"],
        #     "maxBytes": 5 * 1024 * 1024,  # 5MB per file
        #     "backupCount": 6,  # Keep last 5 log files
        # },
    },
    "loggers": {
        # "django": {
        #     "handlers": ["console"],  # "file_errors"
        #     "level": "DEBUG",
        #     "propagate": False,
        # },
        # "errors": {
        #     "handlers": ["file_errors"],
        #     "level": "ERROR",
        #     "propagate": False,
        # },
        "general": {
            "handlers": ["console"],
            "level": "DEBUG",
            "propagate": False,
        },
        # "activity": {
        #     "handlers": ["file_debug"],
        #     "level": "DEBUG",
        #     "propagate": False,
        # },
        "django.db.backends": {
            "level": "WARNING",
            "handlers": ["console"],
            "propagate": False,
        },
    },
}


REGISTRATION_ENABLED = True
ACCOUNT_EMAIL_VERIFICATION = "none"
SECRET_KEY_FALLBACKS = [
    "django-insecure-46)84p=e^!*as-px9&4pl0jqh7wfy$clbwtu3(%9$qj&(5ri-$"
]

DEBUG = os.getenv("DEBUG", "True") == "True"


EMAIL_BACKEND = get_dev_email_backend()
DEFAULT_FROM_EMAIL = "Progress RPG <noreply@progressrpg.com>"
REMINDER_FROM_EMAIL = "Duncan at Progress RPG <noreply@progressrpg.com>"
print("DEBUG:", DEBUG, file=sys.stderr)


# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.getenv("SECRET_KEY")

ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "127.0.0.1").replace("\r", "").split(",")
# ALLOWED_HOSTS = ["*"]
CORS_ALLOWED_ORIGINS = os.getenv(
    "CORS_ALLOWED_ORIGINS", "http://127.0.0.1,http://localhost:8000"
).split(",")
CSRF_TRUSTED_ORIGINS = os.getenv(
    "CSRF_TRUSTED_ORIGINS", "http://127.0.0.1,http://localhost:8000"
).split(",")

# print("ALLOWED HOSTS:", ALLOWED_HOSTS, file=sys.stderr)
# print("CORS:", CORS_ALLOWED_ORIGINS, file=sys.stderr)


# ------------------------------
# Database
# https://docs.djangoproject.com/en/5.1/ref/settings/#databases
# ------------------------------

# DB_NAME = os.getenv("DB_NAME", "progressrpg_staging")
# DB_USER = os.getenv("DB_USER", default="duncan")
# DB_PASSWORD = os.getenv("DB_PASSWORD", "")
# DB_PORT = os.getenv("DB_PORT", default=5432)

# IN_DOCKER = is_running_in_docker()

DATABASE_URL = os.environ.get("DATABASE_URL")
# if DATABASE_URL:
#     DATABASE_URL = rewrite_database_url_host(DATABASE_URL, get_postgres_host())
# if not DATABASE_URL:
#     # Fallback to explicit DB_* vars for local dev
#     DB_USER = os.environ.get("DB_USER", "duncan")
#     DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
#     DB_NAME = os.environ.get("DB_NAME", "progressrpg")
#     DB_HOST = get_postgres_host()
#     DB_PORT = os.environ.get("DB_PORT", 5432)
#     DATABASE_URL = f"postgres://{DB_USER}:{quote(DB_PASSWORD, safe='')}@{DB_HOST}:{DB_PORT}/{DB_NAME}"

if DATABASE_URL:
    db = dj_database_url.parse(DATABASE_URL, conn_max_age=0)
    db["ENGINE"] = "django.contrib.gis.db.backends.postgis"
    # Required when connecting through pgbouncer in transaction pooling mode;
    # harmless on direct connections.
    db["DISABLE_SERVER_SIDE_CURSORS"] = True
    DATABASES = {"default": db}
else:
    # Safe fallback for build-time collectstatic
    print("⚠️ No DATABASE_URL set — using dummy SQLite DB", file=sys.stderr)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    }

REDIS_URL = get_redis_url(default_db="0")
# print("REDIS_URL:", REDIS_URL)


CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            # socket_timeout must exceed channels_redis's BZPOPMIN brpop_timeout (5s),
            # otherwise redis-py's client-side read timeout races the server-side
            # blocking timeout and randomly raises TimeoutError, killing the consumer.
            "hosts": [{"address": REDIS_URL, "socket_timeout": 20}],
        },
    },
}


CACHES = {
    "default": {
        "BACKEND": "django_redis.cache.RedisCache",
        "LOCATION": REDIS_URL,
        "OPTIONS": {"CLIENT_CLASS": "django_redis.client.DefaultClient"},
    }
}


# For local development only
SESSION_ENGINE = "django.contrib.sessions.backends.cache"
SESSION_CACHE_ALIAS = "default"
SESSION_EXPIRE_AT_BROWSER_CLOSE = False
SESSION_SAVE_EVERY_REQUEST = True

SESSION_COOKIE_NAME = "sessionid"
SESSION_COOKIE_DOMAIN = None
SESSION_COOKIE_SECURE = False
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 3600  # 1 hour in seconds

CSRF_COOKIE_DOMAIN = None
CSRF_COOKIE_SECURE = False

SECURE_PROXY_SSL_HEADER = None
SECURE_SSL_REDIRECT = False
SECURE_HSTS_SECONDS = 0
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"

CELERY_RESULT_BACKEND = REDIS_URL
CELERY_BROKER_URL = REDIS_URL
