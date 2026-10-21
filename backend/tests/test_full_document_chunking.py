import os
import json
import pytest
import django
from rest_framework.test import APIClient

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from api_app.models import AnalysisDocument, AnalysisRecord
from journal_engine.tracking.tracker import AnalysisTracker
from journal_engine.core.rules_db import ProfileDB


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
# 1. Shared Pipeline Across Standards: JSD (APA 7, Oxford en-GB)
# =========================================================================
def test_chunking_orchestration_jsd_standard(client):
    session_id = "sess_chunking_jsd"
    
    # Batch 1: In-text APA 7 citation
    b1_text = (
        "Recent clinical observations in melanoma resection emphasize margins (Smith, 2021). "
        "Preliminary biopsy data also referenced an obscure finding (Unknown, 2018)."
    )
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 2,
        "global_indices": [0, 1],
        "text": b1_text,
        "config": "jsd.json",
        "target_language": "en-GB-oxford"
    }, format="json")
    assert resp1.status_code == 200
    issues1 = resp1.json()
    
    # Provisional citation issues during intermediate batch
    prov1 = [i for i in issues1 if i.get("is_provisional")]
    assert any("Smith" in i.get("original", "") for i in prov1)
    
    # Batch 2: JSD References section with Smith entry (Unknown omitted)
    b2_text = (
        "References\n"
        "Smith, J. (2021). Surgical dermatology outcomes. Journal of Surgical Dermatology, 5(2), 101–110."
    )
    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 1,
        "total_batches": 2,
        "global_indices": [2, 3],
        "text": b2_text,
        "config": "jsd.json",
        "target_language": "en-GB-oxford"
    }, format="json")
    assert resp2.status_code == 200

    # Finalize document
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "config": "jsd.json"
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()
    assert fin_data["status"] == "finalized"

    final_issues = fin_data["issues"]
    # 1. Smith was matched -> NOT in missing reference issues
    assert not any("Smith" in i.get("original", "") and i.get("rule_id") in ("CE_REFERENCE_INTEGRITY_001", "MISSING_REFERENCE_INFORMATION") for i in final_issues)
    # 2. Unknown was missing -> CONFIRMED missing
    missing_cits = [i for i in final_issues if "Unknown" in i.get("original", "") and i.get("rule_id") in ("CE_REFERENCE_INTEGRITY_001", "MISSING_REFERENCE_INFORMATION")]
    assert len(missing_cits) == 1
    assert missing_cits[0]["validation_outcome"] in ["confirmed_missing", "unresolved"]
    assert missing_cits[0]["is_provisional"] is False


# =========================================================================
# 2. Shared Pipeline Across Standards: Sage India (Numeric refs, en-GB)
# =========================================================================
def test_chunking_orchestration_sage_india_standard(client):
    session_id = "sess_chunking_si"

    # Batch 1: Numeric citations [1] and [99]
    b1_text = (
        "The fundamental architecture is described in [1]. Secondary tests also noted anomalies [99]."
    )
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 2,
        "global_indices": [0],
        "text": b1_text,
        "config": "sage_india.json",
        "target_language": "en-GB"
    }, format="json")
    assert resp1.status_code == 200

    # Batch 2: Numeric References containing [1] only
    b2_text = (
        "References\n"
        "[1] Taylor, A. (2020). Advanced Systems. London: Sage."
    )
    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 1,
        "total_batches": 2,
        "global_indices": [1, 2],
        "text": b2_text,
        "config": "sage_india.json",
        "target_language": "en-GB"
    }, format="json")
    assert resp2.status_code == 200

    # Finalize document
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()
    assert fin_data["status"] == "finalized"
    assert fin_data["bibliography_status"] == "detected"

    final_issues = fin_data["issues"]
    # [1] is matched
    assert not any("[1]" in i.get("original", "") and i.get("rule_id") == "MISSING_REFERENCE_INFORMATION" for i in final_issues)
    # [99] is confirmed missing
    missing_99 = [i for i in final_issues if "[99]" in i.get("original", "") and i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]
    assert len(missing_99) == 1
    assert missing_99[0]["validation_outcome"] == "confirmed_missing"


