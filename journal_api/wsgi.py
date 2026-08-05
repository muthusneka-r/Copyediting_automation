import os
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")

from django.core.wsgi import get_wsgi_application  # noqa: E402
application = get_wsgi_application()

# Vercel expects a callable named `app`
app = application
