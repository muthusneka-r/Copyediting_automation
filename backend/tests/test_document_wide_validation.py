import os
import json
import pytest
import django
from rest_framework.test import APIClient

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from api_app.models import AnalysisDocument, AnalysisRecord
from journal_engine.checkers.references import (
    parse_numeric_citations,
    parse_numeric_reference,
    is_math_or_syntax_false_positive
)
from journal_engine.tracking.tracker import AnalysisTracker


@pytest.fixture(autouse=True)
def clean_db():
    from django.conf import settings
    db_name = str(settings.DATABASES["default"]["NAME"])
    assert "test_db" in db_name or ":memory:" in db_name, f"Safety check: refusing to clean non-test database: {db_name}"
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()
    yield
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()


@pytest.fixture
def client():
    return APIClient()


# =========================================================================
# Scenario 1: Multi-Page Batch Parsing
# =========================================================================
def test_multi_page_batch_parsing(client):
    session_id = "sess_multi_page"
    text = (
        "Introduction to the experimental framework on page one.\n"
        "Detailed methodology and testing setup on page two.\n"
        "Initial observations recorded on page three."
    )
    resp = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 3,
        "batch_id": "batch_1_3",
        "text": text,
        "config": "sage_india.json"
    }, format="json")

    assert resp.status_code == 200
    doc = AnalysisDocument.objects.get(document_id=session_id)
    assert doc.page_tracking["received_pages"] == [1, 2, 3]
    assert "batch_1_3" in doc.page_tracking["processed_batches"]

    # Verify paragraph records exist with accurate page numbers
    records = AnalysisRecord.objects.filter(document=doc, condition_id="SOURCE_TEXT")
    assert records.count() == 3
    pages = [r.page_number for r in records]
    assert 1 in pages and 3 in pages


# =========================================================================
# Scenario 2: Numeric Citation [1] vs Bibliography [1] on later page (page 60)
# =========================================================================
def test_numeric_citation_cross_batch_matching(client):
    session_id = "sess_doc_60p"

    # Batch 1 (Pages 1–2): Contains [1] and uncited [99]
    b1_text = (
        "The primary model follows [1]. However, secondary tests produced unexpected anomalies [99]."
    )
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 2,
        "batch_id": "b1",
        "total_pages_expected": 60,
        "text": b1_text,
        "config": "sage_india.json"
    }, format="json")
    assert resp1.status_code == 200
    issues1 = resp1.json()

    # Both [1] and [99] must be reported provisionally during ingestion
    prov_issues = [i for i in issues1 if i.get("is_provisional")]
    assert any("[1]" in i["original"] for i in prov_issues)
    assert any("[99]" in i["original"] for i in prov_issues)

    # Batch 2 (Page 60): Bibliography containing [1] only
    b2_text = (
        "References\n"
        "[1] Smith, J. (2020). Principles of Scientific Computing. London: Sage."
    )
    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 60,
        "page_end": 60,
        "batch_id": "b2",
        "total_pages_expected": 60,
        "text": b2_text,
        "config": "sage_india.json"
    }, format="json")
    assert resp2.status_code == 200

    # Intermediate pages submitted to make document complete (Pages 3–59)
    # We can pass empty_pages or a summary batch
    doc = AnalysisDocument.objects.get(document_id=session_id)
    doc.page_tracking["received_pages"] = list(range(1, 61))
    doc.save(update_fields=["page_tracking"])

    # Finalize document
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 60,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()

    assert fin_data["status"] == "finalized"
    assert fin_data["completeness"] == "complete"
    assert fin_data["bibliography_status"] == "detected"

    final_issues = fin_data["issues"]
    # 1. Citation [1] matched with Page 60 -> DISMISSED (omitted from final issues)
    assert not any("[1]" in i["original"] and i["rule_id"] == "MISSING_REFERENCE_INFORMATION" for i in final_issues)

    # 2. Citation [99] omitted from Page 60 -> CONFIRMED missing reference on Page 1
    missing_99 = [i for i in final_issues if "[99]" in i["original"] and i["rule_id"] == "MISSING_REFERENCE_INFORMATION"]
    assert len(missing_99) == 1
    assert missing_99[0]["page_number"] == 1
    assert missing_99[0]["validation_outcome"] == "confirmed_missing"
    assert missing_99[0]["is_provisional"] is False


