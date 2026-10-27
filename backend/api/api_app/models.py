from django.db import models
from journal_engine.gemini_config import DEFAULT_GEMINI_MODEL


class AnalysisDocument(models.Model):
    """
    Tracks an analyzed manuscript or text document and its version/fingerprint.
    """
    objects = models.Manager()

    DOCUMENT_STATUS_CHOICES = [
        ("open", "Open / In-Progress"),
        ("finalized", "Finalized"),
        ("expired", "Expired"),
    ]

    document_id = models.CharField(max_length=128, unique=True, db_index=True)
    file_fingerprint = models.CharField(max_length=64, db_index=True)
    title = models.CharField(max_length=512, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # ── Session Lifecycle & Revision ──
    revision = models.IntegerField(default=1, db_index=True)
    status = models.CharField(max_length=16, choices=DOCUMENT_STATUS_CHOICES, default="open", db_index=True)
    total_pages_expected = models.IntegerField(null=True, blank=True)
    page_tracking = models.JSONField(default=dict, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True, db_index=True)

    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"Document {self.document_id} ({self.file_fingerprint[:8]}) [rev {self.revision}]"


class AnalysisRecord(models.Model):
    """
    Persistent condition-level analysis record for a specific paragraph or document-wide check.
    Supports granular caching, retry tracking, and invalidation.
    """
    objects = models.Manager()

    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("processing", "Processing"),
        ("completed", "Completed"),
        ("failed", "Failed"),
        ("skipped", "Skipped"),
        ("invalidated", "Invalidated"),
    ]

    VALIDATION_OUTCOME_CHOICES = [
        ("none", "None / N/A"),
        ("provisional", "Provisional"),
        ("matched", "Matched / Satisfied"),
        ("confirmed_missing", "Confirmed Missing"),
        ("discrepancy", "Discrepancy"),
        ("unresolved", "Unresolved"),
        ("extra_reference", "Extra Reference"),
        ("pending_document_validation", "Pending Document Validation"),
        ("needs_review", "Needs Review"),
        ("ambiguous", "Ambiguous"),
    ]


    SCOPE_CHOICES = [
        ("paragraph", "Paragraph"),
        ("document", "Document"),
    ]

    document = models.ForeignKey(
        AnalysisDocument,
        on_delete=models.CASCADE,
        related_name="records",
        db_index=True
    )
    paragraph_id = models.CharField(max_length=128, db_index=True, blank=True, default="")
    content_hash = models.CharField(max_length=64, db_index=True)
    condition_id = models.CharField(max_length=64, db_index=True)
    condition_version = models.CharField(max_length=32, db_index=True, default="1.0")
    scope = models.CharField(max_length=16, choices=SCOPE_CHOICES, default="paragraph", db_index=True)
    dependency_hash = models.CharField(max_length=64, blank=True, default="", db_index=True)

    # Execution / Lifecycle status
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="completed", db_index=True)
    # Decoupled validation semantic outcome
    validation_outcome = models.CharField(max_length=64, choices=VALIDATION_OUTCOME_CHOICES, default="none", db_index=True)

    # Location & Revision
    page_number = models.IntegerField(null=True, blank=True, db_index=True)
    batch_id = models.CharField(max_length=64, blank=True, default="", db_index=True)
    revision = models.IntegerField(default=1, db_index=True)

    result = models.JSONField(default=dict, blank=True)
    model_name = models.CharField(max_length=64, default=DEFAULT_GEMINI_MODEL)
    error_info = models.TextField(blank=True, default="")
    retry_count = models.IntegerField(default=0)
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["document", "paragraph_id", "condition_id"]),
            models.Index(fields=["content_hash", "condition_id", "condition_version"]),
            models.Index(fields=["scope", "dependency_hash"]),
            models.Index(fields=["document", "page_number"]),
            models.Index(fields=["document", "validation_outcome"]),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["document", "paragraph_id", "condition_id", "condition_version", "content_hash"],
                name="unique_doc_para_condition_hash"
            )
        ]

    def __str__(self):
        return f"{self.condition_id} [{self.status}/{self.validation_outcome}] on {self.paragraph_id or 'doc'}"