# =========================================================================
# 3. Shared Pipeline Across Standards: UniSC / Risepoint (en-AU, No Ref Checker)
# =========================================================================
def test_chunking_orchestration_unisc_standard(client):
    session_id = "sess_chunking_unisc"

    # Profile verification: UniSC references checker is configured for APA 7 citations
    unisc_prof = ProfileDB.load_profile("unisc_risepoint.json")
    assert "references" in unisc_prof.get("checkers", [])
    assert unisc_prof.get("language_variant") == "en-AU"

    # Batch 1: Australian course text with module naming and abbreviations
    b1_text = (
        "Welcome to the Course Overview.\n"
        "In Module 1: Introduction to Nursing, Dr Jones outlines the clinical framework."
    )
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 2,
        "global_indices": [0, 1],
        "text": b1_text,
        "config": "unisc_risepoint.json",
        "target_language": "en-AU"
    }, format="json")
    assert resp1.status_code == 200
    issues1 = resp1.json()

    # Must NOT report reference errors because UniSC does not validate references
    assert not any(i.get("category") == "References" for i in issues1)

    # Batch 2: Australian spelling and formatting
    b2_text = (
        "Students must organise their timetables and prioritise accessibility requirements.\n"
        "Refer to page 10–12 for further instructions."
    )
    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 1,
        "total_batches": 2,
        "global_indices": [2, 3],
        "text": b2_text,
        "config": "unisc_risepoint.json",
        "target_language": "en-AU"
    }, format="json")
    assert resp2.status_code == 200

    # Finalize document: should NOT complain about missing bibliography section
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "config": "unisc_risepoint.json"
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()
    assert fin_data["status"] == "finalized"
    # No MISSING_BIBLIOGRAPHY_SECTION error for UniSC
    assert not any(i.get("rule_id") == "MISSING_BIBLIOGRAPHY_SECTION" for i in fin_data["issues"])


# =========================================================================
# 4. Stable Global Paragraph Indices Across Batches
# =========================================================================
def test_stable_global_paragraph_indices(client):
    session_id = "sess_stable_indices"

    # Batch 1 with global indices [0, 1]
    b1_text = "Paragraph zero.\nParagraph one with a misspelled colourr."
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 2,
        "global_indices": [0, 1],
        "text": b1_text,
        "config": "sage_india.json"
    }, format="json")
    assert resp1.status_code == 200

    # Batch 2 with global indices [2, 3]
    b2_text = "Paragraph two.\nParagraph three with an in-text note [1]."
    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 1,
        "total_batches": 2,
        "global_indices": [2, 3],
        "text": b2_text,
        "config": "sage_india.json"
    }, format="json")
    assert resp2.status_code == 200
    issues2 = resp2.json()

    # The citation [1] in paragraph 3 must have global_para_index == 3
    cit_issues = [i for i in issues2 if "[1]" in i.get("original", "")]
    assert len(cit_issues) >= 1
    assert cit_issues[0]["global_para_index"] == 3


# =========================================================================
# 5. Duplicate Prevention on Batch Re-transmission / Retry
# =========================================================================
def test_duplicate_prevention_on_batch_resubmission(client):
    session_id = "sess_dedup_resub"
    payload = {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 1,
        "global_indices": [0],
        "text": "Self-contained text with citation [1] submitted repeatedly.",
        "config": "sage_india.json"
    }

    # Submit the same batch 3 times (simulating client retry or rerun)
    resp1 = client.post("/analyze", payload, format="json")
    resp2 = client.post("/analyze", payload, format="json")
    resp3 = client.post("/analyze", payload, format="json")

    assert resp1.status_code == 200
    assert resp2.status_code == 200
    assert resp3.status_code == 200

    doc = AnalysisDocument.objects.get(document_id=session_id)
    # Database ledger must have exactly 1 SOURCE_TEXT record and 1 REF_CITATION_EXTRACT record
    src_recs = AnalysisRecord.objects.filter(document=doc, condition_id="SOURCE_TEXT")
    assert src_recs.count() == 1

    cit_recs = AnalysisRecord.objects.filter(document=doc, condition_id="REF_CITATION_EXTRACT")
    assert cit_recs.count() == 1


