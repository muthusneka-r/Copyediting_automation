import os
import json
import pytest
import django
from unittest.mock import MagicMock, patch
from rest_framework.test import APIClient

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from api_app.models import AnalysisDocument, AnalysisRecord
from journal_engine.tracking.tracker import AnalysisTracker
from journal_engine.checkers.jsd_references import (
    RULE_ID_JSD_REF,
    validate_jsd_document_references,
    match_jsd_citation_to_references,
    parse_jsd_citations,
    parse_jsd_reference_entry,
)
from journal_engine.language.handlers import verify_gemini_citation_match


@pytest.fixture(autouse=True)
def clean_db():
    from django.conf import settings
    db_name = str(settings.DATABASES["default"]["NAME"])
    assert "test_db" in db_name or ":memory:" in db_name, f"Refusing to clean non-test db: {db_name}"
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()
    yield
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()


@pytest.fixture
def client():
    return APIClient()


# =========================================================================
# Scenario 1: Partial selections keep citations PENDING_DOCUMENT_VALIDATION
# =========================================================================
def test_partial_selection_citation_pending_validation(client):
    """
    When analyzing only selected paragraphs without references,
    citations must remain PENDING_DOCUMENT_VALIDATION (Info severity, provisional).
    They must NOT generate confirmed errors or author queries.
    """
    session_id = "sess_partial_sel_001"
    selected_text = "Global educational frameworks (UNESCO, 2020) were investigated."

    resp = client.post("/analyze", {
        "session_id": session_id,
        "text": selected_text,
        "is_selection": True,
        "config": "jsd.json",
        "target_language": "uk"
    }, format="json")

    assert resp.status_code == 200
    issues = resp.json()

    # Must have pending document validation issue
    pending_issues = [
        i for i in issues
        if i.get("classification") == "PENDING_DOCUMENT_VALIDATION"
        and i.get("validation_outcome") == "pending_document_validation"
    ]
    assert len(pending_issues) == 1
    assert pending_issues[0]["severity"] == "Info"
    assert pending_issues[0]["is_provisional"] is True
    assert "Reference matching requires full-document analysis" in pending_issues[0]["message"]

    # Must NOT have confirmed missing error
    missing_errors = [
        i for i in issues
        if i.get("classification") == "CONFIRMED_MISSING" or i.get("severity") == "Error"
    ]
    assert len(missing_errors) == 0

    # Must NOT generate Author Query for the citation
    cit_queries = [
        i for i in issues
        if i.get("rule_id") == "AUTHOR_QUERY" and "UNESCO" in i.get("message", "")
    ]
    assert len(cit_queries) == 0

    # Verify persistent DB record
    rec = AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT"
    ).first()
    assert rec is not None
    assert rec.validation_outcome == "pending_document_validation"
    assert rec.result.get("raw") == "(UNESCO, 2020)"


# =========================================================================
# Scenario 2: Reference discovery in a later section resolves pending citation
# =========================================================================
def test_reference_discovery_in_later_section_resolves_citation(client):
    """
    Section 1 has an in-text citation (pending).
    Section 2 introduces the References section with the matching entry.
    The citation resolves to MATCHED in the session without duplicate issue cards.
    """
    session_id = "sess_multi_section_002"

    # Step 1: Analyze Section 1 (Body text with citation)
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "text": "Dermatological protocols described by (Holst, 2022) were followed.",
        "page_start": 1,
        "page_end": 1,
        "batch_id": "sec_1",
        "total_pages_expected": 2,
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp1.status_code == 200

    rec1 = AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT"
    ).first()
    assert rec1 is not None
    assert rec1.validation_outcome == "pending_document_validation"

    # Step 2: Analyze Section 2 (References section)
    ref_section_text = (
        "References\n"
        "Holst, J. (2022). Surgical protocols in dermatology. JSD, 12(3), 45-56."
    )
    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "text": ref_section_text,
        "page_start": 2,
        "page_end": 2,
        "batch_id": "sec_2",
        "total_pages_expected": 2,
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp2.status_code == 200
    sec2_issues = resp2.json()

    # Step 3: Citation record in DB for Holst is updated to MATCHED
    rec1.refresh_from_db()
    assert rec1.validation_outcome == "matched"
    assert rec1.result.get("classification") == "MATCHED"

    # Section 2 response must NOT report Holst as missing or pending
    holst_issues = [
        i for i in sec2_issues
        if "Holst" in i.get("original", "") and i.get("rule_id") == RULE_ID_JSD_REF
    ]
    assert len(holst_issues) == 0


