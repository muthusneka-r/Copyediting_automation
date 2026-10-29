"""
api_app/views.py

Django REST Framework views replacing the FastAPI server.py.
Endpoints:
  POST /analyze-docx  — full DOCX upload pipeline (replaces Streamlit app.py logic)
  POST /analyze       — text-only analysis (Word Add-in compatibility)
  POST /download      — re-process + apply accepted fixes, return corrected DOCX
  POST /audit         — audit log entry
  GET  /health        — health check
"""

import os
import re
import json
import uuid
import time
import shutil
import tempfile
import traceback
import logging

logger = logging.getLogger(__name__)

from django.conf import settings
from django.http import HttpResponse
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser, FormParser, JSONParser
from rest_framework.response import Response
from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler as drf_exception_handler

from .serializers import (
    AnalyzeDocxRequestSerializer,
    AnalyzeTextRequestSerializer,
    FinalizeSessionRequestSerializer,
    DownloadRequestSerializer,
    AuditRequestSerializer,
)

# ── Journal engine imports ─────────────────────────────────────────────────────
from journal_engine.parser import DocxParser
from journal_engine.classifier import StructureClassifier
from journal_engine.metadata import MetadataValidator
from journal_engine.headings import HeadingDetector
from journal_engine.rules import RuleEngine
from journal_engine.rules.engine import deduplicate_issues
from journal_engine.scientific import ScientificValidator
from journal_engine.references import ReferenceValidator
from journal_engine.queries import QueryGenerator
from journal_engine.language import LanguageEngine
from journal_engine.audit_logger import AuditLogger
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.tracking.tracker import AnalysisTracker, compute_document_fingerprint

# ── Refactored core framework imports ──────────────────────────────────────────
import journal_engine.checkers
from journal_engine.core.rules_db import ProfileDB
from journal_engine.core.orchestrator import EditorialOrchestrator
from journal_engine.core.transformer import DocumentTransformer



# ── Helpers ────────────────────────────────────────────────────────────────────