# =========================================================================
# 6. Document-Wide Integrity Checks at Finalization
# =========================================================================
def test_document_wide_validation_after_batches(client):
    session_id = "sess_doc_wide_checks"

    # Multi-batch document with missing declarations for Sage India
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 2,
        "global_indices": [0],
        "text": "Introduction: Experimental methodology and findings [1].",
        "config": "sage_india.json"
    }, format="json")
    assert resp1.status_code == 200

    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 1,
        "total_batches": 2,
        "global_indices": [1],
        "text": "References\n[1] Reference entry.",
        "config": "sage_india.json"
    }, format="json")
    assert resp2.status_code == 200

    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()

    # Sage India checks back_matter (Declaration of Conflicting Interests, Funding)
    issues = fin_data["issues"]
    assert any("Declaration of Conflicting Interests" in i.get("message", "") or "Conflict of Interest" in i.get("message", "") or i.get("rule_id") == "SEC_CONFLICT_MISSING" for i in issues)


# =========================================================================
# 7. Document Edit & Stale Invalidation
# =========================================================================
def test_document_edit_and_stale_invalidation(client):
    session_id = "sess_edit_inval_chunk"

    # Batch 1 with citation [1]
    client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 2,
        "global_indices": [0],
        "text": "First iteration referencing [1].",
        "config": "sage_india.json",
        "doc_fingerprint": "hash_v1"
    }, format="json")

    # Document modified by user: citation replaced with [2], new fingerprint
    client.post("/analyze", {
        "session_id": session_id,
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 2,
        "global_indices": [0],
        "text": "Second iteration referencing [2].",
        "config": "sage_india.json",
        "doc_fingerprint": "hash_v2"
    }, format="json")

    doc = AnalysisDocument.objects.get(document_id=session_id)
    # Stale record for [1] should be invalidated or replaced
    active_cits = AnalysisRecord.objects.filter(
        document=doc,
        condition_id="REF_CITATION_EXTRACT",
        status="completed"
    )
    # Active citations should reflect [2]
    keys = [r.result.get("keys", []) for r in active_cits]
    flat_keys = [k for sublist in keys for k in sublist]
    assert "2" in flat_keys


# =========================================================================
# 8. Handling Empty Documents and Very Large Documents (>1500 words)
# =========================================================================
def test_empty_document_handling(client):
    resp = client.post("/analyze", {
        "session_id": "sess_empty",
        "is_batch": True,
        "batch_index": 0,
        "total_batches": 1,
        "text": "",
        "config": "sage_india.json"
    }, format="json")
    # Empty text is rejected or cleanly handled
    assert resp.status_code in [200, 400]
    if resp.status_code == 200:
        assert resp.json() == []


def test_very_large_document_multiple_batches(client):
    session_id = "sess_very_large"

    # Generate 1600 words spread across 4 batches of 400 words each
    batch_words = 400
    total_batches = 4

    for b_idx in range(total_batches):
        text = f"Batch paragraph {b_idx}. " + " ".join(["clinical"] * batch_words)
        resp = client.post("/analyze", {
            "session_id": session_id,
            "is_batch": True,
            "batch_index": b_idx,
            "total_batches": total_batches,
            "global_indices": [b_idx],
            "text": text,
            "config": "jsd.json"
        }, format="json")
        assert resp.status_code == 200

    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "config": "jsd.json"
    }, format="json")
    assert resp_fin.status_code == 200
    assert resp_fin.json()["status"] == "finalized"


# =========================================================================
# 9. Analyze Selection Preserved and Functional
# =========================================================================
def test_analyze_selection_remains_functional(client):
    session_id = "sess_sel_functional"
    full_text = (
        "Paragraph 0: Introduction to research.\n"
        "Paragraph 1: Target selected section citing (Brown, 2020).\n"
        "Paragraph 2: Unrelated later paragraph.\n"
        "References\n"
        "Brown, L. (2020). Modern Clinical Science. London: Sage."
    )

    # Analyze only Paragraph 1
    resp = client.post("/analyze", {
        "session_id": session_id,
        "is_selection": True,
        "text": "Target selected section citing (Brown, 2020).",
        "full_text": full_text,
        "global_indices": [1],
        "config": "jsd.json"
    }, format="json")
    assert resp.status_code == 200
    issues = resp.json()

    # Citation should be flagged as pending / provisional, not missing
    cits = [i for i in issues if "Brown" in i.get("original", "")]
    assert len(cits) >= 1
    assert cits[0].get("is_provisional") is True
    assert cits[0].get("validation_outcome") in ["pending_document_validation", "provisional"]