# =========================================================================
# Scenario 3: Gemini-suggested match for organization-name variant
# =========================================================================
def test_gemini_suggested_match_organization_variant():
    """
    Citation uses acronym (UNESCO, 2020), while reference entry uses full organization name:
    'United Nations Educational, Scientific and Cultural Organization. (2020)...'
    Gemini suggests candidate match with evidence, verified against actual reference text.
    """
    citation = {
        "type": "author_year",
        "form": "parenthetical",
        "author": "UNESCO",
        "year": "2020",
        "raw": "(UNESCO, 2020)",
        "page_number": 1,
    }
    references = [
        {
            "index": 0,
            "raw": "United Nations Educational, Scientific and Cultural Organization. (2020). Global educational monitoring report. Paris: UNESCO.",
            "first_author": "United Nations Educational, Scientific and Cultural Organization",
            "authors": ["United Nations Educational, Scientific and Cultural Organization"],
            "year": "2020",
        }
    ]

    mock_llm = MagicMock()
    mock_llm.match_citation_to_references.return_value = {
        "decision": "MATCHED",
        "matched_index": 0,
        "confidence": 0.95,
        "evidence": "United Nations Educational, Scientific and Cultural Organization",
        "reason": "UNESCO is the official acronym for United Nations Educational, Scientific and Cultural Organization."
    }

    # Verify Gemini verification logic standalone
    v_outcome, v_ref, v_ev = verify_gemini_citation_match(
        mock_llm.match_citation_to_references.return_value, references, citation
    )
    assert v_outcome == "MATCHED"
    assert v_ref is not None
    assert v_ref["index"] == 0
    assert v_ev is not None
    assert "United Nations Educational" in v_ev

    # Verify within JSD reference validation pipeline
    outcome, matched_ref, correction = match_jsd_citation_to_references(
        citation, references, llm_handler=mock_llm
    )
    assert outcome == "MATCHED"
    assert matched_ref is not None
    assert matched_ref["index"] == 0


# =========================================================================
# Scenario 4: False candidate matches rejected by verification
# =========================================================================
def test_false_candidate_match_rejected():
    """
    If Gemini suggests a match to an unrelated organization (e.g. UNESCO matching UNICEF)
    or returns hallucinated evidence not present in the reference entry,
    verify_gemini_citation_match must reject it.
    """
    citation = {
        "type": "author_year",
        "form": "parenthetical",
        "author": "UNESCO",
        "year": "2020",
        "raw": "(UNESCO, 2020)",
        "page_number": 1,
    }
    references = [
        {
            "index": 0,
            "raw": "United Nations Children's Fund. (2020). State of the world's children. New York: UNICEF.",
            "first_author": "United Nations Children's Fund",
            "authors": ["United Nations Children's Fund"],
            "year": "2020",
        }
    ]

    # Case A: Gemini incorrectly claims UNESCO matches UNICEF
    gemini_false_match = {
        "decision": "MATCHED",
        "matched_index": 0,
        "confidence": 0.92,
        "evidence": "United Nations Children's Fund",
        "reason": "Both are UN agencies."
    }
    outcome_a, ref_a, _ = verify_gemini_citation_match(gemini_false_match, references, citation)
    assert outcome_a == "UNMATCHED"
    assert ref_a is None

    # Case B: Gemini returns hallucinated evidence snippet not in the reference
    gemini_hallucinated_evidence = {
        "decision": "MATCHED",
        "matched_index": 0,
        "confidence": 0.95,
        "evidence": "UNESCO Education Headquarters Report",
        "reason": "Matched."
    }
    outcome_b, ref_b, _ = verify_gemini_citation_match(gemini_hallucinated_evidence, references, citation)
    assert outcome_b == "UNMATCHED"
    assert ref_b is None