def custom_exception_handler(exc, context):
    """Return consistent JSON error responses."""
    response = drf_exception_handler(exc, context)
    if response is None:
        return Response(
            {"error": str(exc), "detail": traceback.format_exc()},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    return response


def _save_upload_to_tmp(uploaded_file) -> str:
    """Save an InMemoryUploadedFile to /tmp and return the path."""
    suffix = ".docx"
    # Vercel only allows writes to /tmp; use system tempdir which maps to /tmp
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    for chunk in uploaded_file.chunks():
        tmp.write(chunk)
    tmp.close()
    return tmp.name


def _resolve_language(target_language: str) -> str:
    lang = target_language.lower()
    if lang in ("auto", "auto-detect"):
        return "uk"
    if "oxford" in lang or "gb" in lang or "uk" in lang:
        return "uk"
    if "au" in lang or "macquarie" in lang:
        return "au"
    if "us" in lang:
        return "us"
    return lang


def _run_full_pipeline(tmp_path: str, target_language: str, config_name: str, gemini_key: str):
    """
    Runs the complete analysis pipeline on a DOCX file (dry run).
    Returns (dom, parser, lang_engine, rule_engine, all_results, all_issues, queries, consistency_report, doc_stats, compliance_score)
    """
    config_path = os.path.join(settings.CONFIGS_DIR, config_name)
    lang_config_dir = settings.LANG_CONFIG_DIR

    profile_data = ProfileDB.load_profile(config_name)
    profile_lang = profile_data.get("language_variant")
    if profile_lang:
        lang = _resolve_language(profile_lang)
    else:
        lang = _resolve_language(target_language)

    # 1. Parse
    parser = DocxParser(tmp_path)
    dom = parser.parse()

    total_paras = len(dom.raw_paragraphs)
    table_paras = len([p for p in dom.raw_paragraphs if p.source.startswith("table:")])

    # Compute document fingerprint and register for persistent analysis tracking
    doc_id = None
    try:
        with open(tmp_path, "rb") as f:
            doc_fingerprint = compute_document_fingerprint(f.read())
        doc_id = doc_fingerprint
        doc_title = dom.front_matter.title if hasattr(dom, "front_matter") and dom.front_matter.title else os.path.basename(tmp_path)
        AnalysisTracker.get_or_create_document(
            document_id=doc_id,
            file_fingerprint=doc_fingerprint,
            title=doc_title,
            metadata={"config": config_name, "target_language": lang, "paras": total_paras}
        )
    except Exception as e:
        logger.debug("Failed to register document in tracker: %s", e)

    # 2. Classify
    classifier = StructureClassifier()
    dom = classifier.classify(dom)

    # 3. Metadata
    meta_val = MetadataValidator()
    dom.front_matter, meta_errors = meta_val.validate(dom.front_matter, profile=profile_data)

    # 4. Headings
    heading_det = HeadingDetector()
    heading_det.detect_headings(dom)

    # 5. Language Engine (dry run)
    lang_engine = LanguageEngine(
        target_language=lang,
        config_dir=lang_config_dir,
        gemini_api_key=gemini_key or None,
        profile=profile_data,
        document_id=doc_id,
    )
    dom, lang_results, consistency_report = lang_engine.process_document(dom, dry_run=True)

    # 6. Rule Engine (dry run)
    rule_engine = RuleEngine(config_path)
    rule_results = rule_engine.validate_document(dom, dry_run=True, target_language=lang)

    all_results = rule_results + lang_results
    all_results = deduplicate_issues(all_results)

    is_unisc_profile = (
        "unisc" in config_name.lower()
        or "risepoint" in config_name.lower()
        or (profile_data.get("publisher") or "").lower() == "unisc risepoint"
        or (profile_data.get("journal_name") or "").lower() == "unisc / risepoint"
        or (profile_data.get("document_type") or "").lower() == "courseware"
    )
    if is_unisc_profile:
        unisc_excluded_spacing_rules = {
            "SPACING_MULTIPLE",
            "MULTIPLE_SPACES",
            "LANG_GRAMMAR_CONSECUTIVE_SPACES",
            "LANG_GRAMMAR_WHITESPACE_RULE",
            "CONSECUTIVE_SPACES",
            "WHITESPACE_RULE",
        }
        all_results = [
            r for r in all_results
            if r.rule_id not in unisc_excluded_spacing_rules
            and not any(r.rule_id.endswith(suff) for suff in ("_CONSECUTIVE_SPACES", "_WHITESPACE_RULE"))
        ]

    # 7. Scientific
    sci_val = ScientificValidator()
    sci_errors = sci_val.validate(dom)

    # 8. References
    ref_val = ReferenceValidator()
    ref_errors = ref_val.validate(dom)

    # ── Build issues list ──────────────────────────────────────────────────────
    all_issues = []
    pub_name = (profile_data.get("publisher") if profile_data else None) or "Publisher"

    for e in meta_errors:
        if e == "MISSING_ABSTRACT":
            all_issues.append({"type": "metadata", "level": "error",
                "icon": "📋", "title": "Missing Abstract",
                "detail": f"No abstract was found. {pub_name} requires an abstract of 150–250 words.",
                "rule": "META_ABSTRACT"})
        elif e == "MISSING_AFFILIATION":
            all_issues.append({"type": "metadata", "level": "error",
                "icon": "🏛️", "title": "Missing Author Affiliation",
                "detail": "Author affiliation details are absent from the manuscript.",
                "rule": "META_AFFILIATION"})
        elif e == "MISSING_KEYWORDS":
            all_issues.append({"type": "metadata", "level": "error",
                "icon": "🔑", "title": "Missing Keywords",
                "detail": f"No keywords provided. {pub_name} requires 4–8 keywords.",
                "rule": "META_KEYWORDS"})
        elif e.startswith("KEYWORD_COUNT:"):
            count = int(e.split(":")[1])
            direction = "too many" if count > 8 else "too few"
            all_issues.append({"type": "metadata", "level": "warning",
                "icon": "🔑", "title": f"Keyword Count ({count}) Out of Range",
                "detail": f"Found {count} keywords. Sage India requires 4–8. There are {direction}.",
                "rule": "META_KEYWORDS_COUNT"})
        elif e.startswith("ABSTRACT_WORD_COUNT:"):
            count = e.split(":")[1]
            all_issues.append({"type": "metadata", "level": "warning",
                "icon": "📋", "title": f"Abstract Word Count ({count}) Out of Range",
                "detail": f"Abstract has {count} words. The recommended range is 150–250 words.",
                "rule": "META_ABSTRACT_COUNT"})
        else:
            all_issues.append({"type": "metadata", "level": "info",
                "icon": "ℹ️", "title": "Metadata Note", "detail": e, "rule": "META_OTHER"})

    for r in all_results:
        if r.status == "Fail":
            all_issues.append({"type": "style_fail", "level": "error",
                "icon": "❌", "title": f"Rule Failed: {r.rule_id}",
                "detail": r.message + (f'\n  Original: "{r.original}"' if r.original else ""),
                "rule": r.rule_id})

    for e in sci_errors:
        all_issues.append({"type": "scientific", "level": "warning",
            "icon": "🔬", "title": "Figure/Table Issue", "detail": e, "rule": "SCI"})

    for e in ref_errors:
        all_issues.append({"type": "reference", "level": "warning",
            "icon": "📚", "title": "Reference Issue", "detail": e, "rule": "REF"})

    if consistency_report.get("is_mixed"):
        uk = consistency_report["uk_count"]
        us = consistency_report["us_count"]
        rec = consistency_report["recommended_target"]
        all_issues.append({"type": "consistency", "level": "warning",
            "icon": "🌐", "title": "Mixed UK/US Spelling Detected",
            "detail": f"Found {uk} UK-style and {us} US-style words. Recommend converting to {rec} English.",
            "rule": "LANG_CONSISTENCY"})

    # ── Build queries list ─────────────────────────────────────────────────────
    queries = []
    q_gen = QueryGenerator()
    
    author_name_str = "the author(s)"
    if hasattr(dom, "front_matter") and dom.front_matter.authors:
        author_name_str = ", ".join(dom.front_matter.authors)

    for e in meta_errors:
        if e == "MISSING_ABSTRACT":
            queries.append({"category": "Abstract", "text": "Please provide an abstract of 150–250 words for this article."})
        elif e == "MISSING_AFFILIATION":
            queries.append({"category": "Affiliation", "text": q_gen.generate_query("missing_affiliations", author_name=author_name_str)})
        elif e == "MISSING_KEYWORDS":
            queries.append({"category": "Keywords", "text": q_gen.generate_query("missing_keywords")})
        elif e.startswith("KEYWORD_COUNT:"):
            count = int(e.split(":")[1])
            if count > 8:
                queries.append({"category": "Keywords", "text": q_gen.generate_query("too_many_keywords", count=count - 8)})
        elif e.startswith("ABSTRACT_WORD_COUNT:"):
            count = e.split(":")[1]
            queries.append({"category": "Abstract", "text": f"The abstract word count ({count}) is outside the recommended range of 150–250 words. Please revise."})

    if consistency_report.get("is_mixed"):
        queries.append({"category": "Language",
            "text": f"Mixed spelling detected ({consistency_report['uk_count']} UK / {consistency_report['us_count']} US words). Please standardise to {consistency_report['recommended_target']} English throughout."})

    # ── Refactored Workflow Orchestration ──────────────────────────────────────
    # The CopyEditingChecker re-runs RuleEngine internally, which would produce
    # exact duplicates of every rule result already in all_results.  Exclude it
    # from the orchestrator pass; rule results are already merged above.
    orch_profile = {**profile_data}
    if "checkers" in orch_profile:
        orch_profile["checkers"] = [
            c for c in orch_profile["checkers"] if c != "copy_editing"
        ]
    orchestrator = EditorialOrchestrator(orch_profile)
    workflow_issues, workflow_queries, workflow_notes, compliance_score = orchestrator.run_pipeline(dom)

    # Map workflow issues to legacy dict structure to maintain backward compatibility
    category_icons = {
        "Metadata": "📋",
        "Structure": "🏛️",
        "Spelling": "🔤",
        "Accessibility": "♿",
        "References": "📚",
    }
    # Track already-seen findings using canonical rule IDs and locations so
    # Orchestrator-sourced issues do not duplicate RuleEngine or LanguageEngine findings.
    from journal_engine.core.orchestrator import CANONICAL_RULE_MAP

    _seen_issue_keys: set = set()
    for r in all_results:
        norm_r = CANONICAL_RULE_MAP.get(r.rule_id, r.rule_id)
        if norm_r.startswith("JSD_"):
            norm_r = CANONICAL_RULE_MAP.get(norm_r[4:], norm_r[4:])
        _seen_issue_keys.add((r.para_index, norm_r, (r.original or "").strip()))

    for iss in all_issues:
        r_id = iss.get("rule", "")
        norm_r = CANONICAL_RULE_MAP.get(r_id, r_id)
        _seen_issue_keys.add((-1, norm_r, ""))
        if norm_r.startswith("META_"):
            _seen_issue_keys.add((-1, "MISSING_" + norm_r[5:], ""))

    for wi in workflow_issues:
        norm_r = CANONICAL_RULE_MAP.get(wi.rule_id, wi.rule_id)
        if norm_r.startswith("JSD_"):
            norm_r = CANONICAL_RULE_MAP.get(norm_r[4:], norm_r[4:])
        is_doc_lvl = (wi.para_index < 0) or getattr(wi, "is_document_level", False)
        p_idx = -1 if is_doc_lvl else wi.para_index
        _key = (p_idx, norm_r, (wi.original or "").strip())
        if _key in _seen_issue_keys:
            continue
        _seen_issue_keys.add(_key)
        icon = category_icons.get(wi.category, "🔍")
        is_doc_lvl = (wi.para_index < 0) or getattr(wi, "is_document_level", False)
        all_issues.append({
            "type": wi.category.lower(),
            "level": wi.severity.lower(),
            "icon": icon,
            "title": wi.rule_id,
            "detail": wi.message,
            "rule": wi.rule_id,
            "para_index": -1 if is_doc_lvl else wi.para_index,
            "is_document_level": is_doc_lvl,
            "original": getattr(wi, "original", ""),
            "status": getattr(wi, "status", "Unresolved"),
        })

    # Map workflow queries with deduplication
    seen_query_texts: set = {q["text"] for q in queries}
    for wq in workflow_queries:
        if wq.text in seen_query_texts:
            continue
        seen_query_texts.add(wq.text)
        is_doc_lvl = (wq.para_index < 0) or getattr(wq, "is_document_level", False)
        queries.append({
            "category": wq.category,
            "text": wq.text,
            "para_index": -1 if is_doc_lvl else wq.para_index,
            "is_document_level": is_doc_lvl,
        })

    doc_stats = {"total_paras": total_paras, "table_paras": table_paras}

    return dom, parser, lang_engine, rule_engine, all_results, all_issues, queries, consistency_report, doc_stats, compliance_score, workflow_issues


def _serialize_results(all_results) -> list:
    return [
        {
            "rule_id":    r.rule_id,
            "category":   r.category or "General",
            "severity":   r.severity or "Warning",
            "message":    r.message,
            "original":   r.original,
            "corrected":  r.corrected,
            "status":     r.status,
            "fix_id":     r.fix_id,
            "para_index": r.para_index,
            "char_start": getattr(r, "char_start", -1),
            "char_end":   getattr(r, "char_end", -1),
        }
        for r in all_results
        if r.status != "Pass"
    ]


def _resolve_profile_config(name: str | None = None) -> str:
    alias_map = {
        "jsd": "jsd.json",
        "jsd.json": "jsd.json",
        "journal_of_surgical_dermatology": "jsd.json",
        "journal of surgical dermatology": "jsd.json",
        "journal of surgical dermatology (jsd)": "jsd.json",
        "journal of education for sustainable development": "sage_india.json",
        "journal of sustainable development": "sage_india.json",
        "jesd": "sage_india.json",
        "sage_india": "sage_india.json",
        "sage india": "sage_india.json",
        "sage_india.json": "sage_india.json",
        "si": "sage_india.json",
        "unisc": "unisc_risepoint.json",
        "unisc.json": "unisc_risepoint.json",
        "unisc_risepoint": "unisc_risepoint.json",
        "unisc_risepoint.json": "unisc_risepoint.json",
        "unisc risepoint": "unisc_risepoint.json",
        "unisc / risepoint": "unisc_risepoint.json",
        "unisc risepoint core style guide": "unisc_risepoint.json",
        "unisc risepoint core style guide.json": "unisc_risepoint.json",
        "unisc_risepoint_core_style_guide": "unisc_risepoint.json",
        "unisc_risepoint_core_style_guide.json": "unisc_risepoint.json",
    }
    clean = (name or "").strip().lower()
    if clean in alias_map:
        return alias_map[clean]
    norm = re.sub(r"[\s\-_/]+", " ", clean).strip()
    if norm.startswith("unisc") or "risepoint" in norm:
        return "unisc_risepoint.json"
    if clean and not clean.endswith(".json"):
        return f"{clean}.json"
    return clean or "sage_india.json"


# ── Views ──────────────────────────────────────────────────────────────────────

@api_view(["GET"])
def health(request):
    """Simple health check."""
    return Response({
        "status": "ok",
        "service": "Journal Automation Engine (Django)",
        "has_java": bool(shutil.which("java")),
        "java_path": shutil.which("java") or None,
        "db_engine": settings.DATABASES["default"]["ENGINE"].split(".")[-1],
    })


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def analyze_docx(request):
    """
    Full DOCX pipeline endpoint.
    Accepts: multipart/form-data with `file`, `target_language`, `config`, optional `gemini_api_key`
    Returns: JSON with results, issues, queries, doc_stats, consistency_report, compliance_score
    """
    serializer = AnalyzeDocxRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data
    gemini_key = data.get("gemini_api_key", "") or settings.GEMINI_API_KEY
    tmp_path = None

    try:
        tmp_path = _save_upload_to_tmp(data["file"])

        config_name = _resolve_profile_config(data.get("profile") or data.get("config"))

        (dom, parser, lang_engine, rule_engine,
         all_results, all_issues, queries,
         consistency_report, doc_stats, compliance_score, workflow_issues) = _run_full_pipeline(
            tmp_path,
            data["target_language"],
            config_name,
            gemini_key,
        )

        return Response({
            "results":            _serialize_results(all_results),
            "issues":             all_issues,
            "queries":            queries,
            "doc_stats":          doc_stats,
            "consistency_report": consistency_report,
            "compliance_score":   compliance_score,
        })

    except Exception as exc:
        return Response(
            {"error": str(exc), "traceback": traceback.format_exc()},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def download_docx(request):
    """
    Re-runs analysis on the uploaded file, applies only the accepted fixes,
    and returns the corrected DOCX as a binary download.

    Because Vercel is stateless, the client re-sends the original file alongside
    the JSON array of accepted fix_ids.
    """
    serializer = DownloadRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data
    gemini_key = data.get("gemini_api_key", "") or settings.GEMINI_API_KEY
    tmp_path = None
    out_path = None

    try:
        # Parse the accepted IDs JSON array
        try:
            accepted_ids = set(json.loads(data["accepted_ids"]))
        except (json.JSONDecodeError, TypeError):
            accepted_ids = set()

        tmp_path = _save_upload_to_tmp(data["file"])

        config_name = _resolve_profile_config(data.get("profile") or data.get("config"))

        (dom, parser, lang_engine, rule_engine,
         all_results, _, _, _, _, compliance_score, workflow_issues) = _run_full_pipeline(
            tmp_path,
            data["target_language"],
            config_name,
            gemini_key,
        )


        # Mark each result as accepted/rejected per the client's selection
        for r in all_results:
            r.accepted = (r.fix_id in accepted_ids) if r.fix_id else False

        # Apply fixes to DOM
        lang_engine.apply_confirmed_language_fixes(dom, all_results)
        rule_engine.apply_confirmed_fixes(dom, all_results)

        # Apply structural/editorial transformations (casing, JSD tags, block quotes)
        profile_data = ProfileDB.load_profile(config_name)
        DocumentTransformer.apply_editorial_transformations(
            dom,
            workflow_issues,
            profile_data,
            accepted_issue_ids=accepted_ids if accepted_ids else None
        )
        DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile_data)

        # Save corrected DOCX
        out_path = tmp_path.replace(".docx", "_corrected.docx")
        parser.save_corrected_document(dom, out_path)

        with open(out_path, "rb") as f:
            docx_bytes = f.read()

        response = HttpResponse(
            docx_bytes,
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        response["Content-Disposition"] = 'attachment; filename="Corrected_Manuscript.docx"'
        response["Access-Control-Allow-Origin"] = "*"
        return response

    except Exception as exc:
        return Response(
            {"error": str(exc), "traceback": traceback.format_exc()},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    finally:
        for path in [tmp_path, out_path]:
            if path and os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError:
                    pass


@api_view(["POST"])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def analyze_text(request):
    """
    Text-only analysis – maintains backward compatibility with the Word Add-in.
    Accepts: JSON { text, target_language, config }
    Returns: list of AnalysisResult objects
    """
    t_start = time.perf_counter()
    timings = {}

    raw_req_id = request.headers.get("X-Request-ID") or (request.data.get("request_id") if isinstance(request.data, dict) else None)
    if raw_req_id and isinstance(raw_req_id, str):
        clean_id = re.sub(r"[^a-zA-Z0-9_\-]", "", raw_req_id)[:64]
        request_id = clean_id if clean_id else f"req_{uuid.uuid4().hex[:8]}"
    else:
        request_id = f"req_{uuid.uuid4().hex[:8]}" 

    serializer = AnalyzeTextRequestSerializer(data=request.data)
    if not serializer.is_valid():
        logger.warning("[REQ:%s] analyze_text validation failed: %s", request_id, serializer.errors)
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data
    config_name = _resolve_profile_config(data.get("config"))
    config_path = os.path.join(settings.CONFIGS_DIR, config_name)
    lang_config_dir = settings.LANG_CONFIG_DIR

    try:
        profile_data = ProfileDB.load_profile(config_name)
        profile_lang = profile_data.get("language_variant")
        if profile_lang:
            lang = _resolve_language(profile_lang)
        else:
            lang = _resolve_language(data["target_language"])
        gemini_key = str(data.get("gemini_api_key", "") or getattr(settings, "GEMINI_API_KEY", "") or "")
        
        session_id = (data.get("session_id") or "").strip()
        batch_index = data.get("batch_index")
        total_batches = data.get("total_batches")
        is_batch = data.get("is_batch", False) or (total_batches is not None and total_batches > 1) or bool(data.get("batch_id") and data.get("batch_id") != "single")
        batch_id = data.get("batch_id") or (f"batch_{batch_index}" if batch_index is not None else "")

        if is_batch and batch_index is not None and "page_number" not in request.data:
            page_number = batch_index + 1
        else:
            page_number = data.get("page_number", 1)

        page_start = data.get("page_start") or page_number
        page_end = data.get("page_end") or page_start
        total_pages_expected = data.get("total_pages_expected") or (total_batches if is_batch else None)
        empty_pages = data.get("empty_pages", [])

        timings["serializer_and_profile_ms"] = round((time.perf_counter() - t_start) * 1000, 1)
        t_track_start = time.perf_counter()

        # Track persistent analysis for plain text / selected text
        is_selection = data.get("is_selection", False) or (data.get("analysis_scope") in ("selection", "partial"))
        is_batch = data.get("is_batch", False) or (total_batches is not None and total_batches > 1) or bool(batch_id and batch_id != "single")
        doc_id = None

        logger.info(
            "[REQ:%s] analyze_text started: config=%s lang=%s is_selection=%s is_batch=%s text_chars=%d",
            request_id, config_name, lang, is_selection, is_batch, len(data.get("text", ""))
        )
        try:
            if session_id:
                doc_id = session_id
                AnalysisTracker.get_or_create_session(
                    session_id=session_id,
                    total_pages_expected=total_pages_expected,
                    metadata={"config": config_name, "target_language": lang}
                )
            elif not is_selection:
                doc_fingerprint = compute_document_fingerprint(data["text"])
                doc_id = doc_fingerprint
                AnalysisTracker.get_or_create_document(
                    document_id=doc_id,
                    file_fingerprint=doc_fingerprint,
                    title="Selected Text Analysis",
                    metadata={"config": config_name, "target_language": lang, "type": "text_analysis"}
                )
        except Exception as e:
            logger.debug("Failed to register text analysis in tracker: %s", e)

        timings["tracker_ms"] = round((time.perf_counter() - t_track_start) * 1000, 1)

        t_init_start = time.perf_counter()
        lang_engine = LanguageEngine(
            lang,
            lang_config_dir,
            gemini_key or None,
            profile=profile_data,
            document_id=doc_id,
        )
        rule_engine = RuleEngine(config_path)
        timings["engines_init_ms"] = round((time.perf_counter() - t_init_start) * 1000, 1)
        t_dom_start = time.perf_counter()

        global_indices = data.get("global_indices")
        if global_indices is None and isinstance(request.data, dict):
            global_indices = request.data.get("global_indices")

        paragraphs = re.split(r"\r\n|\r|\n", data["text"])
        dom = DocumentDOM()

        for i, p_text in enumerate(paragraphs):
            run = Run(text=p_text)
            g_idx = global_indices[i] if (global_indices and i < len(global_indices)) else i
            dom.raw_paragraphs.append(Paragraph(
                id=f"p_{g_idx}",
                text=p_text,
                runs=[run],
                source="body",
                docx_para_index=g_idx,
                style_name="Normal",
            ))

        is_selection = data.get("is_selection", False) or (data.get("analysis_scope") in ("selection", "partial"))
        is_batch = data.get("is_batch", False) or (data.get("total_batches") is not None and data.get("total_batches") > 1) or bool(batch_id and batch_id != "single")
        dom.is_selection = is_selection
        dom.analysis_scope = "selection" if is_selection else "full_document"
        full_text = (data.get("full_text") or "").strip()
        doc_metadata_rules = {"MISSING_AFFILIATION", "MISSING_ABSTRACT", "MISSING_KEYWORDS"}

        if session_id:
            try:
                AnalysisTracker.record_batch(
                    session_id=session_id,
                    paragraphs=dom.raw_paragraphs,
                    page_start=page_start,
                    page_end=page_end,
                    batch_id=batch_id,
                    empty_pages=empty_pages,
                    config_name=config_name,
                    target_language=lang,
                    is_selection=is_selection,
                    gemini_handler=lang_engine.llm_handler,
                    global_indices=global_indices,
                )
            except Exception as e:
                logger.debug("Failed in record_batch: %s", e)

        # Classify the plain text (best effort)
        classifier = StructureClassifier()
        dom = classifier.classify(dom)
        
        # Populate Metadata
        meta_val = MetadataValidator()
        dom.front_matter, _ = meta_val.validate(dom.front_matter)

        # Determine whether front-matter evaluation is applicable to this selection
        selection_has_front_matter = False
        if is_selection:
            if global_indices is not None and len(global_indices) > 0:
                has_first_para = (0 in global_indices)
                has_fm_para = any(
                    getattr(p, "is_title", False) or getattr(p, "is_author", False)
                    or getattr(p, "is_abstract", False) or getattr(p, "is_keyword", False)
                    for p in dom.raw_paragraphs
                )
                selection_has_front_matter = has_first_para or has_fm_para
            else:
                # If no position metadata provided, preserve backwards compatibility for tests
                selection_has_front_matter = True

        doc_dom = None
        if is_selection and full_text and selection_has_front_matter:
            # Front matter is located within the initial document section (cap at 30 paragraphs)
            full_paragraphs = re.split(r"\r\n|\r|\n", full_text)[:30]
            doc_dom = DocumentDOM()
            for fi, fp_text in enumerate(full_paragraphs):
                doc_dom.raw_paragraphs.append(Paragraph(
                    id=f"doc_p_{fi}",
                    text=fp_text,
                    runs=[Run(text=fp_text)],
                    source="body",
                    docx_para_index=fi,
                    style_name="Normal",
                ))
            doc_dom = classifier.classify(doc_dom)
            meta_val.validate(doc_dom.front_matter)

        # Prepare orchestrator checkers and rule skips so RuleEngine does not
        # execute duplicate checks that are handled by dedicated checkers.
        orch_profile_text = {**profile_data}
        checkers_to_skip = {"copy_editing"}
        if is_selection or is_batch:
            checkers_to_skip.add("front_matter")
        if is_batch:
            checkers_to_skip.add("references")
        active_checkers = orch_profile_text.get("checkers", ["front_matter", "headings", "tables_figures", "copy_editing"])
        orch_profile_text["checkers"] = [
            c for c in active_checkers if c not in checkers_to_skip
        ]

        rule_skips = set()
        if "style_conventions" in orch_profile_text["checkers"]:
            rule_skips.update({
                "JSD_NUMBER_SPELLING_1_9", "NUMBER_SPELLING_1_9",
                "JSD_SINGLE_QUOTES", "SINGLE_QUOTES",
                "JSD_CENTURY_SPELLING", "CENTURY_SPELLING",
                "JSD_BLOCK_QUOTE_WARNING", "BLOCK_QUOTE_THRESHOLD"
            })
        if "front_matter" in orch_profile_text["checkers"]:
            rule_skips.update({"STRUCT_ABSTRACT_LENGTH", "STRUCT_KW_COUNT"})

        timings["dom_and_classify_ms"] = round((time.perf_counter() - t_dom_start) * 1000, 1)

        t_lang_proc = time.perf_counter()
        _, lang_results, _ = lang_engine.process_document(
            dom,
            dry_run=True,
            full_text=full_text,
            doc_dom=doc_dom,
        )
        timings["lang_process_doc_ms"] = round((time.perf_counter() - t_lang_proc) * 1000, 1)
        if hasattr(lang_engine, "last_timings"):
            timings["lang_substages"] = lang_engine.last_timings

        t_rule_proc = time.perf_counter()
        rule_results = rule_engine.validate_document(dom, dry_run=True, target_language=lang, skip_rules=rule_skips)
        all_results = rule_results + lang_results
        all_results = deduplicate_issues(all_results)
        timings["rule_validate_doc_ms"] = round((time.perf_counter() - t_rule_proc) * 1000, 1)

        output = []
        for r in all_results:
            if r.status != "Pass":
                is_doc_lvl = getattr(r, "is_document_level", False) or (r.para_index < 0)
                val_outcome = getattr(r, "validation_outcome", "none")
                is_prov = getattr(r, "is_provisional", False)
                classification = getattr(r, "classification", "") or (val_outcome.upper() if val_outcome != "none" else "NONE")
                p_idx = -1 if is_doc_lvl else r.para_index
                g_idx = p_idx
                if p_idx >= 0 and global_indices and p_idx < len(global_indices):
                    g_idx = global_indices[p_idx]
                elif hasattr(r, "global_para_index") and getattr(r, "global_para_index") is not None:
                    g_idx = getattr(r, "global_para_index")

                output.append({
                    "rule_id":    r.rule_id,
                    "category":   r.category or "General",
                    "severity":   r.severity or "Warning",
                    "message":    r.message,
                    "original":   r.original,
                    "corrected":  r.corrected,
                    "status":     r.status,
                    "fix_id":     r.fix_id,
                    "para_index": p_idx,
                    "global_para_index": g_idx,
                    "is_document_level": is_doc_lvl,
                    "char_start": getattr(r, "char_start", -1),
                    "char_end":   getattr(r, "char_end", -1),
                    "nav_context": getattr(r, "nav_context", ""),
                    "nav_offset":  getattr(r, "nav_offset", -1),
                    "validation_outcome": val_outcome,
                    "is_provisional": is_prov,
                    "classification": classification,
                })
                
        # Run EditorialOrchestrator to get Author Queries and Checker Issues.
        # Exclude copy_editing from the orchestrator: RuleEngine results are already
        # in all_results above and CopyEditingChecker would duplicate them.
        t_orch_start = time.perf_counter()
        orchestrator = EditorialOrchestrator(orch_profile_text)
        workflow_issues, workflow_queries, _, _ = orchestrator.run_pipeline(dom)

        # If analyzing a selection with full_text provided, evaluate document-level metadata against full_dom
        if is_selection and full_text and doc_dom:
            try:
                from journal_engine.checkers.front_matter import FrontMatterChecker
                doc_meta_issues = FrontMatterChecker().check(doc_dom, profile_data)
                # Keep only missing metadata rules from doc_dom
                for dmi in doc_meta_issues:
                    if dmi.rule_id in doc_metadata_rules:
                        workflow_issues.append(dmi)
                # Also extract author queries from these doc_dom issues
                doc_meta_queries = orchestrator._extract_author_queries(doc_meta_issues, doc_dom)
                for dmq in doc_meta_queries:
                    workflow_queries.append(dmq)
            except Exception as e:
                logger.debug("Failed checking doc_dom metadata: %s", e)
        timings["orchestrator_pipeline_ms"] = round((time.perf_counter() - t_orch_start) * 1000, 1)

        # Dedup: track canonical (rule, para_index, original) keys already present in output
        # so orchestrator issues don't repeat what RuleEngine+LanguageEngine already reported.
        from journal_engine.core.orchestrator import CANONICAL_RULE_MAP

        def _get_issue_dedup_key(rule_id: str, p_idx: int, orig: str, is_doc: bool):
            norm_r = CANONICAL_RULE_MAP.get(rule_id, rule_id)
            if norm_r.startswith("JSD_"):
                norm_r = CANONICAL_RULE_MAP.get(norm_r[4:], norm_r[4:])
            clean_orig = (orig or "").strip()
            if is_doc or p_idx < 0:
                return ("DOC", norm_r, clean_orig)
            return (p_idx, norm_r, clean_orig)

        _seen_output_keys: set = set()
        for item in output:
            is_dl = item.get("is_document_level", False) or (item.get("para_index", 0) < 0)
            _seen_output_keys.add(
                _get_issue_dedup_key(item["rule_id"], item.get("para_index", -1), item.get("original", ""), is_dl)
            )

        seen_doc_rules = set()

        for wi in workflow_issues:
            if wi.status == "Pass":
                continue
            is_doc_level = (wi.para_index < 0) or getattr(wi, "is_document_level", False) or (wi.rule_id in doc_metadata_rules)

            # If is_selection and no full_text, skip document-level metadata issues to prevent false positives
            if is_selection and not full_text and wi.rule_id in doc_metadata_rules:
                continue
            # Deduplicate document-level metadata issues: display only once
            if wi.rule_id in doc_metadata_rules:
                if wi.rule_id in seen_doc_rules:
                    continue
                seen_doc_rules.add(wi.rule_id)

            _key = _get_issue_dedup_key(wi.rule_id, wi.para_index, wi.original or "", is_doc_level)
            if _key in _seen_output_keys:
                continue
            _seen_output_keys.add(_key)

            p_idx = -1 if is_doc_level else wi.para_index
            g_idx = getattr(wi, "global_para_index", None)
            if g_idx is None or g_idx < 0:
                if p_idx >= 0 and global_indices and p_idx < len(global_indices):
                    g_idx = global_indices[p_idx]
                else:
                    g_idx = p_idx

            output.append({
                "rule_id": wi.rule_id,
                "category": wi.category,
                "severity": wi.severity,
                "message": wi.message,
                "original": wi.original,
                "corrected": wi.corrected,
                "status": wi.status,
                "fix_id": wi.issue_id,
                "para_index": p_idx,
                "global_para_index": g_idx,
                "is_document_level": is_doc_level,
                "char_start": getattr(wi, "char_start", -1),
                "char_end":   getattr(wi, "char_end", -1),
                "validation_outcome": getattr(wi, "validation_outcome", "none"),
                "is_provisional": getattr(wi, "is_provisional", False),
                "classification": getattr(wi, "classification", "") or (getattr(wi, "validation_outcome", "none").upper() if getattr(wi, "validation_outcome", "none") != "none" else "NONE"),
            })

        # Also convert Author Queries into distinct issues for the Word Add-in
        seen_query_keys = set()
        for wq in workflow_queries:
            is_doc_level = (wq.para_index < 0) or getattr(wq, "is_document_level", False)
            if is_selection and not full_text and is_doc_level:
                continue
            q_key = (wq.category, wq.text) if is_doc_level else (wq.category, wq.para_index, wq.text)
            if q_key in seen_query_keys:
                continue
            seen_query_keys.add(q_key)

            p_idx = -1 if is_doc_level else wq.para_index
            g_idx = getattr(wq, "global_para_index", None)
            if g_idx is None or g_idx < 0:
                if p_idx >= 0 and global_indices and p_idx < len(global_indices):
                    g_idx = global_indices[p_idx]
                else:
                    g_idx = p_idx

            output.append({
                "rule_id": "AUTHOR_QUERY",
                "category": wq.category,
                "severity": "Info",
                "message": wq.text,
                "original": "",
                "corrected": "",
                "status": "Unresolved",
                "fix_id": wq.query_id,
                "para_index": p_idx,
                "global_para_index": g_idx,
                "is_document_level": is_doc_level,
                "char_start": getattr(wq, "char_start", -1),
                "char_end":   getattr(wq, "char_end", -1),
            })

        # Attach accurate page locations, scope, and provisional flags to output
        p_count = max(1, len(dom.raw_paragraphs))
        span = max(1, page_end - page_start + 1)
        for item in output:
            p_idx = item.get("para_index", 0)
            if p_idx >= 0:
                item["page_number"] = page_start + min(span - 1, int(p_idx * span / p_count))
            else:
                item["page_number"] = page_start

            item["analysis_scope"] = "selection" if is_selection else "full_document"
            item["doc_validation_status"] = "pending" if is_selection else "validated"

            if is_selection:
                # In selection/partial analysis, unmatched citations must remain provisional
                # and marked as pending_document_validation with Info severity.
                if item.get("rule_id") in ("MISSING_REFERENCE_INFORMATION", "CE_REFERENCE_INTEGRITY_001"):
                    if item.get("classification") in ("PROVISIONAL", "PENDING_DOCUMENT_VALIDATION", "NONE", "") or item.get("validation_outcome") in ("provisional", "pending_document_validation", "none"):
                        item["is_provisional"] = True
                        item["validation_outcome"] = "pending_document_validation"
                        item["status"] = "Pending Validation"
                        item["classification"] = "PENDING_DOCUMENT_VALIDATION"
                        item["severity"] = "Info"
                        item["message"] = f"Citation '{item.get('original', '')}' detected. Reference matching requires full-document analysis."
            elif session_id:
                if item.get("rule_id") == "MISSING_REFERENCE_INFORMATION":
                    item["is_provisional"] = True
                    item["validation_outcome"] = "provisional"
                    item["status"] = "Pending Validation"
                    item["classification"] = "PROVISIONAL"
                elif item.get("rule_id") == "CE_REFERENCE_INTEGRITY_001":
                    if item.get("validation_outcome") in [None, "none"]:
                        item["validation_outcome"] = "provisional"
                        item["is_provisional"] = True
                        item["status"] = "Pending Validation"
                    item.setdefault("classification", item.get("validation_outcome", "provisional").upper())
                else:
                    item.setdefault("is_provisional", False)
                    item.setdefault("validation_outcome", "none")
            else:
                item.setdefault("is_provisional", False)
                item.setdefault("validation_outcome", "none")

        # Guard: Ordinary prose containing no credible citation or reference pattern
        # must never be emitted as a citation-related MISSING_REFERENCE_INFORMATION finding.
        from journal_engine.checkers.references import (
            is_plausible_reference_candidate,
            parse_numeric_citations,
            parse_citations,
        )

        def _is_credible_citation_or_reference_issue(it) -> bool:
            r_id = it.get("rule_id")
            if r_id not in ("MISSING_REFERENCE_INFORMATION", "CE_REFERENCE_INTEGRITY_001"):
                return True
            orig = (it.get("original") or "").strip()
            if not orig:
                return False
            # Numeric citations (e.g. [1])
            if parse_numeric_citations(orig) or bool(re.match(r'^\[\d+(?:[\s,\-–—]+\d+)*\]$', orig)):
                return True
            # Author-date citations (e.g. (Smith, 2020) or Smith (2020))
            if parse_citations(orig):
                return True
            # Bibliographic references
            if is_plausible_reference_candidate(orig):
                return True
            return False

        output = [it for it in output if _is_credible_citation_or_reference_issue(it)]

        # If a session exists, reconcile output with the session's citation validation state
        t_reconcile_start = time.perf_counter()
        if session_id:
            try:
                from api_app.models import AnalysisRecord
                sess_recs = AnalysisRecord.objects.filter(
                    document__document_id=session_id,
                    condition_id="REF_CITATION_EXTRACT",
                    status="completed"
                )
                matched_cits = set()
                matched_keys = set()
                needs_review_cits = {}
                for sr in sess_recs:
                    raw_text = (sr.result.get("raw") or "").strip()
                    p_idx = sr.result.get("global_para_index", sr.result.get("para_index", 0))
                    c_start = sr.result.get("char_start", 0)
                    key = (p_idx, raw_text, c_start)
                    if sr.validation_outcome == "matched":
                        matched_cits.add(raw_text)
                        matched_keys.add(key)
                    elif sr.validation_outcome in ("needs_review", "ambiguous"):
                        needs_review_cits[key] = sr.result.get("review_reason") or "Candidate reference match requires confirmation"
                        needs_review_cits[raw_text] = needs_review_cits[key]

                citation_rule_ids = {
                    "MISSING_REFERENCE_INFORMATION",
                    "CE_REFERENCE_INTEGRITY_001",
                    "JSD_REF_AUTHOR_DATE_APA7",
                    "REF_AUTHOR_DATE_APA7"
                }

                filtered_output = []
                present_keys = set()
                for it in output:
                    if it.get("rule_id") in citation_rule_ids:
                        it_orig = (it.get("original") or "").strip()
                        it_p_idx = it.get("global_para_index", it.get("para_index", 0))
                        it_start = it.get("char_start", 0)
                        it_key = (it_p_idx, it_orig, it_start)
                        if it_key in matched_keys or it_orig in matched_cits:
                            # Already matched in the document session: omit missing error card
                            continue
                        elif it_key in needs_review_cits or it_orig in needs_review_cits:
                            it["classification"] = "NEEDS_REVIEW"
                            it["validation_outcome"] = "needs_review"
                            it["status"] = "Needs Review"
                            it["severity"] = "Warning"
                            it["is_provisional"] = False
                            reason = needs_review_cits.get(it_key) or needs_review_cits.get(it_orig)
                            it["message"] = f"Citation '{it_orig}' requires review: {reason}."
                        present_keys.add(it_key)
                        present_keys.add((it_p_idx, it_orig))
                    filtered_output.append(it)
                output = filtered_output

                # If is_selection or is_batch: ensure active unresolved session citations and resolved citations are reported
                if (is_selection or is_batch) and ("references" in profile_data.get("checkers", [])):
                    g_idx_set = set(global_indices) if global_indices else None
                    for sr in sess_recs:
                        c_res = sr.result or {}
                        c_raw = (c_res.get("raw") or "").strip()
                        c_p_idx = c_res.get("global_para_index", c_res.get("para_index", 0))
                        c_start = c_res.get("char_start", 0)

                        if sr.validation_outcome == "matched":
                            # Report automatically resolved citation when matching reference exists
                            if (c_p_idx, c_raw, c_start) not in present_keys and (c_p_idx, c_raw) not in present_keys:
                                output.append({
                                    "rule_id": "REF_CITATION_RESOLVED",
                                    "category": "References",
                                    "severity": "Info",
                                    "message": f"Citation '{c_raw}' verified against reference list.",
                                    "original": c_raw,
                                    "corrected": c_res.get("corrected"),
                                    "status": "Resolved",
                                    "validation_outcome": "matched",
                                    "is_provisional": False,
                                    "classification": "MATCHED",
                                    "resolved_by": "reference_matched",
                                    "fix_id": sr.paragraph_id,
                                    "para_index": c_p_idx,
                                    "global_para_index": c_p_idx,
                                    "is_document_level": False,
                                    "char_start": c_start,
                                    "char_end": c_res.get("char_end", -1),
                                    "page_number": sr.page_number or 1,
                                    "analysis_scope": "selection" if is_selection else "batch",
                                    "doc_validation_status": "validated",
                                })
                                present_keys.add((c_p_idx, c_raw, c_start))
                            continue

                        if sr.validation_outcome in ("pending_document_validation", "needs_review", "ambiguous", "provisional", "unresolved"):
                            if is_batch and g_idx_set is not None and c_p_idx not in g_idx_set:
                                continue
                            if (c_p_idx, c_raw, c_start) in present_keys or (c_p_idx, c_raw) in present_keys:
                                continue
                            
                            outcome = sr.validation_outcome
                            is_prov = outcome in ("pending_document_validation", "provisional", "unresolved")
                            severity = "Info" if is_prov else "Warning"
                            msg = (
                                f"Citation '{c_raw}' detected. Reference matching requires full-document analysis."
                                if is_prov else
                                f"Citation '{c_raw}' requires review: {c_res.get('review_reason', 'Candidate reference match requires confirmation')}."
                            )
                            classification = c_res.get("classification") or ("PROVISIONAL" if is_prov else outcome.upper())
                            status_label = "Pending Validation" if is_prov else ("Needs Review" if outcome in ("needs_review", "ambiguous") else "Unresolved")
                            output.append({
                                "rule_id": "CE_REFERENCE_INTEGRITY_001" if ("jsd" in config_name.lower()) else "MISSING_REFERENCE_INFORMATION",
                                "category": "References",
                                "severity": severity,
                                "message": msg,
                                "original": c_raw,
                                "corrected": c_res.get("corrected"),
                                "status": status_label,
                                "fix_id": sr.paragraph_id,
                                "para_index": c_p_idx,
                                "global_para_index": c_p_idx,
                                "is_document_level": False,
                                "char_start": c_start,
                                "char_end": c_res.get("char_end", -1),
                                "validation_outcome": outcome,
                                "is_provisional": is_prov,
                                "classification": classification,
                                "page_number": sr.page_number or 1,
                                "analysis_scope": "selection" if is_selection else "batch",
                                "doc_validation_status": "pending",
                            })
                            present_keys.add((c_p_idx, c_raw, c_start))
            except Exception as e:
                logger.debug("Failed reconciling session citations in output: %s", e)
        if session_id:
            timings["session_reconciliation_ms"] = round((time.perf_counter() - t_reconcile_start) * 1000, 1)

        t_fmt_start = time.perf_counter()
        is_unisc_profile = (
            "unisc" in config_name.lower()
            or "risepoint" in config_name.lower()
            or (profile_data.get("publisher") or "").lower() == "unisc risepoint"
            or (profile_data.get("journal_name") or "").lower() == "unisc / risepoint"
            or (profile_data.get("document_type") or "").lower() == "courseware"
        )
        if is_unisc_profile:
            unisc_excluded_spacing_rules = {
                "SPACING_MULTIPLE",
                "MULTIPLE_SPACES",
                "LANG_GRAMMAR_CONSECUTIVE_SPACES",
                "LANG_GRAMMAR_WHITESPACE_RULE",
                "CONSECUTIVE_SPACES",
                "WHITESPACE_RULE",
            }
            output = [
                it for it in output
                if it.get("rule_id") not in unisc_excluded_spacing_rules
                and not any(it.get("rule_id", "").endswith(suff) for suff in ("_CONSECUTIVE_SPACES", "_WHITESPACE_RULE"))
            ]
        timings["output_formatting_ms"] = round((time.perf_counter() - t_fmt_start) * 1000, 1)

        # Bubble up Gemini summary if present in lang_substages
        if "gemini" in timings.get("lang_substages", {}):
            g_summary = timings["lang_substages"]["gemini"]
            timings["gemini_api_wait_ms"] = g_summary.get("total_api_wait_ms", 0.0)
            timings["gemini_sleep_ms"] = g_summary.get("total_sleep_ms", 0.0)
            timings["gemini_calls"] = g_summary.get("total_calls", 0)

        t_end = time.perf_counter()
        total_ms = round((t_end - t_start) * 1000, 1)
        timings["total_internal_ms"] = total_ms

        logger.info(
            "[REQ:%s] analyze_text finished: outcome=SUCCESS duration_ms=%.1f findings=%d stages=%s",
            request_id, total_ms, len(output), timings
        )

        resp = Response(output)
        resp["X-Request-ID"] = request_id
        resp["X-Stage-Timings"] = json.dumps(timings)
        server_timings = [f"{k};dur={v}" for k, v in timings.items() if isinstance(v, (int, float))]
        resp["Server-Timing"] = ", ".join(server_timings)
        return resp

    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t_start) * 1000, 1)
        req_id = request_id if "request_id" in locals() else "unknown"
        safe_err_msg = " ".join(str(exc).split())[:200]
        safe_err_msg = re.sub(r"(AIza[0-9A-Za-z-_]{35})", "[REDACTED_API_KEY]", safe_err_msg)
        safe_err_msg = re.sub(r"(Bearer\s+[A-Za-z0-9\-_\.]+)", "Bearer [REDACTED_TOKEN]", safe_err_msg)
        logger.error(
            "[REQ:%s] analyze_text failed: outcome=ERROR duration_ms=%.1f error=%s: %s",
            req_id, elapsed_ms, exc.__class__.__name__, safe_err_msg
        )
        return Response(
            {"error": str(exc), "traceback": traceback.format_exc()},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )


@api_view(["POST"])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def finalize_document(request):
    """
    Finalizes a document session.
    Verifies page completeness and bibliography detection independently,
    revalidates cross-page citations, and returns consolidated findings.
    """
    serializer = FinalizeSessionRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data
    session_id = data["session_id"]
    expected_total = data.get("expected_total_pages")
    config = data.get("config", "sage_india.json")

    try:
        from journal_engine.tracking.tracker import AnalysisTracker
        gemini_key = str(request.data.get("gemini_api_key", "") or getattr(settings, "GEMINI_API_KEY", "") or "")
        gemini_handler = None
        if gemini_key:
            from journal_engine.language.handlers import GeminiLLMHandler
            from journal_engine.core.rules_db import ProfileDB
            p_data = ProfileDB.load_profile(config)
            f_lang = _resolve_language(p_data.get("language_variant") or "uk")
            gemini_handler = GeminiLLMHandler(target_language=f_lang, api_key=gemini_key, document_id=session_id)
        result = AnalysisTracker.finalize_session(
            session_id=session_id,
            expected_total_pages=expected_total,
            config_name=config,
            gemini_handler=gemini_handler
        )
        return Response(result)
    except Exception as exc:
        return Response(
            {"error": str(exc), "traceback": traceback.format_exc()},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )


@api_view(["POST"])
@parser_classes([JSONParser, MultiPartParser, FormParser])
def audit_action(request):
    """Log a user audit action. Writes to /tmp (ephemeral on Vercel)."""
    serializer = AuditRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data
    try:
        # AuditLogger writes to a directory; on Vercel use /tmp
        log_dir = "/tmp/audit_logs" if os.name != "nt" else os.path.join(os.getcwd(), "audit_logs")
        logger = AuditLogger(log_dir=log_dir)
        logger.log_action(
            rule_id=data["rule_id"],
            action=data["action"],
            original=data["original"],
            suggested=data["suggested"],
            applied=data.get("applied", ""),
        )
        return Response({"status": "success"})
    except Exception as exc:
        # Audit failure is non-critical; log and continue
        return Response({"status": "logged_with_error", "error": str(exc)})


@api_view(["GET"])
def export_analysis_cache(request, document_id):
    """
    Exports the persistent analysis tracking state for a given document as structured JSON.
    """
    try:
        from journal_engine.tracking.tracker import AnalysisTracker
        data = AnalysisTracker.export_analysis_json(document_id)
        if "error" in data:
            return Response(data, status=status.HTTP_404_NOT_FOUND)
        return Response(data, status=status.HTTP_200_OK)
    except Exception as exc:
        return Response({"error": str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(["POST"])
@parser_classes([JSONParser])
def import_analysis_cache(request):
    """
    Imports structured analysis state JSON into the database.
    """
    try:
        from journal_engine.tracking.tracker import AnalysisTracker
        count = AnalysisTracker.import_analysis_json(request.data)
        return Response({"status": "success", "imported_records": count}, status=status.HTTP_200_OK)
    except Exception as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)

