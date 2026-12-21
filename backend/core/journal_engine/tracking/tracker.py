import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional, Tuple, Set
from journal_engine.gemini_config import get_gemini_model

logger = logging.getLogger(__name__)


def compute_content_hash(text: str) -> str:
    """
    Computes a deterministic SHA-256 hash of normalized text.
    Whitespace is normalized so trivial whitespace differences don't cause cache misses.
    """
    normalized = " ".join(text.strip().split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def compute_document_fingerprint(content_bytes_or_str: Any) -> str:
    """
    Computes a deterministic fingerprint for an entire document.
    """
    if isinstance(content_bytes_or_str, str):
        data = content_bytes_or_str.encode("utf-8")
    elif isinstance(content_bytes_or_str, (bytes, bytearray)):
        data = bytes(content_bytes_or_str)
    else:
        data = str(content_bytes_or_str).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


class AnalysisTracker:
    """
    Manages persistent analysis tracking, cached result lookup, and JSON export/import.
    Works seamlessly with Django models (AnalysisDocument, AnalysisRecord) and
    falls back gracefully if running in a standalone script without DB setup.
    """

    @classmethod
    def get_or_create_document(
        cls,
        document_id: str,
        file_fingerprint: str,
        title: str = "",
        metadata: Optional[Dict[str, Any]] = None
    ):
        """
        Retrieves or initializes an AnalysisDocument record in the database.
        """
        try:
            from api_app.models import AnalysisDocument
            doc, created = AnalysisDocument.objects.get_or_create(
                document_id=document_id,
                defaults={
                    "file_fingerprint": file_fingerprint,
                    "title": title,
                    "metadata": metadata or {},
                }
            )
            if not created and doc.file_fingerprint != file_fingerprint:
                doc.file_fingerprint = file_fingerprint
                if metadata:
                    doc.metadata = {**doc.metadata, **metadata}
                doc.save(update_fields=["file_fingerprint", "metadata", "updated_at"])
            return doc
        except Exception as e:
            logger.debug("Database not available for get_or_create_document: %s", e)
            return None

    @classmethod
    def lookup_cached_records(
        cls,
        document_id: str,
        items: List[Dict[str, Any]],
        condition_id: str,
        condition_version: str,
        scope: str = "paragraph",
        dependency_hash: str = ""
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """
        Checks cache for each item in `items`.
        Each item is expected to have: 'id' (paragraph/item ID) and 'text'.

        Returns:
            cached_map: {item_id: [RuleResult dicts]} for items with valid completed cache
            missing_items: list of items that have no valid cache (or are outdated) and must be analyzed
        """
        cached_map: Dict[str, Any] = {}
        missing_items: List[Dict[str, Any]] = []

        try:
            from api_app.models import AnalysisDocument, AnalysisRecord
            doc = AnalysisDocument.objects.filter(document_id=document_id).first()
            if not doc:
                return {}, items

            # Query all completed records for this document & condition
            records = AnalysisRecord.objects.filter(
                document=doc,
                condition_id=condition_id,
                condition_version=condition_version,
                scope=scope,
                status="completed"
            )
            if dependency_hash:
                records = records.filter(dependency_hash=dependency_hash)

            record_map = {r.paragraph_id: r for r in records}

            for item in items:
                item_id = str(item.get("id", ""))
                item_text = item.get("text", "")
                c_hash = compute_content_hash(item_text)

                cached_record = record_map.get(item_id)
                if cached_record and cached_record.content_hash == c_hash:
                    # Valid cache hit
                    cached_map[item_id] = cached_record.result.get("rule_results", [])
                else:
                    missing_items.append(item)

        except Exception as e:
            logger.warning("Error in lookup_cached_records: %s", e)
            return {}, items

        return cached_map, missing_items

    @classmethod
    def record_completed_batch(
        cls,
        document_id: str,
        batch_items: List[Dict[str, Any]],
        results_by_id: Dict[str, List[Dict[str, Any]]],
        condition_id: str,
        condition_version: str,
        model_name: Optional[str] = None,
        scope: str = "paragraph",
        dependency_hash: str = ""
    ):
        """
        Persists completed analysis records immediately for a batch of items.
        """
        try:
            from django.db import transaction
            from api_app.models import AnalysisDocument, AnalysisRecord
            from journal_engine.gemini_config import get_gemini_model

            doc = AnalysisDocument.objects.filter(document_id=document_id).first()
            if not doc:
                return

            effective_model = (model_name or "").strip() or get_gemini_model()

            with transaction.atomic():  # type: ignore
                for item in batch_items:
                    item_id = str(item.get("id", ""))
                    item_text = item.get("text", "")
                    c_hash = compute_content_hash(item_text)
                    item_results = results_by_id.get(item_id, [])

                    AnalysisRecord.objects.update_or_create(
                        document=doc,
                        paragraph_id=item_id,
                        condition_id=condition_id,
                        condition_version=condition_version,
                        content_hash=c_hash,
                        defaults={
                            "scope": scope,
                            "dependency_hash": dependency_hash,
                            "status": "completed",
                            "result": {"rule_results": item_results},
                            "model_name": effective_model,
                            "error_info": "",
                        }
                    )
        except Exception as e:
            logger.error("Failed to persist analysis batch for doc %s: %s", document_id, e)

    @classmethod
    def record_failure(
        cls,
        document_id: str,
        item_id: str,
        item_text: str,
        condition_id: str,
        condition_version: str,
        error_msg: str,
        model_name: Optional[str] = None,
        scope: str = "paragraph"
    ):
        """
        Records a failed attempt for retry tracking.
        """
        try:
            from api_app.models import AnalysisDocument, AnalysisRecord
            from journal_engine.gemini_config import get_gemini_model

            doc = AnalysisDocument.objects.filter(document_id=document_id).first()
            if not doc:
                return

            effective_model = (model_name or "").strip() or get_gemini_model()
            c_hash = compute_content_hash(item_text)
            rec, _ = AnalysisRecord.objects.get_or_create(
                document=doc,
                paragraph_id=item_id,
                condition_id=condition_id,
                condition_version=condition_version,
                content_hash=c_hash,
                defaults={"scope": scope, "model_name": effective_model}
            )
            rec.status = "failed"
            rec.error_info = error_msg
            rec.retry_count += 1
            rec.model_name = effective_model
            rec.save(update_fields=["status", "error_info", "retry_count", "checked_at", "model_name"])
        except Exception as e:
            logger.error("Failed to record failure for item %s: %s", item_id, e)

    @classmethod
    def export_analysis_json(cls, document_id: str) -> Dict[str, Any]:
        """
        Exports structured JSON representation of the analysis state.
        Complies with the versioned analysis state specification.
        """
        from api_app.models import AnalysisDocument, AnalysisRecord

        doc = AnalysisDocument.objects.filter(document_id=document_id).first()
        if not doc:
            return {"error": f"Document {document_id} not found", "analysis_records": []}

        records_data = []
        for r in doc.records.all():
            records_data.append({
                "paragraph_id": r.paragraph_id,
                "content_hash": r.content_hash,
                "condition_id": r.condition_id,
                "condition_version": r.condition_version,
                "scope": r.scope,
                "dependency_hash": r.dependency_hash,
                "status": r.status,
                "result": r.result,
                "model": r.model_name,
                "error_info": r.error_info,
                "retry_count": r.retry_count,
                "checked_at": r.checked_at.isoformat() if r.checked_at else None
            })

        return {
            "schema_version": "1.0",
            "document_id": doc.document_id,
            "document_version": doc.file_fingerprint,
            "title": doc.title,
            "total_records": len(records_data),
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "analysis_records": records_data
        }

    @classmethod
    def import_analysis_json(cls, data: Dict[str, Any]) -> int:
        """
        Imports structured JSON representation into the database.
        Returns the number of imported/updated records.
        """
        from django.db import transaction
        from api_app.models import AnalysisDocument, AnalysisRecord

        doc_id = data.get("document_id")
        doc_ver = data.get("document_version", "")
        title = data.get("title", "")
        records = data.get("analysis_records", [])

        if not doc_id:
            raise ValueError("document_id is required for import")

        doc = cls.get_or_create_document(doc_id, doc_ver, title=title)
        count = 0

        with transaction.atomic():  # type: ignore
            for r in records:
                p_id = r.get("paragraph_id", "")
                c_id = r.get("condition_id", "")
                c_ver = r.get("condition_version", "1.0")
                c_hash = r.get("content_hash", "")
                if not (c_id and c_hash):
                    continue

                AnalysisRecord.objects.update_or_create(
                    document=doc,
                    paragraph_id=p_id,
                    condition_id=c_id,
                    condition_version=c_ver,
                    content_hash=c_hash,
                    defaults={
                        "scope": r.get("scope", "paragraph"),
                        "dependency_hash": r.get("dependency_hash", ""),
                        "status": r.get("status", "completed"),
                        "result": r.get("result", {}),
                        "model_name": r.get("model") or get_gemini_model(),
                        "error_info": r.get("error_info", ""),
                        "retry_count": r.get("retry_count", 0),
                    }
                )
                count += 1

        return count

    @classmethod
    def invalidate_condition(cls, document_id: str, condition_id: str):
        """
        Invalidates all records for a specific condition on a document.
        """
        try:
            from api_app.models import AnalysisDocument, AnalysisRecord
            doc = AnalysisDocument.objects.filter(document_id=document_id).first()
            if doc:
                doc.records.filter(condition_id=condition_id).delete()
        except Exception as e:
            logger.error("Failed to invalidate condition %s: %s", condition_id, e)

    @classmethod
    def get_or_create_session(
        cls,
        session_id: str,
        title: str = "",
        total_pages_expected: Optional[int] = None,
        metadata: Optional[Dict[str, Any]] = None
    ):
        """
        Retrieves or initializes a document session record.
        Maintains document revision and lifecycle status.
        """
        try:
            from django.utils import timezone
            from datetime import timedelta
            from api_app.models import AnalysisDocument

            ttl_expires = timezone.now() + timedelta(days=7)
            doc, created = AnalysisDocument.objects.get_or_create(
                document_id=session_id,
                defaults={
                    "file_fingerprint": compute_document_fingerprint(session_id),
                    "title": title or f"Session {session_id[:8]}",
                    "status": "open",
                    "total_pages_expected": total_pages_expected,
                    "page_tracking": {
                        "received_pages": [],
                        "empty_pages": [],
                        "processed_batches": []
                    },
                    "expires_at": ttl_expires,
                    "metadata": metadata or {},
                }
            )

            # If document was finalized and new work arrives, re-open and bump revision
            update_fields = []
            if not created and doc.status == "finalized":
                doc.status = "open"
                doc.revision += 1
                update_fields.extend(["status", "revision"])
                # Invalidate existing document-level validation results
                from api_app.models import AnalysisRecord
                AnalysisRecord.objects.filter(document=doc, scope="document").update(status="invalidated")

            if total_pages_expected and doc.total_pages_expected != total_pages_expected:
                doc.total_pages_expected = total_pages_expected
                update_fields.append("total_pages_expected")

            if not doc.expires_at or doc.expires_at < timezone.now():
                doc.expires_at = ttl_expires
                update_fields.append("expires_at")

            if update_fields:
                doc.save(update_fields=list(set(update_fields)))

            return doc
        except Exception as e:
            logger.error("Failed in get_or_create_session for %s: %s", session_id, e)
            return None

    @classmethod
    def record_batch(
        cls,
        session_id: str,
        paragraphs: List[Any],
        page_start: int,
        page_end: int,
        batch_id: str = "",
        empty_pages: Optional[List[int]] = None,
        config_name: str = "sage_india.json",
        target_language: str = "uk",
        is_selection: bool = False,
        gemini_handler: Optional[Any] = None,
        global_indices: Optional[List[int]] = None
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Persists a batch of paragraphs covering page_start to page_end.
        Stores source text, extracts citations & references, updates page ledger,
        and invalidates dependent document-level findings if content changed.
        """
        from django.db import transaction
        from api_app.models import AnalysisDocument, AnalysisRecord
        from journal_engine.checkers.references import (
            parse_numeric_citations,
            parse_numeric_reference,
            parse_citations,
            parse_reference,
        )

        doc = cls.get_or_create_session(session_id)
        if not doc or doc.status == "expired":
            return [], {}

        empty_pages = empty_pages or []
        batch_pages = list(range(page_start, page_end + 1))
        content_changed = False
        batch_issues = []

        with transaction.atomic():  # type: ignore
            # Acquire row lock to ensure concurrency safety on ledger and revision state
            doc = AnalysisDocument.objects.select_for_update().get(document_id=session_id)

            # Update page tracking ledger on AnalysisDocument
            pt = dict(doc.page_tracking or {})
            rcv = set(pt.get("received_pages", []))
            rcv.update(batch_pages)
            emp = set(pt.get("empty_pages", []))
            emp.update(empty_pages)
            p_batches = set(pt.get("processed_batches", []))
            if batch_id:
                p_batches.add(batch_id)

            pt["received_pages"] = sorted(list(rcv))
            pt["empty_pages"] = sorted(list(emp))
            pt["processed_batches"] = sorted(list(p_batches))
            doc.page_tracking = pt
            doc.save(update_fields=["page_tracking", "updated_at"])

            # Persist config_name in metadata if provided
            if config_name:
                meta = dict(doc.metadata or {})
                if meta.get("config") != config_name:
                    meta["config"] = config_name
                    doc.metadata = meta
                    doc.save(update_fields=["metadata", "updated_at"])

            from journal_engine.core.rules_db import ProfileDB
            profile = ProfileDB.load_profile(config_name or (doc.metadata and doc.metadata.get("config")) or "sage_india.json")
            active_checkers = profile.get("checkers", [])
            has_references_checker = "references" in active_checkers

            is_jsd = (
                config_name in ["jsd.json", "jsd"]
                or (doc.metadata and doc.metadata.get("config") in ["jsd.json", "jsd"])
                or (profile.get("publisher") == "JSD Journal")
                or (profile.get("journal_id") == "jsd")
                or (profile.get("tagging_standard") == "JSD_MANUAL_TAGGING_LIST")
            )

            has_global_early = bool(global_indices and len(global_indices) > 0)
            # Detect whether we are in a References section
            in_references_section = False

            # A References list can run over into the next batch, which then has no heading of
            # its own. Carry the state over from the paragraph just before this batch.
            if has_global_early and not is_selection:
                try:
                    first_loc = min(global_indices)
                    prev = None
                    for prev_rec in AnalysisRecord.objects.filter(
                            document=doc, condition_id="SOURCE_TEXT", status="completed").order_by("checked_at"):
                        pr = prev_rec.result or {}
                        g = pr.get("global_para_index")
                        if isinstance(g, int) and g < first_loc and (prev is None or g >= prev[0]):
                            prev = (g, bool(pr.get("is_reference")))
                    if prev is not None:
                        in_references_section = prev[1]
                except Exception as carry_err:
                    logger.debug("Reference-section carry-over failed: %s", carry_err)

            # Assign pages evenly or using paragraph page_number if provided
            total_p = len(paragraphs)
            pages_span = max(1, page_end - page_start + 1)

            # Track occurrence count for duplicate paragraphs on the same page
            page_hash_counts: Dict[Tuple[int, str], int] = {}

            # Collect active IDs generated in this batch for the page range
            active_p_ids: Set[str] = set()
            active_citation_p_ids: Set[str] = set()
            active_bib_p_ids: Set[str] = set()

            # Determine stable document paragraph location availability
            has_global = bool(global_indices and len(global_indices) > 0)

            for idx, p in enumerate(paragraphs):
                p_text = getattr(p, "text", "")
                c_hash = compute_content_hash(p_text)

                p_loc = getattr(p, "docx_para_index", None)
                if p_loc is None:
                    p_loc = global_indices[idx] if (global_indices and idx < len(global_indices)) else idx

                # Calculate assigned page number
                p_page = page_start + min(pages_span - 1, int(idx * pages_span / max(1, total_p)))
                
                # Robust paragraph identity:
                # In selection mode with global indices, bind identity to stable document paragraph location + hash.
                # In selection mode without global indices, bind identity to page number + local location + hash.
                # In full document mode, bind to page number, occurrence, and hash.
                if is_selection or has_global:
                    if has_global:
                        p_id = f"p_loc{p_loc}_{c_hash[:12]}"
                    else:
                        p_id = f"p_pg{p_page}_loc{p_loc}_{c_hash[:12]}"
                else:
                    hash_key = (p_page, c_hash)
                    page_hash_counts[hash_key] = page_hash_counts.get(hash_key, 0) + 1
                    occ_num = page_hash_counts[hash_key]
                    p_id = f"p_pg{p_page}_occ{occ_num}_{c_hash[:12]}"
                active_p_ids.add(p_id)

                p_style = getattr(p, "style_name", "Normal")

                # Section detection for references & boundary exit
                clean_lower = p_text.strip().lower()
                is_ref_heading = (
                    clean_lower in ["references", "bibliography", "works cited", "literature cited", "references and notes", "reference list"]
                    or (
                        bool(re.match(r'^(?:\d+[\.\)]\s*|(?:module|chapter|unit|section)\s+\d+[\.:\s\-]+)?(?:references|bibliography|works cited|literature cited|reference list)(?:\s+and\s+notes)?\s*$', clean_lower))
                        and ":" not in clean_lower.split("references")[0].split("bibliography")[0].split("works cited")[0]
                    )
                    or ("reference" in p_style.lower() and len(clean_lower) < 40 and not any(c in clean_lower for c in ["[", "(", ":", ";", "."]))
                )
                if is_ref_heading:
                    in_references_section = True
                elif in_references_section:
                    # Check if section ends: Appendix, Annex, Acknowledgements, About the Authors, Footnotes, Endnotes
                    is_exit_heading = (
                        bool(re.match(r'^(?:\d+[\.\)]\s*|(?:module|chapter|unit|section)\s+\d+[\.:\s\-]+)?(?:appendix(?:\s+[a-z0-9]+)?|annex(?:\s+[a-z0-9]+)?|acknowledgements?|about the author(?:s)?|notes?|supplementary(?:\s+material)?)\b', clean_lower))
                        or (any(h in p_style.lower() for h in ["heading 1", "heading 2", "heading 3", "h1", "h2", "h3", "appendix"]) and "reference" not in p_style.lower() and "reference" not in clean_lower)
                    )
                    if is_exit_heading and len(clean_lower) < 80:
                        in_references_section = False

                # Check if paragraph record already exists with this hash
                existing_rec = AnalysisRecord.objects.filter(
                    document=doc,
                    paragraph_id=p_id,
                    condition_id="SOURCE_TEXT",
                    condition_version="1.0"
                ).first()

                if existing_rec and existing_rec.content_hash == c_hash and existing_rec.status == "completed":
                    # Idempotent re-submission: touch batch_id if changed
                    if existing_rec.batch_id != batch_id:
                        existing_rec.batch_id = batch_id
                        existing_rec.save(update_fields=["batch_id", "checked_at"])
                else:
                    content_changed = True
                    # Record / update SOURCE_TEXT
                    AnalysisRecord.objects.update_or_create(
                        document=doc,
                        paragraph_id=p_id,
                        condition_id="SOURCE_TEXT",
                        condition_version="1.0",
                        defaults={
                            "content_hash": c_hash,
                            "scope": "paragraph",
                            "status": "completed",
                            "page_number": p_page,
                            "batch_id": batch_id,
                            "revision": doc.revision,
                            "result": {
                                "text": p_text,
                                "style": p_style,
                                "para_index": p_loc,
                                "global_para_index": p_loc,
                                "page_number": p_page,
                                "is_reference": in_references_section
                            }
                        }
                    )

                # Extract citations if not inside references section and references checker is active
                if not in_references_section and has_references_checker:
                    if is_jsd:
                        from journal_engine.checkers.jsd_references import parse_jsd_citations, RULE_ID_JSD_REF
                        jsd_cits = parse_jsd_citations(p_text, page_number=p_page, para_index=p_loc)
                        for c_idx, cit in enumerate(jsd_cits):
                            c_type = cit.get("type", "author_year")
                            c_raw = cit.get("raw", "")
                            c_start = cit.get("start", 0)
                            c_end = cit.get("end", 0)
                            c_p_id = f"{p_id}_jsd_{c_type}_{c_idx}_{c_start}"
                            active_citation_p_ids.add(c_p_id)

                            outcome = "pending_document_validation" if is_selection else "provisional"
                            is_provisional = True
                            severity = "Info" if is_selection else "Warning"
                            classification = "PENDING_DOCUMENT_VALIDATION" if is_selection else "PROVISIONAL"
                            msg = (
                                f"Citation '{c_raw}' detected. Reference matching requires full-document analysis."
                                if is_selection else
                                f"JSD Citation Provisional: Citation '{c_raw}' on page {p_page} awaits document-wide reference validation."
                            )
                            corrected = None

                            if c_type == "numeric_discrepancy":
                                outcome = "discrepancy"
                                is_provisional = False
                                classification = "DISCREPANCY"
                                msg = f"JSD Style Requirement (APA 7): In-text citations must follow Author-Date format, not bracketed numeric citations like '{c_raw}'."
                            elif cit.get("form") == "parenthetical" and cit.get("uses_spelled_and"):
                                outcome = "discrepancy"
                                is_provisional = False
                                classification = "DISCREPANCY"
                                msg = f"JSD Style Requirement (APA 7): In parenthetical citations, use an ampersand ('&') instead of 'and' between author names."
                                corrected = c_raw.replace(" and ", " & ")
                            elif cit.get("form") == "narrative" and cit.get("uses_ampersand_in_narrative"):
                                outcome = "discrepancy"
                                is_provisional = False
                                classification = "DISCREPANCY"
                                msg = f"JSD Style Requirement (APA 7): In narrative citations, spell out 'and' instead of using an ampersand ('&') between author names."
                                corrected = c_raw.replace("&", "and")

                            cit["para_index"] = p_loc
                            cit["global_para_index"] = p_loc
                            cit["char_start"] = c_start
                            cit["char_end"] = c_end
                            cit["citation_id"] = c_p_id
                            cit["validation_status"] = outcome
                            cit["classification"] = classification

                            AnalysisRecord.objects.update_or_create(
                                document=doc,
                                paragraph_id=c_p_id,
                                condition_id="REF_CITATION_EXTRACT",
                                condition_version="1.0",
                                defaults={
                                    "content_hash": c_hash,
                                    "scope": "paragraph",
                                    "status": "completed",
                                    "validation_outcome": outcome,
                                    "page_number": p_page,
                                    "batch_id": batch_id,
                                    "revision": doc.revision,
                                    "result": cit,
                                }
                            )
                            batch_issues.append({
                                "rule_id": RULE_ID_JSD_REF,
                                "category": "References",
                                "severity": severity,
                                "classification": classification,
                                "validation_outcome": outcome,
                                "is_provisional": is_provisional,
                                "confidence": 0.95 if is_provisional else 1.0,
                                "page_number": p_page,
                                "para_index": p_loc,
                                "global_para_index": p_loc,
                                "char_start": c_start,
                                "char_end": c_end,
                                "citation_id": c_p_id,
                                "original": c_raw,
                                "corrected": corrected,
                                "message": msg,
                                "jsd_requirement": "APA 7th Edition Author-Date format",
                            })
                    else:
                        # 1. Numeric citations
                        n_cits = parse_numeric_citations(p_text)
                        for c_idx, nc in enumerate(n_cits):
                            nc_p_id = f"{p_id}_nc_{nc['start']}_{c_idx}"
                            active_citation_p_ids.add(nc_p_id)
                            outcome = "pending_document_validation" if is_selection else "provisional"
                            severity = "Info" if is_selection else "Warning"
                            classification = "PENDING_DOCUMENT_VALIDATION" if is_selection else "PROVISIONAL"
                            msg = (
                                f"Citation '{nc['raw']}' detected. Reference matching requires full-document analysis."
                                if is_selection else
                                f"Citation '{nc['raw']}' awaits document-wide reference validation."
                            )
                            AnalysisRecord.objects.update_or_create(
                                document=doc,
                                paragraph_id=nc_p_id,
                                condition_id="REF_CITATION_EXTRACT",
                                condition_version="1.0",
                                defaults={
                                    "content_hash": c_hash,
                                    "scope": "paragraph",
                                    "status": "completed",
                                    "validation_outcome": outcome,
                                    "page_number": p_page,
                                    "batch_id": batch_id,
                                    "revision": doc.revision,
                                    "result": {
                                        "type": "numeric",
                                        "keys": nc["keys"],
                                        "raw": nc["raw"],
                                        "para_index": p_loc,
                                        "global_para_index": p_loc,
                                        "page_number": p_page,
                                        "char_start": nc["start"],
                                        "char_end": nc["end"],
                                        "citation_id": nc_p_id,
                                        "validation_status": outcome,
                                        "classification": classification,
                                    }
                                }
                            )
                            batch_issues.append({
                                "rule_id": "MISSING_REFERENCE_INFORMATION",
                                "category": "References",
                                "severity": severity,
                                "classification": classification,
                                "message": msg,
                                "original": nc["raw"],
                                "page_number": p_page,
                                "para_index": p_loc,
                                "global_para_index": p_loc,
                                "char_start": nc["start"],
                                "char_end": nc["end"],
                                "citation_id": nc_p_id,
                                "validation_outcome": outcome,
                                "is_provisional": True
                            })

                        # 2. Author-date citations
                        ay_cits = parse_citations(p_text)
                        for c_idx, (auth, yr, full_cit) in enumerate(ay_cits):
                            ay_p_id = f"{p_id}_ay_{auth}_{yr}_{c_idx}"
                            active_citation_p_ids.add(ay_p_id)
                            outcome = "pending_document_validation" if is_selection else "provisional"
                            severity = "Info" if is_selection else "Warning"
                            classification = "PENDING_DOCUMENT_VALIDATION" if is_selection else "PROVISIONAL"
                            msg = (
                                f"Citation '{full_cit}' detected. Reference matching requires full-document analysis."
                                if is_selection else
                                f"Citation '{full_cit}' awaits document-wide reference validation."
                            )
                            AnalysisRecord.objects.update_or_create(
                                document=doc,
                                paragraph_id=ay_p_id,
                                condition_id="REF_CITATION_EXTRACT",
                                condition_version="1.0",
                                defaults={
                                    "content_hash": c_hash,
                                    "scope": "paragraph",
                                    "status": "completed",
                                    "validation_outcome": outcome,
                                    "page_number": p_page,
                                    "batch_id": batch_id,
                                    "revision": doc.revision,
                                    "result": {
                                        "type": "author_year",
                                        "author": auth,
                                        "year": yr,
                                        "raw": full_cit,
                                        "para_index": p_loc,
                                        "global_para_index": p_loc,
                                        "page_number": p_page,
                                        "char_start": 0,
                                        "char_end": len(full_cit),
                                        "citation_id": ay_p_id,
                                        "validation_status": outcome,
                                        "classification": classification,
                                    }
                                }
                            )
                            batch_issues.append({
                                "rule_id": "MISSING_REFERENCE_INFORMATION",
                                "category": "References",
                                "severity": severity,
                                "classification": classification,
                                "message": msg,
                                "original": full_cit,
                                "page_number": p_page,
                                "para_index": p_loc,
                                "global_para_index": p_loc,
                                "char_start": 0,
                                "char_end": len(full_cit),
                                "citation_id": ay_p_id,
                                "validation_outcome": outcome,
                                "is_provisional": True
                            })
                elif in_references_section and has_references_checker:
                    # Inside references section: Extract bibliography entry
                    if is_jsd:
                        from journal_engine.checkers.jsd_references import parse_jsd_reference_entry, RULE_ID_JSD_REF
                        ref_entry = parse_jsd_reference_entry(p_text, idx=p_loc)
                        jsd_bib_id = f"{p_id}_jsd_bib_{p_loc}"
                        active_bib_p_ids.add(jsd_bib_id)
                        AnalysisRecord.objects.update_or_create(
                            document=doc,
                            paragraph_id=jsd_bib_id,
                            condition_id="REF_BIBLIOGRAPHY_EXTRACT",
                            condition_version="1.0",
                            defaults={
                                "content_hash": c_hash,
                                "scope": "paragraph",
                                "status": "completed",
                                "page_number": p_page,
                                "batch_id": batch_id,
                                "revision": doc.revision,
                                "result": {
                                    "type": "jsd_apa7",
                                    "raw": p_text,
                                    "authors": ref_entry["authors"],
                                    "first_author": ref_entry["first_author"],
                                    "year": ref_entry["year"],
                                    "has_year_in_parens": ref_entry["has_year_in_parens"],
                                    "uses_spelled_and": ref_entry["uses_spelled_and"],
                                    "sort_key": ref_entry["sort_key"],
                                    "para_index": p_loc,
                                    "global_para_index": p_loc,
                                    "page_number": p_page,
                                }
                            }
                        )
                        if ref_entry["uses_spelled_and"]:
                            batch_issues.append({
                                "rule_id": RULE_ID_JSD_REF,
                                "category": "References",
                                "severity": "Warning",
                                "classification": "DISCREPANCY",
                                "validation_outcome": "discrepancy",
                                "is_provisional": False,
                                "confidence": 1.0,
                                "page_number": p_page,
                                "para_index": p_loc,
                                "global_para_index": p_loc,
                                "original": p_text,
                                "corrected": p_text.replace(" and ", ", & "),
                                "message": "JSD Style Requirement (APA 7): Reference list entries must use an ampersand ('&') rather than 'and' before the final author.",
                                "jsd_requirement": "APA 7th Edition: In reference list entries, use an ampersand ('&') rather than 'and' before the final author.",
                            })
                        if not ref_entry["has_year_in_parens"]:
                            batch_issues.append({
                                "rule_id": RULE_ID_JSD_REF,
                                "category": "References",
                                "severity": "Warning",
                                "classification": "DISCREPANCY",
                                "validation_outcome": "discrepancy",
                                "is_provisional": False,
                                "confidence": 0.9,
                                "page_number": p_page,
                                "para_index": p_loc,
                                "global_para_index": p_loc,
                                "original": p_text,
                                "corrected": None,
                                "message": "JSD Style Requirement (APA 7): Publication year must be enclosed in parentheses immediately following the author name(s) (e.g. '(2022)').",
                                "jsd_requirement": "APA 7th Edition: Publication year must be enclosed in parentheses immediately following author names.",
                            })
                    else:
                        num_ref = parse_numeric_reference(p_text)
                        if num_ref:
                            num_bib_id = f"{p_id}_bib_{num_ref['key']}"
                            active_bib_p_ids.add(num_bib_id)
                            AnalysisRecord.objects.update_or_create(
                                document=doc,
                                paragraph_id=num_bib_id,
                                condition_id="REF_BIBLIOGRAPHY_EXTRACT",
                                condition_version="1.0",
                                defaults={
                                    "content_hash": c_hash,
                                    "scope": "paragraph",
                                    "status": "completed",
                                    "page_number": p_page,
                                    "batch_id": batch_id,
                                    "revision": doc.revision,
                                    "result": {
                                        "type": "numeric",
                                        "key": num_ref["key"],
                                        "raw": num_ref["raw"],
                                        "para_index": p_loc,
                                        "global_para_index": p_loc,
                                        "page_number": p_page
                                    }
                                }
                            )
                        else:
                            b_authors, b_year = parse_reference(p_text)
                            if b_authors and b_year:
                                ay_bib_id = f"{p_id}_bib_ay_{b_year}"
                                active_bib_p_ids.add(ay_bib_id)
                                AnalysisRecord.objects.update_or_create(
                                    document=doc,
                                    paragraph_id=ay_bib_id,
                                    condition_id="REF_BIBLIOGRAPHY_EXTRACT",
                                    condition_version="1.0",
                                    defaults={
                                        "content_hash": c_hash,
                                        "scope": "paragraph",
                                        "status": "completed",
                                        "page_number": p_page,
                                        "batch_id": batch_id,
                                        "revision": doc.revision,
                                        "result": {
                                            "type": "author_year",
                                            "authors": b_authors,
                                            "year": b_year,
                                            "raw": p_text,
                                            "para_index": p_loc,
                                            "global_para_index": p_loc,
                                            "page_number": p_page
                                        }
                                    }
                                )

            # Invalidate any obsolete records:
            # If selection analysis or paragraph chunking with global indices, only invalidate records
            # at the exact paragraph locations in this batch whose content hash has changed.
            if is_selection or has_global:
                batch_loc_hashes = {}
                for idx, p in enumerate(paragraphs):
                    loc = getattr(p, "docx_para_index", None)
                    if loc is None:
                        loc = global_indices[idx] if (global_indices and idx < len(global_indices)) else idx
                    p_page = page_start + min(pages_span - 1, int(idx * pages_span / max(1, total_p)))
                    batch_loc_hashes[(loc, p_page)] = compute_content_hash(getattr(p, "text", ""))

                for (loc, p_page), p_hash in batch_loc_hashes.items():
                    prefix = f"p_loc{loc}_" if has_global else f"p_pg{p_page}_loc{loc}_"
                    stale_recs = AnalysisRecord.objects.filter(
                        document=doc,
                        paragraph_id__startswith=prefix,
                        status__in=["completed", "pending", "processing"]
                    ).exclude(content_hash=p_hash)
                    if stale_recs.exists():
                        stale_recs.update(status="invalidated")
                        content_changed = True
            else:
                # Full document/page invalidation
                obsolete_source = AnalysisRecord.objects.filter(
                    document=doc,
                    condition_id="SOURCE_TEXT",
                    page_number__in=batch_pages,
                    status__in=["completed", "pending", "processing"]
                ).exclude(paragraph_id__in=active_p_ids)
                if obsolete_source.exists():
                    obsolete_source.update(status="invalidated")
                    content_changed = True

                obsolete_cits = AnalysisRecord.objects.filter(
                    document=doc,
                    condition_id="REF_CITATION_EXTRACT",
                    page_number__in=batch_pages,
                    status__in=["completed", "pending", "processing"]
                ).exclude(paragraph_id__in=active_citation_p_ids)
                if obsolete_cits.exists():
                    obsolete_cits.update(status="invalidated")
                    content_changed = True

                obsolete_bib = AnalysisRecord.objects.filter(
                    document=doc,
                    condition_id="REF_BIBLIOGRAPHY_EXTRACT",
                    page_number__in=batch_pages,
                    status__in=["completed", "pending", "processing"]
                ).exclude(paragraph_id__in=active_bib_p_ids)
                if obsolete_bib.exists():
                    obsolete_bib.update(status="invalidated")
                    content_changed = True

            # If content changed on this page range, invalidate dependent document-level findings
            if content_changed:
                AnalysisRecord.objects.filter(document=doc, scope="document").update(status="invalidated")
                if doc.status == "finalized":
                    doc.status = "open"
                    doc.revision += 1
                    doc.save(update_fields=["status", "revision", "updated_at"])

        # Run session-wide citation revalidation across all merged citations and references
        session_issues, session_stats = cls.revalidate_session_citations(
            session_id=session_id,
            gemini_handler=gemini_handler,
            is_selection=is_selection,
            config_name=config_name
        )

        summary = {
            "session_id": session_id,
            "revision": doc.revision,
            "status": doc.status,
            "received_pages": pt.get("received_pages", []),
            "empty_pages": pt.get("empty_pages", []),
            "citation_stats": session_stats,
        }
        # If session has citations/references, return consolidated session issues
        return session_issues if session_issues is not None else batch_issues, summary

    @classmethod
    def revalidate_session_citations(
        cls,
        session_id: str,
        gemini_handler: Optional[Any] = None,
        is_selection: bool = False,
        config_name: Optional[str] = None
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        Revalidates all citations in the document session against all extracted references.
        Uses deterministic matching first, and falls back to Gemini AI matching with
        evidence verification if available.
        Updates persistent AnalysisRecords for each citation.
        """
        from api_app.models import AnalysisDocument, AnalysisRecord

        doc = AnalysisDocument.objects.filter(document_id=session_id).first()
        if not doc:
            return [], {}

        completeness, bib_status, missing_pages = cls.verify_completeness(session_id)
        if is_selection:
            completeness = "partial"

        # Collect active completed citations
        citation_recs = list(AnalysisRecord.objects.filter(
            document=doc,
            condition_id="REF_CITATION_EXTRACT",
            status="completed"
        ))
        all_citations = []
        for r in citation_recs:
            c_res = dict(r.result)
            c_res.setdefault("para_index", c_res.get("docx_para_index", c_res.get("global_para_index", 0)))
            c_res.setdefault("global_para_index", c_res["para_index"])
            c_res.setdefault("char_start", c_res.get("start", c_res.get("char_start", 0)))
            c_res.setdefault("char_end", c_res.get("end", c_res.get("char_end", 0)))
            c_res.setdefault("page_number", r.page_number or 1)
            c_res.setdefault("citation_id", r.paragraph_id)
            all_citations.append(c_res)

        # Collect active completed bibliography entries
        bib_recs = list(AnalysisRecord.objects.filter(
            document=doc,
            condition_id="REF_BIBLIOGRAPHY_EXTRACT",
            status="completed"
        ))
        all_bibliography = [r.result for r in bib_recs]

        resolved_config = config_name or (doc.metadata and doc.metadata.get("config")) or "sage_india.json"
        from journal_engine.core.rules_db import ProfileDB
        profile = ProfileDB.load_profile(resolved_config)
        active_checkers = profile.get("checkers", [])
        has_references_checker = "references" in active_checkers

        if not has_references_checker or not all_citations:
            return [], {
                "total_citations": len(all_citations),
                "matched_citations": 0,
                "missing_citations": 0,
                "unresolved_citations": 0,
                "provisional_citations": 0,
            }

        is_jsd = (
            resolved_config in ["jsd.json", "jsd"]
            or (doc.metadata and doc.metadata.get("config") in ["jsd.json", "jsd"])
            or (profile.get("publisher") == "JSD Journal")
            or (profile.get("journal_id") == "jsd")
            or (profile.get("tagging_standard") == "JSD_MANUAL_TAGGING_LIST")
        )

        if is_jsd:
            from journal_engine.checkers.jsd_references import validate_jsd_document_references
            bib_texts = [b.get("raw", "") if isinstance(b, dict) else str(b) for b in all_bibliography]
            resolved_citation_issues, citation_stats = validate_jsd_document_references(
                citations=all_citations,
                bibliography_texts=bib_texts,
                completeness=completeness,
                bib_status=bib_status,
                is_selection=is_selection,
                llm_handler=gemini_handler
            )
        else:
            from journal_engine.checkers.references import revalidate_cross_document_citations
            resolved_citation_issues, citation_stats = revalidate_cross_document_citations(
                citations=all_citations,
                bibliography=all_bibliography,
                completeness=completeness,
                bib_status=bib_status,
                is_selection=is_selection,
                llm_handler=gemini_handler
            )

        # Update AnalysisRecord validation_outcome and result for each citation
        issue_map = {}
        for iss in resolved_citation_issues:
            c_id = iss.get("citation_id")
            if c_id:
                issue_map[c_id] = iss
            p_page = iss.get("page_number", 1)
            p_para = iss.get("global_para_index", iss.get("para_index", 0))
            p_orig = (iss.get("original") or "").strip()
            p_start = iss.get("char_start", 0)
            issue_map[(p_page, p_para, p_orig, p_start)] = iss
            issue_map[(p_para, p_orig, p_start)] = iss
            issue_map[(p_para, p_orig)] = iss

        for r in citation_recs:
            c_res = dict(r.result)
            c_raw = (c_res.get("raw") or "").strip()
            c_page = r.page_number or 1
            c_para = c_res.get("global_para_index", c_res.get("para_index", 0))
            c_start = c_res.get("char_start", c_res.get("start", 0))
            matching_iss = (
                issue_map.get(r.paragraph_id)
                or issue_map.get((c_page, c_para, c_raw, c_start))
                or issue_map.get((c_para, c_raw, c_start))
                or issue_map.get((c_para, c_raw))
            )
            if matching_iss:
                val_outcome = matching_iss.get("validation_outcome", "pending_document_validation")
                r.validation_outcome = val_outcome
                c_res["validation_status"] = val_outcome
                c_res["classification"] = matching_iss.get("classification", "PENDING_DOCUMENT_VALIDATION")
                r.result = c_res
                r.save(update_fields=["validation_outcome", "result", "checked_at"])
            else:
                # If citation is not in issues, it was MATCHED!
                r.validation_outcome = "matched"
                c_res["validation_status"] = "matched"
                c_res["classification"] = "MATCHED"
                r.result = c_res
                r.save(update_fields=["validation_outcome", "result", "checked_at"])

        return resolved_citation_issues, citation_stats

    @classmethod
    def verify_completeness(
        cls,
        session_id: str,
        expected_total_pages: Optional[int] = None
    ) -> Tuple[str, str, List[int]]:
        """
        Independently checks document page completeness and bibliography detection.
        Returns (completeness_status, bibliography_status, missing_pages).
        """
        from api_app.models import AnalysisDocument, AnalysisRecord

        doc = AnalysisDocument.objects.filter(document_id=session_id).first()
        if not doc:
            return "unknown", "not_detected", []

        pt = doc.page_tracking or {}
        rcv = set(pt.get("received_pages", []))
        emp = set(pt.get("empty_pages", []))
        accounted = rcv | emp

        total = expected_total_pages or doc.total_pages_expected
        missing_pages = []

        if total and total > 0:
            expected_set = set(range(1, total + 1))
            missing_set = expected_set - accounted
            missing_pages = sorted(list(missing_set))
            completeness = "complete" if len(missing_pages) == 0 else "incomplete"
        elif accounted:
            completeness = "complete"
        else:
            completeness = "unknown"

        # Check bibliography detection status
        bib_records = AnalysisRecord.objects.filter(
            document=doc,
            condition_id="REF_BIBLIOGRAPHY_EXTRACT",
            status="completed"
        )
        if bib_records.exists():
            bib_status = "detected"
        else:
            # Check if any paragraph has reference heading
            source_recs = AnalysisRecord.objects.filter(document=doc, condition_id="SOURCE_TEXT")
            has_ref_heading = any("reference" in r.result.get("text", "").lower() for r in source_recs)
            bib_status = "extraction_failed" if has_ref_heading else "not_detected"

        return completeness, bib_status, missing_pages

    @classmethod
    def finalize_session(
        cls,
        session_id: str,
        expected_total_pages: Optional[int] = None,
        config_name: str = "sage_india.json",
        gemini_handler: Optional[Any] = None
    ) -> Dict[str, Any]:
        """
        Finalizes a document session.
        Idempotent: returns existing finalized result if revision unchanged.
        Revalidates cross-page citations independently against completeness and bibliography.
        """
        from django.db import transaction
        from django.utils import timezone
        from api_app.models import AnalysisDocument, AnalysisRecord
        from journal_engine.checkers.references import revalidate_cross_document_citations

        doc = AnalysisDocument.objects.filter(document_id=session_id).first()
        if not doc:
            return {"error": f"Session {session_id} not found", "issues": []}

        if doc.expires_at and doc.expires_at < timezone.now():
            doc.status = "expired"
            doc.save(update_fields=["status", "updated_at"])
            return {"error": f"Session {session_id} has expired", "status": "expired", "issues": []}

        # Idempotency check: if already finalized and document-level cache valid, return cached
        if doc.status == "finalized":
            cached_doc_rec = AnalysisRecord.objects.filter(
                document=doc,
                condition_id="DOCUMENT_CITATION_VALIDATION",
                scope="document",
                status="completed",
                revision=doc.revision
            ).first()
            if cached_doc_rec and cached_doc_rec.result:
                return cached_doc_rec.result

        # Verify completeness and bibliography detection independently
        completeness, bib_status, missing_pages = cls.verify_completeness(
            session_id, expected_total_pages=expected_total_pages
        )

        # Collect only active completed citations in session (excluding invalidated stale ones)
        citation_recs = AnalysisRecord.objects.filter(
            document=doc,
            condition_id="REF_CITATION_EXTRACT",
            status="completed"
        )
        all_citations = [r.result for r in citation_recs]

        # Collect only active completed bibliography entries in session
        bib_recs = AnalysisRecord.objects.filter(
            document=doc,
            condition_id="REF_BIBLIOGRAPHY_EXTRACT",
            status="completed"
        )
        all_bibliography = [r.result for r in bib_recs]

        # Determine active profile and reference configuration
        resolved_config = config_name or (doc.metadata and doc.metadata.get("config")) or "sage_india.json"
        from journal_engine.core.rules_db import ProfileDB
        profile = ProfileDB.load_profile(resolved_config)
        active_checkers = profile.get("checkers", [])
        has_references_checker = "references" in active_checkers

        is_jsd = (
            resolved_config in ["jsd.json", "jsd"]
            or (doc.metadata and doc.metadata.get("config") in ["jsd.json", "jsd"])
            or (profile.get("publisher") == "JSD Journal")
        )

        if has_references_checker:
            if is_jsd:
                from journal_engine.checkers.jsd_references import validate_jsd_document_references
                bib_texts = [b.get("raw", "") if isinstance(b, dict) else str(b) for b in all_bibliography]
                resolved_citation_issues, citation_stats = validate_jsd_document_references(
                    citations=all_citations,
                    bibliography_texts=bib_texts,
                    completeness=completeness,
                    bib_status=bib_status,
                    is_selection=False,
                    llm_handler=gemini_handler
                )
            else:
                from journal_engine.checkers.references import revalidate_cross_document_citations
                resolved_citation_issues, citation_stats = revalidate_cross_document_citations(
                    citations=all_citations,
                    bibliography=all_bibliography,
                    completeness=completeness,
                    bib_status=bib_status,
                    is_selection=False,
                    llm_handler=gemini_handler
                )
        else:
            resolved_citation_issues = []
            citation_stats = {
                "total_citations": 0,
                "matched_citations": 0,
                "missing_citations": 0,
                "discrepancy_citations": 0,
                "provisional_citations": 0,
                "unresolved_citations": 0,
                "total_bibliography_entries": 0,
                "extra_references": 0,
            }

        # Build document-level issues if bibliography missing
        final_issues = list(resolved_citation_issues)
        if has_references_checker and bib_status == "not_detected" and len(all_citations) > 0 and completeness == "complete":
            req_note = (
                "APA 7th Edition: Every manuscript citing references must include a complete References section."
                if is_jsd else
                f"{profile.get('publisher', 'Publisher')} Style: Every manuscript citing references must include a complete References section."
            )
            final_issues.append({
                "rule_id": "MISSING_BIBLIOGRAPHY_SECTION",
                "category": "References",
                "severity": "Error",
                "classification": "CONFIRMED_MISSING",
                "validation_outcome": "confirmed_missing",
                "is_provisional": False,
                "confidence": 1.0,
                "page_number": -1,
                "para_index": -1,
                "original": "",
                "corrected": None,
                "message": "Manuscript contains in-text citations but lacks a References/Bibliography section.",
                "jsd_requirement": req_note,
                "style_requirement": req_note,
            })

        # Run document-wide checkers specified in the profile (front_matter, back_matter, headings, tables_figures, consistency)
        source_recs = AnalysisRecord.objects.filter(
            document=doc,
            condition_id="SOURCE_TEXT",
            status="completed"
        )
        if source_recs.exists() and completeness == "complete":
            try:
                sorted_sources = sorted(
                    list(source_recs),
                    key=lambda r: (r.result or {}).get("global_para_index", (r.result or {}).get("para_index", 0))
                )
                from journal_engine.dom import DocumentDOM, Paragraph as DomPara, Run as DomRun
                from journal_engine.classifier import StructureClassifier
                from journal_engine.metadata import MetadataValidator
                from journal_engine.core.orchestrator import EditorialOrchestrator

                full_dom = DocumentDOM()
                for s_idx, s_rec in enumerate(sorted_sources):
                    s_data = s_rec.result or {}
                    s_text = s_data.get("text", "")
                    s_style = s_data.get("style", "Normal")
                    s_g_idx = s_data.get("global_para_index", s_idx)
                    full_dom.raw_paragraphs.append(DomPara(
                        id=f"doc_p_{s_g_idx}",
                        text=s_text,
                        runs=[DomRun(text=s_text)],
                        source="body",
                        docx_para_index=s_g_idx,
                        style_name=s_style,
                    ))

                full_dom = StructureClassifier().classify(full_dom)
                full_dom.front_matter, _ = MetadataValidator().validate(full_dom.front_matter)

                doc_wide_checkers = [c for c in active_checkers if c in {"front_matter", "back_matter", "headings", "tables_figures", "consistency"}]
                if doc_wide_checkers:
                    doc_orch = EditorialOrchestrator({**profile, "checkers": doc_wide_checkers})
                    doc_wf_issues, doc_wf_queries, _, _ = doc_orch.run_pipeline(full_dom)

                    existing_keys = {
                        (iss.get("rule_id"), iss.get("global_para_index", iss.get("para_index", -1)), iss.get("original", ""))
                        for iss in final_issues
                    }

                    for d_iss in doc_wf_issues:
                        if d_iss.status == "Pass":
                            continue
                        is_doc_lvl = (d_iss.para_index < 0) or getattr(d_iss, "is_document_level", False)
                        p_idx = -1 if is_doc_lvl else d_iss.para_index
                        k = (d_iss.rule_id, p_idx, d_iss.original or "")
                        if k in existing_keys:
                            continue
                        existing_keys.add(k)
                        g_idx = getattr(d_iss, "global_para_index", None)
                        if (g_idx is None or g_idx < 0) and 0 <= p_idx < len(full_dom.raw_paragraphs):
                            g_idx = getattr(full_dom.raw_paragraphs[p_idx], "docx_para_index", p_idx)
                        if g_idx is None:
                            g_idx = p_idx
                        final_issues.append({
                            "rule_id": d_iss.rule_id,
                            "category": d_iss.category,
                            "severity": d_iss.severity,
                            "message": d_iss.message,
                            "original": d_iss.original,
                            "corrected": d_iss.corrected,
                            "status": d_iss.status,
                            "fix_id": d_iss.issue_id,
                            "para_index": p_idx,
                            "global_para_index": g_idx,
                            "is_document_level": is_doc_lvl,
                            "char_start": getattr(d_iss, "char_start", -1),
                            "char_end": getattr(d_iss, "char_end", -1),
                            "validation_outcome": getattr(d_iss, "validation_outcome", "none"),
                            "is_provisional": False,
                            "classification": getattr(d_iss, "classification", "") or "NONE",
                            "page_number": 1,
                        })

                    for d_query in doc_wf_queries:
                        is_doc_lvl = (d_query.para_index < 0) or getattr(d_query, "is_document_level", False)
                        p_idx = -1 if is_doc_lvl else d_query.para_index
                        k = ("AUTHOR_QUERY", p_idx, d_query.text)
                        if k in existing_keys:
                            continue
                        existing_keys.add(k)
                        g_idx = getattr(d_query, "global_para_index", None)
                        if (g_idx is None or g_idx < 0) and 0 <= p_idx < len(full_dom.raw_paragraphs):
                            g_idx = getattr(full_dom.raw_paragraphs[p_idx], "docx_para_index", p_idx)
                        if g_idx is None:
                            g_idx = p_idx
                        final_issues.append({
                            "rule_id": "AUTHOR_QUERY",
                            "category": d_query.category,
                            "severity": "Info",
                            "message": d_query.text,
                            "original": "",
                            "corrected": "",
                            "status": "Unresolved",
                            "fix_id": d_query.query_id,
                            "para_index": p_idx,
                            "global_para_index": g_idx,
                            "is_document_level": is_doc_lvl,
                            "char_start": getattr(d_query, "char_start", -1),
                            "char_end": getattr(d_query, "char_end", -1),
                            "validation_outcome": "none",
                            "is_provisional": False,
                            "classification": "NONE",
                            "page_number": 1,
                        })
            except Exception as e:
                logger.debug("Failed running document-wide pipeline on full_dom: %s", e)

        # Calculate compliance score
        deductions = 0.0
        for iss in final_issues:
            if not iss.get("is_provisional", False):
                deductions += 5.0 if iss.get("severity") == "Error" else 2.0
        compliance_score = max(0.0, 100.0 - deductions)

        # Final response payload
        final_payload = {
            "session_id": session_id,
            "revision": doc.revision,
            "status": "finalized",
            "completeness": completeness,
            "bibliography_status": bib_status,
            "missing_pages": missing_pages,
            "compliance_score": round(compliance_score, 1),
            "issues": final_issues,
            "doc_stats": {
                "total_citations": citation_stats["total_citations"],
                "matched_citations": citation_stats["matched_citations"],
                "missing_citations": citation_stats["missing_citations"],
                "discrepancy_citations": citation_stats.get("discrepancy_citations", 0),
                "provisional_citations": citation_stats.get("provisional_citations", citation_stats.get("unresolved_citations", 0)),
                "unresolved_citations": citation_stats.get("unresolved_citations", citation_stats.get("provisional_citations", 0)),
                "total_bibliography_entries": len(all_bibliography),
                "extra_references": citation_stats.get("extra_references", 0),
            }
        }

        # Atomically record finalization result in database under lock
        with transaction.atomic():  # type: ignore
            doc_locked = AnalysisDocument.objects.select_for_update().get(document_id=session_id)
            # Re-check revision: don't commit if revision advanced during calculation
            if doc_locked.revision == doc.revision:
                val_outcome = "matched"
                if citation_stats["missing_citations"] > 0:
                    val_outcome = "confirmed_missing"
                elif citation_stats.get("discrepancy_citations", 0) > 0 or citation_stats.get("extra_references", 0) > 0:
                    val_outcome = "discrepancy"

                AnalysisRecord.objects.update_or_create(
                    document=doc_locked,
                    paragraph_id="doc_global",
                    condition_id="DOCUMENT_CITATION_VALIDATION",
                    condition_version="1.0",
                    revision=doc_locked.revision,
                    defaults={
                        "content_hash": compute_document_fingerprint(str(final_payload)),
                        "scope": "document",
                        "status": "completed",
                        "validation_outcome": val_outcome,
                        "result": final_payload,
                    }
                )
                doc_locked.status = "finalized"
                doc_locked.save(update_fields=["status", "updated_at"])

        return final_payload

    @classmethod
    def purge_expired_sessions(cls) -> int:
        """
        Deletes all AnalysisDocument records where expires_at < timezone.now().
        Cascading foreign keys automatically prune associated AnalysisRecord entries.
        """
        from django.utils import timezone
        from api_app.models import AnalysisDocument
        expired_docs = AnalysisDocument.objects.filter(expires_at__lt=timezone.now())
        count = expired_docs.count()
        expired_docs.delete()
        return count