# =========================================================================
# Scenario 5: Missing references after full scan classified as CONFIRMED_MISSING
# =========================================================================
def test_missing_references_after_full_scan_confirmed_missing(client):
    """
    When all pages have been analyzed and the complete reference section is scanned,
    any remaining unmatched citation must become CONFIRMED_MISSING with Error severity.
    """
    session_id = "sess_full_scan_missing_005"

    # Page 1: Citations (Holst, 2022) and (GhostAuthor, 2018)
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Findings from (Holst, 2022) and preliminary results from (GhostAuthor, 2018).",
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1",
        "total_pages_expected": 2,
        "is_selection": False,
        "config": "jsd.json",
    }, format="json")

    # Page 2: References section with only Holst
    client.post("/analyze", {
        "session_id": session_id,
        "text": "References\nHolst, J. (2022). Surgical protocols in dermatology. JSD, 12(3), 45-56.",
        "page_start": 2,
        "page_end": 2,
        "batch_id": "b2",
        "total_pages_expected": 2,
        "is_selection": False,
        "config": "jsd.json",
    }, format="json")

    # Finalize document session
    fin_resp = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "jsd.json"
    }, format="json")

    assert fin_resp.status_code == 200
    fin_data = fin_resp.data

    # GhostAuthor must be CONFIRMED_MISSING with Error severity
    ghost_issues = [
        i for i in fin_data["issues"]
        if "GhostAuthor" in i.get("original", "") and i.get("rule_id") == RULE_ID_JSD_REF
    ]
    assert len(ghost_issues) == 1
    assert ghost_issues[0]["classification"] == "CONFIRMED_MISSING"
    assert ghost_issues[0]["severity"] == "Error"
    assert ghost_issues[0]["is_provisional"] is False

    # Holst must be matched
    assert fin_data["doc_stats"]["matched_citations"] == 1
    assert fin_data["doc_stats"]["missing_citations"] == 1


# =========================================================================
# Scenario 6: Ambiguous candidate cases classified as NEEDS_REVIEW
# =========================================================================
def test_ambiguous_case_classified_as_needs_review():
    """
    Ambiguous citations (matching multiple references or candidate match requiring review)
    must be classified as NEEDS_REVIEW / AMBIGUOUS with Warning severity,
    NOT automatically declared confirmed missing errors.
    """
    # 1. Multiple identical author-year reference entries
    citations = [
        {"type": "author_year", "form": "parenthetical", "author": "Smith", "year": "2020", "raw": "(Smith, 2020)", "page_number": 1}
    ]
    bib = [
        "Smith, A. (2020). Early surgical interventions. JSD, 10(1), 1-10.",
        "Smith, B. (2020). Advanced dermatological protocols. JSD, 10(2), 20-30.",
    ]
    issues, stats = validate_jsd_document_references(
        citations=citations,
        bibliography_texts=bib,
        completeness="complete",
        bib_status="detected"
    )
    ambig_issues = [i for i in issues if i.get("classification") == "AMBIGUOUS"]
    assert len(ambig_issues) == 1
    assert ambig_issues[0]["severity"] == "Warning"
    assert ambig_issues[0]["classification"] != "CONFIRMED_MISSING"

    # 2. Gemini returns moderate confidence or NEEDS_REVIEW on difficult/variant cases
    variant_citations = [
        {"type": "author_year", "form": "parenthetical", "author": "Smyth", "year": "2021", "raw": "(Smyth, 2021)", "page_number": 1}
    ]
    gemini_needs_review = {
        "decision": "NEEDS_REVIEW",
        "matched_index": 0,
        "confidence": 0.65,
        "evidence": "Smith, A.",
        "reason": "Spelling variation Smyth vs Smith requires editorial confirmation."
    }
    outcome, ref, reason = verify_gemini_citation_match(
        gemini_needs_review, [{"raw": bib[0], "index": 0}], variant_citations[0]
    )
    assert outcome == "NEEDS_REVIEW"

    # Verify when integrated with validate_jsd_document_references
    mock_llm = MagicMock()
    mock_llm.match_citation_to_references.return_value = gemini_needs_review
    single_bib = ["Smith, A. (2021). Dermatological review. JSD, 11(1), 1-5."]
    issues_nr, _ = validate_jsd_document_references(
        citations=variant_citations,
        bibliography_texts=single_bib,
        completeness="complete",
        bib_status="detected",
        llm_handler=mock_llm
    )
    nr_issues = [i for i in issues_nr if i.get("classification") == "NEEDS_REVIEW"]
    assert len(nr_issues) == 1
    assert nr_issues[0]["severity"] == "Warning"
    assert nr_issues[0]["classification"] != "CONFIRMED_MISSING"


