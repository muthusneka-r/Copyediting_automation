from django.urls import path
from . import views

urlpatterns = [
    path("health",        views.health,        name="health"),
    path("analyze-docx",  views.analyze_docx,  name="analyze-docx"),
    path("analyze",       views.analyze_text,  name="analyze"),
    path("download",      views.download_docx, name="download"),
    path("audit",         views.audit_action,  name="audit"),
    path("finalize",      views.finalize_document, name="finalize"),
    path("finalize-document", views.finalize_document, name="finalize-document"),
    path("analysis-cache/export/<str:document_id>", views.export_analysis_cache, name="export-analysis-cache"),
    path("analysis-cache/import", views.import_analysis_cache, name="import-analysis-cache"),
]
