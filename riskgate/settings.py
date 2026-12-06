from pathlib import Path

from decouple import Csv, config

BASE_DIR = Path(__file__).resolve().parent.parent

# no sessions or signed cookies, so a dev default is fine
SECRET_KEY = config("DJANGO_SECRET_KEY", default="insecure-local-only")
DEBUG = config("DJANGO_DEBUG", default=False, cast=bool)
ALLOWED_HOSTS = config("DJANGO_ALLOWED_HOSTS", default="localhost,127.0.0.1", cast=Csv())
INSTALLED_APPS = ["monitoring", "rest_framework", "drf_spectacular"]

MIDDLEWARE = [
    "monitoring.middleware.request_timing",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "riskgate.urls"
WSGI_APPLICATION = "riskgate.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "HOST": config("POSTGRES_HOST", default="localhost"),
        "PORT": config("POSTGRES_PORT", default=5432, cast=int),
        "NAME": config("POSTGRES_DB", default="vantrace"),
        "USER": config("POSTGRES_USER", default="vantrace"),
        "PASSWORD": config("POSTGRES_PASSWORD", default="vantrace"),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,
    }
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# billing months run on Lagos time
TIME_ZONE = "Africa/Lagos"
USE_TZ = True
USE_I18N = False

REDIS_URL = config("REDIS_URL", default="redis://localhost:6379/0")

CELERY_BROKER_URL = REDIS_URL
# worker crash = task re-runs, tasks are idempotent
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_IGNORE_RESULT = True

# don't let kombu retry for ~6s inside a request when redis is down;
# beat re-queues pending work from postgres later
CELERY_TASK_PUBLISH_RETRY = False
CELERY_BROKER_TRANSPORT_OPTIONS = {"max_retries": 0, "socket_connect_timeout": 0.1}
CELERY_BEAT_SCHEDULE = {
    "requeue-stale-pending-scores": {
        "task": "monitoring.tasks.requeue_stale_pending_scores",
        "schedule": 60.0,
    },
    "dispatch-due-webhooks": {
        "task": "monitoring.tasks.dispatch_due_webhooks",
        "schedule": 10.0,
    },
}


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}


CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": REDIS_URL,
    }
}

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["monitoring.authentication.ApiKeyAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["monitoring.authentication.HasApiKey"],
    "DEFAULT_THROTTLE_RATES": {"anon": "10/minute"},
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "UNAUTHENTICATED_USER": None,
    "PAGE_SIZE": 100,
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_CLASSES": ["monitoring.throttling.PlanRateThrottle"],
}

SCORING_MODEL_URL = config("SCORING_MODEL_URL", default="http://localhost:8221")


TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
    }
]

SPECTACULAR_SETTINGS = {
    "TITLE": "Vantrace transaction monitoring API",
    "DESCRIPTION": (
        "Scores payments for fraud and AML risk. Every endpoint except sandbox key creation "
        "needs `Authorization: Bearer <api key>`."
    ),
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {
        "DecisionEnum": "base.constants.Decision",
        "RuleCodeEnum": "base.constants.RuleCode",
        "RuleActionEnum": "base.constants.RULE_ACTIONS",
    },
}