# =========================================================================
# Scenario 7: Duplicate citation occurrences at different document locations
# =========================================================================
def test_duplicate_occurrences_preserved_across_locations(client):
    """
    The same citation occurring in multiple distinct paragraphs
    must be tracked as distinct occurrences with distinct location IDs.
    Neither occurrence may be dropped or overwritten.
    """
    session_id = "sess_dup_occurrences_007"
    paragraphs_text = (
        "In the opening section, dermatological standards follow (Holst, 2022).\n"
        "Methods section provides additional context.\n"
        "In the discussion section, the findings again reinforce (Holst, 2022)."
    )

    resp = client.post("/analyze", {
        "session_id": session_id,
        "text": paragraphs_text,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b_dup",
        "total_pages_expected": 2,
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    assert resp.status_code == 200

    # Verify AnalysisRecords in DB: both occurrences must be preserved
    records = list(AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT",
        status="completed"
    ))
    assert len(records) == 2

    # Distinct paragraph IDs
    p_ids = [r.paragraph_id for r in records]
    assert len(set(p_ids)) == 2, f"Expected 2 unique paragraph_ids, got: {p_ids}"

    # Now provide the References section
    ref_text = "References\nHolst, J. (2022). Surgical protocols in dermatology. JSD, 12(3), 45-56."
    client.post("/analyze", {
        "session_id": session_id,
        "text": ref_text,
        "page_start": 2,
        "page_end": 2,
        "batch_id": "b_ref",
        "total_pages_expected": 2,
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    # Both citation occurrences in DB must now be marked as MATCHED
    records_after = list(AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT"
    ))
    assert len(records_after) == 2
    for r in records_after:
        assert r.validation_outcome == "matched"


# =========================================================================
# Scenario 8: Document edits invalidate affected validation results
# =========================================================================
def test_document_edits_invalidate_affected_validation(client):
    """
    When a paragraph is edited, stale citation records for removed citations
    must be invalidated and newly added citations tracked.
    """
    session_id = "sess_edit_invalidation_008"

    # Step 1: Initial submission with (OldAuthor, 2012)
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Initial text cited (OldAuthor, 2012).",
        "page_start": 1,
        "page_end": 1,
        "batch_id": "v1",
        "total_pages_expected": 2,
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    old_rec = AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT"
    ).first()
    assert old_rec is not None
    assert old_rec.status == "completed"
    assert old_rec.result.get("author") == "OldAuthor"

    # Step 2: User edits page 1, replacing OldAuthor with (ActiveAuthor, 2021)
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Edited text now cites (ActiveAuthor, 2021).",
        "page_start": 1,
        "page_end": 1,
        "batch_id": "v2",
        "total_pages_expected": 2,
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    # The record for OldAuthor must now be invalidated
    old_rec.refresh_from_db()
    assert old_rec.status == "invalidated"

    # Active completed records on page 1 must only contain ActiveAuthor
    active_recs = list(AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT",
        status="completed"
    ))
    assert len(active_recs) == 1
    assert active_recs[0].result.get("author") == "ActiveAuthor"


