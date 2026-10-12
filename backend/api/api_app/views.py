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
        from journal_engine.tracking.tracker import AnalysisTracker, compute_document_fingerprint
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
    dom.front_matter, meta_errors = meta_val.validate(dom.front_matter)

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

    # 7. Scientific
    sci_val = ScientificValidator()
    sci_errors = sci_val.validate(dom)

    # 8. References
    ref_val = ReferenceValidator()
    ref_errors = ref_val.validate(dom)

    # ── Build issues list ──────────────────────────────────────────────────────
    all_issues = []

    for e in meta_errors:
        if e == "MISSING_ABSTRACT":
            all_issues.append({"type": "metadata", "level": "error",
                "icon": "📋", "title": "Missing Abstract",
                "detail": "No abstract was found. Sage India requires an abstract of 150–250 words.",
                "rule": "META_ABSTRACT"})
        elif e == "MISSING_AFFILIATION":
            all_issues.append({"type": "metadata", "level": "error",
                "icon": "🏛️", "title": "Missing Author Affiliation",
                "detail": "Author affiliation details are absent from the manuscript.",
                "rule": "META_AFFILIATION"})
        elif e == "MISSING_KEYWORDS":
            all_issues.append({"type": "metadata", "level": "error",
                "icon": "🔑", "title": "Missing Keywords",
                "detail": "No keywords provided. Sage India requires 4–8 keywords.",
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
    # Track already-seen (rule_id, original) pairs so Orchestrator-sourced issues
    # do not duplicate what is already in all_results (RuleEngine + LanguageEngine).
    _seen_issue_keys: set = {
        (r.rule_id, r.original) for r in all_results
    }
    for iss in all_issues:
        _seen_issue_keys.add((iss["rule"], ""))
        if iss["rule"].startswith("META_"):
            _seen_issue_keys.add(("MISSING_" + iss["rule"][5:], ""))

    for wi in workflow_issues:
        _key = (wi.rule_id, wi.original)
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


# ── Views ──────────────────────────────────────────────────────────────────────

@api_view(["GET"])
def health(request):
    """Simple health check."""
    return Response({"status": "ok", "service": "Journal Automation Engine (Django)"})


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

        (dom, parser, lang_engine, rule_engine,
         all_results, all_issues, queries,
         consistency_report, doc_stats, compliance_score, workflow_issues) = _run_full_pipeline(
            tmp_path,
            data["target_language"],
            data["config"],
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

        (dom, parser, lang_engine, rule_engine,
         all_results, _, _, _, _, compliance_score, workflow_issues) = _run_full_pipeline(
            tmp_path,
            data["target_language"],
            data["config"],
            gemini_key,
        )


        # Mark each result as accepted/rejected per the client's selection
        for r in all_results:
            r.accepted = (r.fix_id in accepted_ids) if r.fix_id else False

        # Apply fixes to DOM
        lang_engine.apply_confirmed_language_fixes(dom, all_results)
        rule_engine.apply_confirmed_fixes(dom, all_results)

        # Apply structural/editorial transformations (casing, JSD tags, block quotes)
        profile_data = ProfileDB.load_profile(data["config"])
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
    Text-only analysis — maintains backward compatibility with the Word Add-in.
    Accepts: JSON { text, target_language, config }
    Returns: list of AnalysisResult objects
    """
    serializer = AnalyzeTextRequestSerializer(data=request.data)
    if not serializer.is_valid():
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    data = serializer.validated_data
    config_name = data["config"]
    config_path = os.path.join(settings.CONFIGS_DIR, config_name)
    lang_config_dir = settings.LANG_CONFIG_DIR

    try:
        profile_data = ProfileDB.load_profile(config_name)
        profile_lang = profile_data.get("language_variant")
        if profile_lang:
            lang = _resolve_language(profile_lang)
        else:
            lang = _resolve_language(data["target_language"])
        gemini_key = data.get("gemini_api_key", "") or settings.GEMINI_API_KEY
        
        session_id = (data.get("session_id") or "").strip()
        batch_id = data.get("batch_id") or ""
        page_number = data.get("page_number", 1)
        page_start = data.get("page_start") or page_number
        page_end = data.get("page_end") or page_start
        total_pages_expected = data.get("total_pages_expected")
        empty_pages = data.get("empty_pages", [])

        # Track persistent analysis for plain text / selected text
        doc_id = None
        try:
            from journal_engine.tracking.tracker import AnalysisTracker, compute_document_fingerprint
            if session_id:
                doc_id = session_id
                AnalysisTracker.get_or_create_session(
                    session_id=session_id,
                    total_pages_expected=total_pages_expected,
                    metadata={"config": config_name, "target_language": lang}
                )
            else:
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

        lang_engine = LanguageEngine(
            lang,
            lang_config_dir,
            gemini_key or None,
            profile=profile_data,
            document_id=doc_id,
        )
        rule_engine = RuleEngine(config_path)

        paragraphs = re.split(r"\r\n|\r|\n", data["text"])
        dom = DocumentDOM()

        for i, p_text in enumerate(paragraphs):
            run = Run(text=p_text)
            dom.raw_paragraphs.append(Paragraph(
                id=f"p_{i}",
                text=p_text,
                runs=[run],
                source="body",
                docx_para_index=i,
                style_name="Normal",
            ))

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
                    target_language=lang
                )
            except Exception as e:
                logger.debug("Failed in record_batch: %s", e)

        # Classify the plain text (best effort)
        classifier = StructureClassifier()
        dom = classifier.classify(dom)
        
        # Populate Metadata
        meta_val = MetadataValidator()
        dom.front_matter, _ = meta_val.validate(dom.front_matter)

        is_selection = data.get("is_selection", False)
        full_text = (data.get("full_text") or "").strip()
        doc_metadata_rules = {"MISSING_AFFILIATION", "MISSING_ABSTRACT", "MISSING_KEYWORDS"}

        doc_dom = None
        if is_selection and full_text:
            full_paragraphs = re.split(r"\r\n|\r|\n", full_text)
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

        _, lang_results, _ = lang_engine.process_document(dom, dry_run=True)
        rule_results = rule_engine.validate_document(dom, dry_run=True, target_language=lang)
        all_results = rule_results + lang_results
        all_results = deduplicate_issues(all_results)

        output = []
        for r in all_results:
            if r.status != "Pass":
                is_doc_lvl = getattr(r, "is_document_level", False) or (r.para_index < 0)
                output.append({
                    "rule_id":    r.rule_id,
                    "category":   r.category or "General",
                    "severity":   r.severity or "Warning",
                    "message":    r.message,
                    "original":   r.original,
                    "corrected":  r.corrected,
                    "status":     r.status,
                    "fix_id":     r.fix_id,
                    "para_index": -1 if is_doc_lvl else r.para_index,
                    "is_document_level": is_doc_lvl,
                    "char_start": getattr(r, "char_start", -1),
                    "char_end":   getattr(r, "char_end", -1),
                    "nav_context": getattr(r, "nav_context", ""),
                    "nav_offset":  getattr(r, "nav_offset", -1),
                })
                
        # Run EditorialOrchestrator to get Author Queries and Checker Issues.
        # Exclude copy_editing from the orchestrator: RuleEngine results are already
        # in all_results above and CopyEditingChecker would duplicate them.
        # If is_selection is True, exclude front_matter from selection analysis:
        # metadata checks must evaluate against the entire document (doc_dom), never a paragraph snippet.
        orch_profile_text = {**profile_data}
        checkers_to_skip = {"copy_editing"}
        if is_selection:
            checkers_to_skip.add("front_matter")
        active_checkers = orch_profile_text.get("checkers", ["front_matter", "headings", "tables_figures", "copy_editing"])
        orch_profile_text["checkers"] = [
            c for c in active_checkers if c not in checkers_to_skip
        ]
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

        # Dedup: track (rule_id, original) keys already present in output
        # so orchestrator issues don't repeat what RuleEngine+LanguageEngine already reported.
        _seen_output_keys: set = {
            (item["rule_id"], item.get("original", "")) for item in output
        }
        seen_doc_rules = set()

        for wi in workflow_issues:
            if wi.status == "Pass":
                continue
            # If is_selection and no full_text, skip document-level metadata issues to prevent false positives
            if is_selection and not full_text and wi.rule_id in doc_metadata_rules:
                continue
            # Deduplicate document-level metadata issues: display only once
            if wi.rule_id in doc_metadata_rules:
                if wi.rule_id in seen_doc_rules:
                    continue
                seen_doc_rules.add(wi.rule_id)

            _key = (wi.rule_id, wi.original)
            if _key in _seen_output_keys:
                continue
            _seen_output_keys.add(_key)

            is_doc_level = (wi.para_index < 0) or getattr(wi, "is_document_level", False) or (wi.rule_id in doc_metadata_rules)
            output.append({
                "rule_id": wi.rule_id,
                "category": wi.category,
                "severity": wi.severity,
                "message": wi.message,
                "original": wi.original,
                "corrected": wi.corrected,
                "status": wi.status,
                "fix_id": wi.issue_id,
                "para_index": -1 if is_doc_level else wi.para_index,
                "is_document_level": is_doc_level,
                "char_start": getattr(wi, "char_start", -1),
                "char_end":   getattr(wi, "char_end", -1),
                "validation_outcome": getattr(wi, "validation_outcome", "none"),
                "is_provisional": getattr(wi, "is_provisional", False),
                "classification": getattr(wi, "validation_outcome", "none").upper() if getattr(wi, "validation_outcome", "none") != "none" else "NONE",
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

            output.append({
                "rule_id": "AUTHOR_QUERY",
                "category": wq.category,
                "severity": "Info",
                "message": wq.text,
                "original": "",
                "corrected": "",
                "status": "Unresolved",
                "fix_id": wq.query_id,
                "para_index": -1 if is_doc_level else wq.para_index,
                "is_document_level": is_doc_level,
                "char_start": getattr(wq, "char_start", -1),
                "char_end":   getattr(wq, "char_end", -1),
            })

        # Attach accurate page locations and provisional flags to output
        p_count = max(1, len(dom.raw_paragraphs))
        span = max(1, page_end - page_start + 1)
        for item in output:
            p_idx = item.get("para_index", 0)
            if p_idx >= 0:
                item["page_number"] = page_start + min(span - 1, int(p_idx * span / p_count))
            else:
                item["page_number"] = page_start

            if session_id:
                if item.get("rule_id") == "MISSING_REFERENCE_INFORMATION":
                    item["is_provisional"] = True
                    item["validation_outcome"] = "provisional"
                    item["classification"] = "PROVISIONAL"
                elif item.get("rule_id") == "CE_REFERENCE_INTEGRITY_001":
                    if item.get("validation_outcome") in [None, "none"]:
                        item["validation_outcome"] = "provisional"
                        item["is_provisional"] = True
                    item.setdefault("classification", item.get("validation_outcome", "provisional").upper())
                else:
                    item.setdefault("is_provisional", False)
                    item.setdefault("validation_outcome", "none")
            else:
                item.setdefault("is_provisional", False)
                item.setdefault("validation_outcome", "none")

        return Response(output)

    except Exception as exc:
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
        result = AnalysisTracker.finalize_session(
            session_id=session_id,
            expected_total_pages=expected_total,
            config_name=config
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

