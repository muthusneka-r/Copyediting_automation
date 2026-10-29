import os
import sys
from typing import Any

# ── Paths ─────────────────────────────────────────────────────────────────────
API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # backend/api
BASE_DIR = API_DIR  # Django's BASE_DIR
BACKEND_DIR = os.path.dirname(API_DIR)  # backend
ROOT_DIR = os.path.dirname(BACKEND_DIR)  # project root

# ── Make journal_engine and api_app importable ────────────────────────────────
CORE_DIR = os.path.join(BACKEND_DIR, "core")
if CORE_DIR not in sys.path:
    sys.path.insert(0, CORE_DIR)
if API_DIR not in sys.path:
    sys.path.insert(0, API_DIR)

# Legacy fallbacks if running in pre-migration directory
legacy_src = os.path.join(ROOT_DIR, "src")
if os.path.exists(legacy_src) and legacy_src not in sys.path:
    sys.path.insert(0, legacy_src)

# ── Load .env file ───────────────────────────────────────────────────────────
for env_candidate in [os.path.join(BACKEND_DIR, ".env"), os.path.join(ROOT_DIR, ".env"), os.path.join(BASE_DIR, ".env")]:
    if os.path.exists(env_candidate):
        with open(env_candidate, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, val = line.split("=", 1)
                    os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))
        break

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "django-insecure-journal-engine-vercel-key-change-in-prod")
DEBUG = os.getenv("DEBUG", "False") == "True"
ALLOWED_HOSTS = ["*"]

INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
    "django.contrib.auth",
    "corsheaders",
    "rest_framework",
    "api_app",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
]

ROOT_URLCONF = "journal_api.urls"

# ── Frontend locations ────────────────────────────────────────────────────────
WORD_ADDIN_DIR = os.path.join(ROOT_DIR, "frontend", "word_addin")
if not os.path.exists(WORD_ADDIN_DIR):
    WORD_ADDIN_DIR = os.path.join(ROOT_DIR, "word_addin")

WEB_APP_DIR = os.path.join(ROOT_DIR, "frontend", "web_app")
if not os.path.exists(WEB_APP_DIR):
    WEB_APP_DIR = os.path.join(ROOT_DIR, "frontend")

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [
            WEB_APP_DIR,
            os.path.join(ROOT_DIR, "frontend"),
        ],
        "APP_DIRS": False,
        "OPTIONS": {"context_processors": []},
    },
]

WSGI_APPLICATION = "journal_api.wsgi.application"

from urllib.parse import urlparse, parse_qs
from django.core.exceptions import ImproperlyConfigured

database_url = os.getenv("DATABASE_URL", "").strip()
is_vercel = os.getenv("VERCEL") == "1"
is_production = os.getenv("ENVIRONMENT", "").lower() == "production"

if database_url:
    parsed_url = urlparse(database_url)
    scheme = parsed_url.scheme.lower()
    if scheme in ("mysql", "mysql2", "mariadb"):
        try:
            import pymysql
            pymysql.install_as_MySQLdb()
        except ImportError:
            pass

        query_params = parse_qs(parsed_url.query)
        db_options: dict[str, Any] = {
            "charset": "utf8mb4",
        }
        ssl_list = query_params.get("ssl") or query_params.get("ssl_mode") or query_params.get("ssl-mode")
        if ssl_list:
            ssl_val = ssl_list[0]
            if ssl_val and os.path.exists(ssl_val):
                db_options["ssl"] = {"ca": ssl_val}

        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.mysql",
                "NAME": parsed_url.path.lstrip("/"),
                "USER": parsed_url.username or "",
                "PASSWORD": parsed_url.password or "",
                "HOST": parsed_url.hostname or "",
                "PORT": str(parsed_url.port or 3306),
                "CONN_MAX_AGE": 0,  # 0 recommended for serverless lambda to prevent stale connections
                "OPTIONS": db_options,
            }
        }
    elif scheme in ("postgres", "postgresql", "psql"):
        db_options = {}
        query_params = parse_qs(parsed_url.query)
        if "sslmode" in query_params:
            db_options["sslmode"] = query_params["sslmode"][0]
        else:
            db_options["sslmode"] = "require"

        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": parsed_url.path.lstrip("/"),
                "USER": parsed_url.username or "",
                "PASSWORD": parsed_url.password or "",
                "HOST": parsed_url.hostname or "",
                "PORT": str(parsed_url.port or 5432),
                "CONN_MAX_AGE": 0,  # 0 recommended for serverless lambda to prevent stale connections
                "OPTIONS": db_options,
            }
        }
    elif scheme == "sqlite":
        sqlite_name = parsed_url.path or ":memory:"
        if sqlite_name in ("/:memory:", "/memory:"):
            sqlite_name = ":memory:"
        elif sqlite_name.startswith("/") and len(sqlite_name) > 2 and sqlite_name[2] == ":":
            sqlite_name = sqlite_name.lstrip("/")
        DATABASES = {
            "default": {
                "ENGINE": "django.db.backends.sqlite3",
                "NAME": sqlite_name,
                "OPTIONS": {"timeout": 20},
            }
        }
    else:
        raise ImproperlyConfigured(f"Unsupported DATABASE_URL scheme: {scheme}. Expected mysql://, postgresql://, or sqlite://")
