from django.urls import path, include, re_path
from django.views.generic import TemplateView
from django.conf import settings
from django.views.static import serve
import os

urlpatterns = [
    # ── API routes ────────────────────────────────────────────────────────────
    path("", include("api_app.urls")),

    # ── Word Add-in static serving ────────────────────────────────────────────
    path("config.json", serve, {"document_root": os.path.join(settings.BASE_DIR, "word_addin"), "path": "config.json"}),
    path("manifest.xml", serve, {"document_root": os.path.join(settings.BASE_DIR, "word_addin"), "path": "manifest.xml"}),
    re_path(r"^src/(?P<path>.*)$", serve, {"document_root": os.path.join(settings.BASE_DIR, "word_addin", "src")}),

    # ── Web App Static Assets ─────────────────────────────────────────────────
    re_path(r"^(?P<path>.*\.(css|js|png|jpg|svg|ico|woff|woff2))$", serve, {"document_root": os.path.join(settings.BASE_DIR, "frontend")}),

    # ── Web App SPA Root ──────────────────────────────────────────────────────
    path("", TemplateView.as_view(template_name="index.html"), name="frontend"),
]

