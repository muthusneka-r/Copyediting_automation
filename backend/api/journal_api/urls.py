from django.urls import path, include, re_path
from django.views.generic import TemplateView
from django.conf import settings
from django.views.static import serve
import os

word_addin_dir = getattr(settings, "WORD_ADDIN_DIR", os.path.join(settings.BASE_DIR, "word_addin"))
web_app_dir = getattr(settings, "WEB_APP_DIR", os.path.join(settings.BASE_DIR, "frontend"))

urlpatterns = [
    # ── API routes ────────────────────────────────────────────────────────────
    path("", include("api_app.urls")),

    # ── Word Add-in static serving ────────────────────────────────────────────
    path("config.json", serve, {"document_root": word_addin_dir, "path": "config.json"}),
    path("manifest.xml", serve, {"document_root": word_addin_dir, "path": "manifest.xml"}),
    re_path(r"^src/(?P<path>.*)$", serve, {"document_root": os.path.join(word_addin_dir, "src")}),
    re_path(r"^assets/(?P<path>.*)$", serve, {"document_root": os.path.join(word_addin_dir, "assets")}),

    # ── Web App Static Assets ─────────────────────────────────────────────────
    re_path(r"^(?P<path>.*\.(css|js|png|jpg|svg|ico|woff|woff2))$", serve, {"document_root": web_app_dir}),

    # ── Web App SPA Root ──────────────────────────────────────────────────────
    path("", TemplateView.as_view(template_name="index.html"), name="frontend"),
]