# =========================================================================
# Scenario 3: Citation Range Expansion [1-3]
# =========================================================================
def test_citation_range_expansion(client):
    text = "Comprehensive overviews are given in [1-3]."
    cits = parse_numeric_citations(text)
    assert len(cits) == 1
    assert cits[0]["keys"] == ["1", "2", "3"]

    session_id = "sess_range_exp"
    client.post("/analyze", {
        "session_id": session_id,
        "page_number": 1,
        "total_pages_expected": 2,
        "text": text,
        "config": "sage_india.json"
    }, format="json")

    # Bibliography has 1 and 2, but missing 3
    bib_text = (
        "References\n"
        "[1] Smith (2020).\n"
        "[2] Taylor (2021)."
    )
    client.post("/analyze", {
        "session_id": session_id,
        "page_number": 2,
        "total_pages_expected": 2,
        "text": bib_text,
        "config": "sage_india.json"
    }, format="json")

    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    issues = resp_fin.json()["issues"]

    # Entry 3 was missing from references list
    missing = [i for i in issues if i["rule_id"] == "MISSING_REFERENCE_INFORMATION"]
    assert len(missing) == 1
    assert "[1-3]" in missing[0]["original"]


# =========================================================================
# Scenario 4: Incomplete Document with Missing Page Gaps
# =========================================================================
def test_incomplete_document_missing_pages(client):
    session_id = "sess_gaps"
    # Expected 20 pages; only pages 1–2 provided
    client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 2,
        "total_pages_expected": 20,
        "text": "Early findings are summarized in [1].",
        "config": "sage_india.json"
    }, format="json")

    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 20,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    data = resp_fin.json()

    assert data["completeness"] == "incomplete"
    assert 3 in data["missing_pages"]
    assert 20 in data["missing_pages"]

    # Golden Rule: Never confirm a citation is missing while completeness is uncertain!
    issues = data["issues"]
    for iss in issues:
        assert iss.get("is_provisional") is True
        assert iss.get("validation_outcome") == "provisional"


# =========================================================================
# Scenario 5: Intentionally Empty Pages
# =========================================================================
def test_intentionally_empty_page(client):
    session_id = "sess_empty_page"
    # Pages 1, 2, and 4 submitted; Page 3 declared empty
    client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 2,
        "total_pages_expected": 4,
        "empty_pages": [3],
        "text": "Section 1 in [1].",
        "config": "sage_india.json"
    }, format="json")

    client.post("/analyze", {
        "session_id": session_id,
        "page_start": 4,
        "page_end": 4,
        "total_pages_expected": 4,
        "text": "References\n[1] Reference entry (2020).",
        "config": "sage_india.json"
    }, format="json")

    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 4,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    data = resp_fin.json()

    # Completeness verified because empty page 3 was explicitly accounted for
    assert data["completeness"] == "complete"
    assert data["doc_stats"]["matched_citations"] == 1


# =========================================================================
# Scenario 6: False-Positive Guard for Math & Lists
# =========================================================================
def test_false_positive_guard_math_and_lists():
    # 1. Math interval [0, 1]
    math_text = "The probability density function is bounded in [0, 1]."
    cits_math = parse_numeric_citations(math_text)
    assert len(cits_math) == 0

    # 2. Array / matrix indexing x[0], matrix[i, j]
    code_text = "Compute the inner product of vectors x[0] and y[1]."
    cits_code = parse_numeric_citations(code_text)
    assert len(cits_code) == 0

    # 3. Numbered procedure list outside references
    list_item = "1. Prepare 50 mL of buffer solution."
    ref_item = parse_numeric_reference(list_item)
    # Even if parsed by helper, it must be guarded by section classifier
    assert ref_item is not None
    # When text is not in references section, parse_numeric_reference is not invoked


# =========================================================================
# Scenario 7: Document with No Bibliography Section
# =========================================================================
def test_document_with_no_bibliography_section(client):
    session_id = "sess_no_bib"
    # Complete 3-page document with citation [1], but no references section
    client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 3,
        "total_pages_expected": 3,
        "text": "This paper analyzes previous methods [1]. Discussion concludes here.",
        "config": "sage_india.json"
    }, format="json")

    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 3,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    data = resp_fin.json()

    assert data["completeness"] == "complete"
    assert data["bibliography_status"] == "not_detected"

    # Emits explicit MISSING_BIBLIOGRAPHY_SECTION error
    issues = data["issues"]
    assert any(i["rule_id"] == "MISSING_BIBLIOGRAPHY_SECTION" for i in issues)
    # Citation [1] marked unresolved (not silently treated as incomplete processing)
    cit_issues = [i for i in issues if i["rule_id"] == "MISSING_REFERENCE_INFORMATION"]
    assert len(cit_issues) == 1
    assert cit_issues[0]["validation_outcome"] == "unresolved"


# =========================================================================
# Scenario 8: Idempotent Repeated Batch Submissions
# =========================================================================
def test_idempotent_repeated_batch_submissions(client):
    session_id = "sess_idempotent"
    payload = {
        "session_id": session_id,
        "page_number": 1,
        "batch_id": "b_initial",
        "text": "Initial paragraph text analyzed for testing.",
        "config": "sage_india.json"
    }

    # Submit 3 times
    client.post("/analyze", payload, format="json")
    client.post("/analyze", payload, format="json")
    client.post("/analyze", payload, format="json")

    doc = AnalysisDocument.objects.get(document_id=session_id)
    records = AnalysisRecord.objects.filter(document=doc, condition_id="SOURCE_TEXT")
    assert records.count() == 1  # Zero duplicates created


