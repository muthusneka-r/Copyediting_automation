from rest_framework import serializers


# ── Inbound ────────────────────────────────────────────────────────────────────

class AnalyzeDocxRequestSerializer(serializers.Serializer):
    """Accepts a .docx file upload + options for the full pipeline."""
    file            = serializers.FileField()
    target_language = serializers.CharField(default="uk", max_length=32)
    config          = serializers.CharField(required=False, default="sage_india.json", max_length=64)
    profile         = serializers.CharField(required=False, allow_blank=True, default="", max_length=64)
    gemini_api_key  = serializers.CharField(required=False, allow_blank=True, max_length=512)


class AnalyzeTextRequestSerializer(serializers.Serializer):
    """Text-only analysis (Word Add-in compatibility endpoint)."""
    text            = serializers.CharField(max_length=100_000)
    # The whole chapter, sent for context; a long chapter passes 100,000 characters.
    full_text       = serializers.CharField(required=False, allow_blank=True, default="", max_length=1_000_000)
    is_selection    = serializers.BooleanField(required=False, default=False)
    target_language = serializers.CharField(default="uk", max_length=32)
    config          = serializers.CharField(default="sage_india.json", max_length=64)
    gemini_api_key  = serializers.CharField(required=False, allow_blank=True, max_length=512)

    # ── Session & Multi-Page Location (Optional, backward-compatible) ──
    session_id      = serializers.CharField(required=False, allow_blank=True, default="", max_length=128)
    batch_id        = serializers.CharField(required=False, allow_blank=True, default="", max_length=64)
    page_number     = serializers.IntegerField(required=False, default=1)
    page_start      = serializers.IntegerField(required=False, default=None, allow_null=True)
    page_end        = serializers.IntegerField(required=False, default=None, allow_null=True)
    total_pages_expected = serializers.IntegerField(required=False, default=None, allow_null=True)
    empty_pages     = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    global_indices  = serializers.ListField(child=serializers.IntegerField(), required=False, default=None, allow_null=True)
    analysis_scope  = serializers.CharField(required=False, allow_blank=True, default="", max_length=32)
    doc_fingerprint = serializers.CharField(required=False, allow_blank=True, default="", max_length=128)
    is_batch        = serializers.BooleanField(required=False, default=False)
    batch_index     = serializers.IntegerField(required=False, default=None, allow_null=True)
    total_batches   = serializers.IntegerField(required=False, default=None, allow_null=True)

    def validate_text(self, value):
        if len(value) > 100_000:
            raise serializers.ValidationError(
                "Batch text exceeds maximum synchronous limit of 100,000 characters (~30-40 pages). "
                "Please submit your manuscript in smaller multi-page batches."
            )
        return value


class FinalizeSessionRequestSerializer(serializers.Serializer):
    """Explicit document finalization request."""
    session_id           = serializers.CharField(max_length=128)
    expected_total_pages = serializers.IntegerField(required=False, default=None, allow_null=True)
    config               = serializers.CharField(default="sage_india.json", max_length=64)


class DownloadRequestSerializer(serializers.Serializer):
    """Re-upload original file + accepted fix IDs to get corrected DOCX."""
    file            = serializers.FileField()
    target_language = serializers.CharField(default="uk", max_length=32)
    config          = serializers.CharField(default="sage_india.json", max_length=64)
    accepted_ids    = serializers.CharField(
        default="[]",
        help_text="JSON array of fix_id strings to apply",
    )
    gemini_api_key  = serializers.CharField(required=False, allow_blank=True, max_length=512)


class AuditRequestSerializer(serializers.Serializer):
    rule_id  = serializers.CharField(max_length=64)
    action   = serializers.CharField(max_length=32)
    original = serializers.CharField(max_length=2048, allow_blank=True)
    suggested = serializers.CharField(max_length=2048, allow_blank=True)
    applied  = serializers.CharField(max_length=2048, allow_blank=True, required=False)


# ── Outbound ──────────────────────────────────────────────────────────────────

class AnalysisResultSerializer(serializers.Serializer):
    rule_id   = serializers.CharField()
    category  = serializers.CharField()
    severity  = serializers.CharField()
    message   = serializers.CharField()
    original  = serializers.CharField()
    corrected = serializers.CharField(allow_null=True, allow_blank=True)
    status    = serializers.CharField()
    fix_id    = serializers.CharField(allow_blank=True, allow_null=True)
    para_index = serializers.IntegerField()
    is_document_level = serializers.BooleanField(default=False, required=False)
    char_start = serializers.IntegerField(default=-1)
    char_end   = serializers.IntegerField(default=-1)
    nav_context = serializers.CharField(allow_blank=True, required=False, default="")
    nav_offset  = serializers.IntegerField(default=-1)
    page_number = serializers.IntegerField(default=1, required=False)
    validation_outcome = serializers.CharField(default="none", required=False)
    is_provisional = serializers.BooleanField(default=False, required=False)


class IssueSerializer(serializers.Serializer):
    type   = serializers.CharField()
    level  = serializers.CharField()
    icon   = serializers.CharField()
    title  = serializers.CharField()
    detail = serializers.CharField()
    rule   = serializers.CharField()
    page_number = serializers.IntegerField(default=1, required=False)
    validation_outcome = serializers.CharField(default="none", required=False)
    is_provisional = serializers.BooleanField(default=False, required=False)


class QuerySerializer(serializers.Serializer):
    category = serializers.CharField()
    text     = serializers.CharField()


class DocStatsSerializer(serializers.Serializer):
    total_paras = serializers.IntegerField()
    table_paras = serializers.IntegerField()


class AnalyzeDocxResponseSerializer(serializers.Serializer):
    results    = AnalysisResultSerializer(many=True)
    issues     = IssueSerializer(many=True)
    queries    = QuerySerializer(many=True)
    doc_stats  = DocStatsSerializer()
    consistency_report = serializers.DictField()
    compliance_score = serializers.FloatField(required=False, default=100.0)

