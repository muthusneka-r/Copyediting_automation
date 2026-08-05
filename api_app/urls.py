from django.urls import path
from . import views

urlpatterns = [
    path("health",        views.health,        name="health"),
    path("analyze-docx",  views.analyze_docx,  name="analyze-docx"),
    path("analyze",       views.analyze_text,  name="analyze"),
    path("download",      views.download_docx, name="download"),
    path("audit",         views.audit_action,  name="audit"),
]