# =========================================================================
# Regression Test 1: Analyze selection A, then B: A's pending citations remain
# =========================================================================
def test_selection_a_then_b_pending_citations_persist(client):
    """
    Analyzing selection A with citations, then selection B with citations,
    must preserve A's unresolved pending citations in both DB and response.
    """
    session_id = "sess_reg_seq_001"

    # Selection A: Paragraph 1 contains (UNESCO, 2020)
    resp_a = client.post("/analyze", {
        "session_id": session_id,
        "text": "First section discusses education (UNESCO, 2020).",
        "global_indices": [1],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp_a.status_code == 200
    issues_a = resp_a.json()
    pending_a = [i for i in issues_a if i.get("classification") == "PENDING_DOCUMENT_VALIDATION"]
    assert len(pending_a) == 1
    assert pending_a[0]["original"] == "(UNESCO, 2020)"
    assert pending_a[0]["global_para_index"] == 1

    # Selection B: Paragraph 4 contains (Smith, 2021)
    resp_b = client.post("/analyze", {
        "session_id": session_id,
        "text": "Second section discusses methodology (Smith, 2021).",
        "global_indices": [4],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp_b.status_code == 200
    issues_b = resp_b.json()

    # Response B MUST contain both pending citations (UNESCO from A and Smith from B)
    pending_b = [i for i in issues_b if i.get("classification") == "PENDING_DOCUMENT_VALIDATION"]
    pending_origs = {i["original"] for i in pending_b}
    assert "(UNESCO, 2020)" in pending_origs, f"Expected (UNESCO, 2020) in pending, got: {pending_origs}"
    assert "(Smith, 2021)" in pending_origs, f"Expected (Smith, 2021) in pending, got: {pending_origs}"
    assert len(pending_b) == 2

    # Check database: both records active and completed
    active_recs = list(AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT",
        status="completed"
    ))
    assert len(active_recs) == 2


# =========================================================================
# Regression Test 2: Pending citation remains when B contains no matching reference
# =========================================================================
def test_pending_citation_remains_when_selection_b_has_no_matching_reference(client):
    """
    Selection A contains a pending citation.
    Selection B contains body text with no references and no citations.
    A's pending citation must remain in the response and in DB.
    """
    session_id = "sess_reg_no_match_002"

    # Selection A: (UNESCO, 2020)
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Frameworks were reviewed (UNESCO, 2020).",
        "global_indices": [2],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    # Selection B: Plain body text without citations or references
    resp_b = client.post("/analyze", {
        "session_id": session_id,
        "text": "Standard clinical procedures were conducted according to protocols.",
        "global_indices": [5],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp_b.status_code == 200
    issues_b = resp_b.json()

    # Pending citation from A must still be returned
    pending = [i for i in issues_b if i.get("classification") == "PENDING_DOCUMENT_VALIDATION"]
    assert len(pending) == 1
    assert pending[0]["original"] == "(UNESCO, 2020)"
    assert pending[0]["global_para_index"] == 2


# =========================================================================
# Regression Test 3: Citation resolves when verified reference found in later selection
# =========================================================================
def test_citation_resolves_when_verified_reference_found_in_later_selection(client):
    """
    Selection A has (Holst, 2022) and (Smith, 2021).
    Selection B introduces the References section with Holst only.
    Holst resolves to MATCHED and is removed from pending; Smith remains pending.
    """
    session_id = "sess_reg_resolve_003"

    # Selection A: 2 citations
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Techniques from (Holst, 2022) and (Smith, 2021) were implemented.",
        "global_indices": [1],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    # Selection B: References section containing Holst only
    resp_b = client.post("/analyze", {
        "session_id": session_id,
        "text": "References\nHolst, J. (2022). Surgical protocols in dermatology. JSD, 12(3), 45-56.",
        "global_indices": [10, 11],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp_b.status_code == 200
    issues_b = resp_b.json()

    # Holst must NOT appear in pending issues
    pending = [i for i in issues_b if i.get("classification") == "PENDING_DOCUMENT_VALIDATION"]
    pending_origs = [i["original"] for i in pending]
    assert "(Smith, 2021)" in pending_origs
    assert "(Holst, 2022)" not in pending_origs
    assert len(pending) == 1

    # In DB: Holst is marked matched
    holst_rec = AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT",
        result__raw="(Holst, 2022)"
    ).first()
    assert holst_rec is not None
    assert holst_rec.validation_outcome == "matched"


# =========================================================================
# Regression Test 4: Overlapping selections do not duplicate the same occurrence
# =========================================================================
def test_overlapping_selections_do_not_duplicate_occurrence(client):
    """
    Selection A covers paragraphs 1 and 2. Paragraph 2 has (UNESCO, 2020).
    Selection B covers paragraphs 2 and 3 (overlapping at 2).
    Paragraph 3 has (Jones, 2023).
    Output must have exactly 2 pending citations, not 3.
    """
    session_id = "sess_reg_overlap_004"

    # Selection A: paras 1 & 2
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Introduction paragraph.\nFrameworks analyzed (UNESCO, 2020).",
        "global_indices": [1, 2],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    # Selection B: paras 2 & 3 (re-analyzing paragraph 2)
    resp_b = client.post("/analyze", {
        "session_id": session_id,
        "text": "Frameworks analyzed (UNESCO, 2020).\nMethodology followed (Jones, 2023).",
        "global_indices": [2, 3],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp_b.status_code == 200
    issues_b = resp_b.json()

    pending = [i for i in issues_b if i.get("classification") == "PENDING_DOCUMENT_VALIDATION"]
    assert len(pending) == 2
    origs = [i["original"] for i in pending]
    assert origs.count("(UNESCO, 2020)") == 1
    assert origs.count("(Jones, 2023)") == 1

    # In DB: exactly 2 completed citation records
    active_recs = list(AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT",
        status="completed"
    ))
    assert len(active_recs) == 2


# =========================================================================
# Regression Test 5: Separate occurrences of identical citation text remain distinct
# =========================================================================
def test_separate_occurrences_of_identical_citation_remain_distinct(client):
    """
    Paragraph 1 contains (UNESCO, 2020).
    Paragraph 4 also contains (UNESCO, 2020).
    Both occurrences must be tracked with distinct paragraph locations and IDs.
    """
    session_id = "sess_reg_distinct_005"

    # Selection A: Paragraph 1
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Early research noted this (UNESCO, 2020).",
        "global_indices": [1],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    # Selection B: Paragraph 4
    resp_b = client.post("/analyze", {
        "session_id": session_id,
        "text": "Subsequent studies corroborated this (UNESCO, 2020).",
        "global_indices": [4],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp_b.status_code == 200
    issues_b = resp_b.json()

    pending = [i for i in issues_b if i.get("classification") == "PENDING_DOCUMENT_VALIDATION"]
    assert len(pending) == 2
    para_indices = {i["global_para_index"] for i in pending}
    assert para_indices == {1, 4}

    # DB records
    active_recs = list(AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT",
        status="completed"
    ))
    assert len(active_recs) == 2
    p_ids = [r.paragraph_id for r in active_recs]
    assert len(set(p_ids)) == 2


# =========================================================================
# Regression Test 6: Full-document validation resolves matches and flags genuine missing
# =========================================================================
def test_full_document_validation_resolves_and_flags_missing(client):
    """
    When full-document validation runs:
    - Matched citations resolve to MATCHED.
    - Citations missing from the reference list are flagged as CONFIRMED_MISSING (Error severity).
    """
    session_id = "sess_reg_fulldoc_006"

    full_text = (
        "Introduction with (Holst, 2022) and (MissingAuthor, 2024).\n"
        "Methods and materials.\n"
        "References\n"
        "Holst, J. (2022). Surgical protocols in dermatology. JSD, 12(3), 45-56."
    )
    resp = client.post("/analyze", {
        "session_id": session_id,
        "text": full_text,
        "is_selection": False,
        "config": "jsd.json",
    }, format="json")
    assert resp.status_code == 200
    issues = resp.json()

    # Holst is matched, so no missing/pending issue for Holst
    holst_issues = [i for i in issues if "Holst" in i.get("original", "") and i.get("rule_id") == RULE_ID_JSD_REF]
    assert len(holst_issues) == 0

    # MissingAuthor is confirmed missing
    missing_issues = [
        i for i in issues
        if "MissingAuthor" in i.get("original", "") and i.get("classification") == "CONFIRMED_MISSING"
    ]
    assert len(missing_issues) == 1
    assert missing_issues[0]["severity"] == "Error"
    assert missing_issues[0]["is_provisional"] is False


# =========================================================================
# Regression Test 7: Document edits invalidate affected stale results across selections
# =========================================================================
def test_document_edits_invalidate_affected_stale_results(client):
    """
    Selection A (para 2) cites (UNESCO, 2020).
    Selection B (para 5) cites (Smith, 2021).
    User edits paragraph 2 to remove the citation.
    Re-analyzing paragraph 2 invalidates the UNESCO record; Smith remains active.
    """
    session_id = "sess_reg_edits_007"

    # Step 1: Selection A at para 2
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Policy guidelines (UNESCO, 2020) were used.",
        "global_indices": [2],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    # Step 2: Selection B at para 5
    client.post("/analyze", {
        "session_id": session_id,
        "text": "Trial designs (Smith, 2021) were consulted.",
        "global_indices": [5],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")

    # Step 3: User edits paragraph 2 (removes citation)
    resp_edit = client.post("/analyze", {
        "session_id": session_id,
        "text": "Policy guidelines were completely revised without citations.",
        "global_indices": [2],
        "is_selection": True,
        "config": "jsd.json",
    }, format="json")
    assert resp_edit.status_code == 200
    issues_edit = resp_edit.json()

    # UNESCO record at para 2 is now invalidated
    unesco_recs = [
        r for r in AnalysisRecord.objects.filter(
            document__document_id=session_id,
            condition_id="REF_CITATION_EXTRACT"
        )
        if (r.result or {}).get("raw") == "(UNESCO, 2020)"
    ]
    assert len(unesco_recs) == 1
    assert unesco_recs[0].status == "invalidated"

    # Smith at para 5 remains active and returned in response
    pending = [i for i in issues_edit if i.get("classification") == "PENDING_DOCUMENT_VALIDATION"]
    assert len(pending) == 1
    assert pending[0]["original"] == "(Smith, 2021)"
    assert pending[0]["global_para_index"] == 5
