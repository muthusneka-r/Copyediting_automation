import os
import sys

# ── Paths for Vercel and production deployment ────────────────────────────────
API_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))       # backend/api
BACKEND_DIR = os.path.dirname(API_DIR)                                       # backend
CORE_DIR = os.path.join(BACKEND_DIR, "core")                                 # backend/core
ROOT_DIR = os.path.dirname(BACKEND_DIR)                                      # project root

for p in [API_DIR, CORE_DIR, BACKEND_DIR, ROOT_DIR]:
    if p and p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")

from django.core.wsgi import get_wsgi_application  # noqa: E402
application = get_wsgi_application()

# Vercel expects a callable named `app`
app = application

# If running on Vercel with ephemeral SQLite fallback, ensure schema tables exist
try:
    from django.db import connection
    tables = connection.introspection.table_names()
    if "api_app_analysisdocument" not in tables:
        from django.core.management import call_command
        call_command("migrate", interactive=False, verbosity=0)
except Exception:
    pass