else:
    # Fallback when DATABASE_URL is not configured:
    # On Vercel, use /tmp/journal_engine.sqlite3 so the deployment remains fully functional.
    # On local dev/testing, use backend/db.sqlite3.
    import tempfile
    if is_vercel:
        SQLITE_PATH = os.path.join(tempfile.gettempdir(), "journal_engine.sqlite3")
    else:
        SQLITE_PATH = os.getenv("SQLITE_DB_PATH", os.path.join(BACKEND_DIR, "db.sqlite3"))

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": SQLITE_PATH,
            "OPTIONS": {
                "timeout": 20,
            },
        }
    }


# ── CORS ──────────────────────────────────────────────────────────────────────
CORS_ALLOW_ALL_ORIGINS = True
CORS_ALLOW_HEADERS = ["*"]

# ── Static files ──────────────────────────────────────────────────────────────
STATIC_URL = "/static/"
STATICFILES_DIRS = [
    d for d in [WEB_APP_DIR, os.path.join(ROOT_DIR, "frontend")] if os.path.exists(d)
]
STATIC_ROOT = os.path.join(BACKEND_DIR, "staticfiles")

# ── DRF ───────────────────────────────────────────────────────────────────────
REST_FRAMEWORK = {
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.MultiPartParser",
        "rest_framework.parsers.FormParser",
        "rest_framework.parsers.JSONParser",
    ],
    "DEFAULT_RENDERER_CLASSES": [
        "rest_framework.renderers.JSONRenderer",
    ],
    "EXCEPTION_HANDLER": "api_app.views.custom_exception_handler",
}

# ── App settings ──────────────────────────────────────────────────────────────
from journal_engine.gemini_config import DEFAULT_GEMINI_MODEL, get_gemini_model  # noqa: F401

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_MODEL = get_gemini_model()

# Configs dir
CONFIGS_DIR = os.path.join(BACKEND_DIR, "configs")
if not os.path.exists(CONFIGS_DIR):
    CONFIGS_DIR = os.path.join(ROOT_DIR, "configs")
os.environ["CONFIGS_DIR"] = CONFIGS_DIR
LANG_CONFIG_DIR = os.path.join(CONFIGS_DIR, "language")

# Audit logs dir
AUDIT_LOG_DIR = os.path.join(BACKEND_DIR, "audit_logs")
if not os.path.exists(AUDIT_LOG_DIR):
    AUDIT_LOG_DIR = os.path.join(ROOT_DIR, "audit_logs")
os.environ["AUDIT_LOG_DIR"] = AUDIT_LOG_DIR

# ── Logging Configuration ─────────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "DEBUG" if DEBUG else "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": "%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "standard",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": LOG_LEVEL,
    },
    "loggers": {
        "journal_engine": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "api_app": {
            "handlers": ["console"],
            "level": LOG_LEVEL,
            "propagate": False,
        },
    },
}