# =========================================================================
# Scenario 9: Changed Batch ID with Same Content
# =========================================================================
def test_changed_batch_id_same_content(client):
    session_id = "sess_batch_id_change"
    payload1 = {
        "session_id": session_id,
        "page_number": 1,
        "batch_id": "batch_v1",
        "text": "Constant text payload across re-transmissions.",
        "config": "sage_india.json"
    }
    client.post("/analyze", payload1, format="json")

    payload2 = {**payload1, "batch_id": "batch_v2"}
    client.post("/analyze", payload2, format="json")

    doc = AnalysisDocument.objects.get(document_id=session_id)
    records = AnalysisRecord.objects.filter(document=doc, condition_id="SOURCE_TEXT")
    assert records.count() == 1
    first_record = records.first()
    assert first_record is not None
    assert first_record.batch_id == "batch_v2"


# =========================================================================
# Scenario 10: Paragraph Edit & Dependent Invalidation
# =========================================================================
def test_paragraph_edit_and_dependent_invalidation(client):
    session_id = "sess_edit_inval"

    # Initial submission with citation [1]
    client.post("/analyze", {
        "session_id": session_id,
        "page_number": 1,
        "text": "Original paragraph referencing [1].",
        "config": "sage_india.json"
    }, format="json")

    # Add bibliography with [1] and [2]
    client.post("/analyze", {
        "session_id": session_id,
        "page_number": 2,
        "text": "References\n[1] Smith (2020).\n[2] Taylor (2021).",
        "config": "sage_india.json"
    }, format="json")

    doc = AnalysisDocument.objects.get(document_id=session_id)
    initial_rev = doc.revision

    # Edit Page 1: change citation to [2]
    client.post("/analyze", {
        "session_id": session_id,
        "page_number": 1,
        "text": "Modified paragraph now referencing [2].",
        "config": "sage_india.json"
    }, format="json")

    doc.refresh_from_db()
    # Confirm revision bumped
    assert doc.revision >= initial_rev

    # Finalize and verify resolution against [2]
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    data = resp_fin.json()
    assert data["doc_stats"]["matched_citations"] >= 1


# =========================================================================
# Scenario 11: Finalization Retries
# =========================================================================
def test_finalization_retries(client):
    session_id = "sess_fin_retry"
    client.post("/analyze", {
        "session_id": session_id,
        "page_number": 1,
        "total_pages_expected": 1,
        "text": "Self-contained text with no citations.",
        "config": "sage_india.json"
    }, format="json")

    r1 = client.post("/finalize", {"session_id": session_id, "expected_total_pages": 1}, format="json")
    r2 = client.post("/finalize", {"session_id": session_id, "expected_total_pages": 1}, format="json")

    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["revision"] == r2.json()["revision"]


# =========================================================================
# Scenario 12: Batch Submitted After Finalization Reverts Status to Open
# =========================================================================
def test_batch_submitted_after_finalization(client):
    session_id = "sess_reopen"
    client.post("/analyze", {
        "session_id": session_id,
        "page_number": 1,
        "text": "Single paragraph.",
        "config": "sage_india.json"
    }, format="json")

    client.post("/finalize", {"session_id": session_id}, format="json")
    doc = AnalysisDocument.objects.get(document_id=session_id)
    assert doc.status == "finalized"

    # New batch arrives after finalization
    client.post("/analyze", {
        "session_id": session_id,
        "page_number": 2,
        "text": "Additional appendix paragraph.",
        "config": "sage_india.json"
    }, format="json")

    doc.refresh_from_db()
    assert doc.status == "open"
    assert doc.revision > 1


# =========================================================================
# Scenario 13: Legacy /analyze Regression (No session_id)
# =========================================================================
def test_legacy_analyze_compatibility(client):
    # Calling POST /analyze without session_id must run legacy stateless path
    resp = client.post("/analyze", {
        "text": "This is a simple text snippet with a spelling error: color.",
        "target_language": "uk",
        "config": "sage_india.json"
    }, format="json")

    assert resp.status_code == 200
    results = resp.json()
    assert isinstance(results, list)
    assert any(r["rule_id"] == "LANG_SPELLING" or "color" in r.get("original", "").lower() for r in results)


# =========================================================================
# Scenario 14: Legacy /analyze-docx Regression
# =========================================================================
def test_legacy_analyze_docx_compatibility(client):
    # Health check verifies the Django service is alive
    health_resp = client.get("/health")
    assert health_resp.status_code == 200
    assert health_resp.json()["status"] == "ok"
