import os
import json
import pytest
import django
from unittest.mock import MagicMock, patch

# Ensure Django settings are configured
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from journal_engine.dom import Paragraph, Run, DocumentDOM
from journal_engine.language.handlers import GeminiLLMHandler
from journal_engine.tracking.tracker import (
    AnalysisTracker,
    compute_content_hash,
    compute_document_fingerprint,
)
from api_app.models import AnalysisDocument, AnalysisRecord


@pytest.fixture(autouse=True)
def clean_db():
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()
    yield
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()


def create_paragraph(pid: str, text: str) -> Paragraph:
    return Paragraph(id=pid, text=text, runs=[Run(text=text)], style_name="Normal", docx_para_index=0)


# =========================================================================
# Test A: First analysis
# Upload a document that has never been analysed.
# Confirm that all applicable conditions are sent for analysis.
# Confirm that results are saved to the database and can be exported to JSON.
# =========================================================================
def test_scenario_a_first_analysis():
    doc_id = "doc_test_a"
    AnalysisTracker.get_or_create_document(
        document_id=doc_id,
        file_fingerprint="fingerprint_a",
        title="Doc A"
    )

    p1 = create_paragraph("p1", "The experimental results shows a significant discrepancy in values.")
    p2 = create_paragraph("p2", "All samples were measured at room temperature.")

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = json.dumps([
        {
            "id": "p1",
            "revised_text": "The experimental results show a significant discrepancy in values.",
            "explanation": "Subject-verb agreement correction: shows -> show.",
            "author_query_type": None,
        }
    ])
    mock_client.models.generate_content.return_value = mock_response

    handler = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v1"
    )
    handler.client = mock_client

    results = handler.apply_batch([p1, p2])

    # 1. Confirm API called once for the batch
    assert mock_client.models.generate_content.call_count == 1
    # 2. Check returned results
    p1_results = [r for p, r in results if p.id == "p1"][0]
    assert len(p1_results) == 1
    assert p1_results[0].rule_id == "LANG_GEMINI_AI"

    # 3. Check records saved to database
    records = AnalysisRecord.objects.filter(document__document_id=doc_id)
    assert records.count() == 2  # Both p1 and p2 tracked
    p1_rec = records.get(paragraph_id="p1")
    assert p1_rec.status == "completed"
    assert len(p1_rec.result["rule_results"]) == 1

    # 4. Confirm JSON export works
    exported = AnalysisTracker.export_analysis_json(doc_id)
    assert exported["document_id"] == doc_id
    assert exported["schema_version"] == "1.0"
    assert exported["total_records"] == 2


# =========================================================================
# Test B: Repeated analysis
# Analyse the same unchanged document again.
# Confirm that valid completed checks are reused.
# Confirm that unnecessary AI API calls are avoided (0 API calls).
# =========================================================================
def test_scenario_b_repeated_analysis():
    doc_id = "doc_test_b"
    AnalysisTracker.get_or_create_document(
        document_id=doc_id,
        file_fingerprint="fingerprint_b",
        title="Doc B"
    )

    p1 = create_paragraph("p1", "The experimental results shows a significant discrepancy in values.")

    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = json.dumps([
        {
            "id": "p1",
            "revised_text": "The experimental results show a significant discrepancy in values.",
            "explanation": "Subject-verb agreement correction.",
            "author_query_type": None,
        }
    ])
    mock_client.models.generate_content.return_value = mock_response

    handler = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v1"
    )
    handler.client = mock_client

    # First run -> 1 API call
    handler.apply_batch([p1])
    assert mock_client.models.generate_content.call_count == 1

    # Reset mock counter
    mock_client.models.generate_content.reset_mock()

    # Second run on unchanged document -> 0 API calls, reused from DB
    results_2 = handler.apply_batch([p1])
    assert mock_client.models.generate_content.call_count == 0

    p1_res = results_2[0][1]
    assert len(p1_res) == 1
    assert p1_res[0].corrected == "The experimental results show a significant discrepancy in values."


# =========================================================================
# Test C: Missing condition
# Add or enable a condition that has not been checked previously.
# Confirm that only the missing condition is analysed.
# =========================================================================
def test_scenario_c_missing_condition():
    doc_id = "doc_test_c"
    AnalysisTracker.get_or_create_document(doc_id, "fingerprint_c")

    p1 = create_paragraph("p1", "This is an important paragraph in the manuscript.")
    p1_hash = compute_content_hash(p1.text)

    # Condition 1: APA7_AUTHOR_FORMAT already completed
    doc = AnalysisDocument.objects.get(document_id=doc_id)
    AnalysisRecord.objects.create(
        document=doc,
        paragraph_id="p1",
        condition_id="APA7_AUTHOR_FORMAT",
        condition_version="1.0",
        content_hash=p1_hash,
        status="completed",
        result={"passed": True}
    )

    # Condition 2: GEMINI_CLARITY_REVIEW (not checked yet)
    mock_client = MagicMock()
    mock_response = MagicMock()
    mock_response.text = "[]"
    mock_client.models.generate_content.return_value = mock_response

    handler = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v1"
    )
    handler.client = mock_client

    handler.apply_batch([p1])

    # Only GEMINI_CLARITY_REVIEW was executed, APA7_AUTHOR_FORMAT remained intact
    assert mock_client.models.generate_content.call_count == 1
    rec_clarity = AnalysisRecord.objects.get(document=doc, condition_id="GEMINI_CLARITY_REVIEW")
    assert rec_clarity.status == "completed"
    rec_apa = AnalysisRecord.objects.get(document=doc, condition_id="APA7_AUTHOR_FORMAT")
    assert rec_apa.status == "completed"


# =========================================================================
# Test D: Edited paragraph
# Change the text of one paragraph.
# Confirm that affected checks are rerun.
# Confirm that unaffected results are preserved only when safe.
# =========================================================================
def test_scenario_d_edited_paragraph():
    doc_id = "doc_test_d"
    AnalysisTracker.get_or_create_document(doc_id, "fingerprint_d")

    p1 = create_paragraph("p1", "First paragraph unchanged text with good words.")
    p2 = create_paragraph("p2", "Second paragraph original sentence with a problem.")

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value.text = "[]"

    handler = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v1"
    )
    handler.client = mock_client

    # First analysis of both paragraphs -> 1 batch API call
    handler.apply_batch([p1, p2])
    assert mock_client.models.generate_content.call_count == 1

    # Edit p2 only
    p2_edited = create_paragraph("p2", "Second paragraph has been heavily modified now.")

    mock_client.models.generate_content.reset_mock()
    handler.apply_batch([p1, p2_edited])

    # Should run API call only for p2_edited; p1 was cached
    assert mock_client.models.generate_content.call_count == 1
    # Check that prompt only contained p2
    call_args = mock_client.models.generate_content.call_args[1]["contents"]
    assert "First paragraph unchanged" not in call_args
    assert "Second paragraph has been heavily modified" in call_args


# =========================================================================
# Test E: Changed condition version
# Change a condition's rules or prompt version.
# Confirm that its outdated results are invalidated and reanalysed.
# =========================================================================
def test_scenario_e_changed_condition_version():
    doc_id = "doc_test_e"
    AnalysisTracker.get_or_create_document(doc_id, "fingerprint_e")
    p1 = create_paragraph("p1", "Valid paragraph content analyzed by older prompt version.")

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value.text = "[]"

    handler_v1 = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v1"
    )
    handler_v1.client = mock_client
    handler_v1.apply_batch([p1])
    assert mock_client.models.generate_content.call_count == 1

    # Upgraded prompt / condition version
    mock_client.models.generate_content.reset_mock()
    handler_v2 = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v2"  # New version!
    )
    handler_v2.client = mock_client
    handler_v2.apply_batch([p1])

    # Outdated clarity-v1 is not reused; re-analysis triggered
    assert mock_client.models.generate_content.call_count == 1


# =========================================================================
# Test F: Document-wide validation
# Modify a citation or reference.
# Confirm that citation-reference matching is rerun when its document-wide dependencies change.
# =========================================================================
def test_scenario_f_document_wide_validation():
    doc_id = "doc_test_f"
    AnalysisTracker.get_or_create_document(doc_id, "fingerprint_f")

    doc_refs_initial = ["Smith et al. (2020) JSD.", "Taylor (2019) Research."]
    dep_hash_1 = compute_content_hash(" ".join(doc_refs_initial))

    # Record document-wide citation matching condition
    AnalysisTracker.record_completed_batch(
        document_id=doc_id,
        batch_items=[{"id": "doc_ref_check", "text": "all citations and references"}],
        results_by_id={"doc_ref_check": [{"check": "REF_CITATION_MATCHING", "status": "Passed"}]},
        condition_id="REF_CITATION_MATCHING",
        condition_version="1.0",
        scope="document",
        dependency_hash=dep_hash_1,
    )

    # 1. Lookup with unchanged dependencies -> Cache HIT
    c_map, missing = AnalysisTracker.lookup_cached_records(
        document_id=doc_id,
        items=[{"id": "doc_ref_check", "text": "all citations and references"}],
        condition_id="REF_CITATION_MATCHING",
        condition_version="1.0",
        scope="document",
        dependency_hash=dep_hash_1,
    )
    assert "doc_ref_check" in c_map
    assert len(missing) == 0

    # 2. Add/modify a reference -> Dependency hash changes
    doc_refs_modified = ["Smith et al. (2020) JSD.", "Taylor (2019) Research.", "NewRef (2025)."]
    dep_hash_2 = compute_content_hash(" ".join(doc_refs_modified))

    # Lookup with modified dependencies -> Cache MISS
    c_map2, missing2 = AnalysisTracker.lookup_cached_records(
        document_id=doc_id,
        items=[{"id": "doc_ref_check", "text": "all citations and references"}],
        condition_id="REF_CITATION_MATCHING",
        condition_version="1.0",
        scope="document",
        dependency_hash=dep_hash_2,
    )
    assert "doc_ref_check" not in c_map2
    assert len(missing2) == 1


# =========================================================================
# Test G: Interrupted run
# Simulate a failure after some chunks have completed.
# Resume the analysis.
# Confirm that completed chunks are reused and only incomplete or invalid work is retried.
# =========================================================================
def test_scenario_g_interrupted_run():
    doc_id = "doc_test_g"
    AnalysisTracker.get_or_create_document(doc_id, "fingerprint_g")

    # Create 15 paragraphs (batch 1: 10 paras, batch 2: 5 paras)
    paras = [create_paragraph(f"p_{i}", f"Paragraph text number {i} with several test words.") for i in range(15)]

    mock_client = MagicMock()
    # Batch 1 succeeds, Batch 2 throws an API error
    mock_client.models.generate_content.side_effect = [
        MagicMock(text="[]"),  # Batch 1 success
        Exception("503 Service Unavailable / Rate Limit"), # Batch 2 attempt 1
        Exception("503 Service Unavailable / Rate Limit"), # Batch 2 attempt 2
        Exception("503 Service Unavailable / Rate Limit"), # Batch 2 attempt 3
    ]

    handler = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v1"
    )
    handler.client = mock_client

    with patch("time.sleep", return_value=None):
        handler.apply_batch(paras)

    # Batch 1 (p_0 to p_9) is marked completed
    completed_recs = AnalysisRecord.objects.filter(document__document_id=doc_id, status="completed")
    assert completed_recs.count() == 10
    # Batch 2 (p_10 to p_14) recorded as failed
    failed_recs = AnalysisRecord.objects.filter(document__document_id=doc_id, status="failed")
    assert failed_recs.count() == 5

    # Resume analysis!
    mock_client.models.generate_content.reset_mock()
    mock_client.models.generate_content.side_effect = [
        MagicMock(text="[]")  # Batch 2 now succeeds
    ]

    with patch("time.sleep", return_value=None):
        handler.apply_batch(paras)

    # Only 1 API call made (for batch 2: p_10 to p_14)
    assert mock_client.models.generate_content.call_count == 1
    # All 15 paragraphs now completed
    assert AnalysisRecord.objects.filter(document__document_id=doc_id, status="completed").count() == 15


# =========================================================================
# Test H: Selected-text analysis
# Analyse a selected portion of a previously analysed document.
# Confirm that only valid matching results are reused and missing checks are performed.
# =========================================================================
def test_scenario_h_selected_text_analysis():
    doc_id = "doc_test_h"
    AnalysisTracker.get_or_create_document(doc_id, "fingerprint_h")

    p1 = create_paragraph("p1", "First paragraph in whole document with substantial text.")
    p2 = create_paragraph("p2", "Second paragraph in whole document with substantial text.")

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value.text = "[]"

    handler = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v1"
    )
    handler.client = mock_client

    # Entire document analyzed initially
    handler.apply_batch([p1, p2])
    assert mock_client.models.generate_content.call_count == 1

    # User selects ONLY p1 in the Word Add-in:
    mock_client.models.generate_content.reset_mock()
    handler.apply_batch([p1])
    # Exact match for p1 exists -> 0 API calls!
    assert mock_client.models.generate_content.call_count == 0

    # User selects newly typed text p3:
    p3 = create_paragraph("p3", "Brand new selection not present in previous analysis.")
    mock_client.models.generate_content.reset_mock()
    handler.apply_batch([p1, p3])
    # Calls API only for p3
    assert mock_client.models.generate_content.call_count == 1


# =========================================================================
# Test I: Revised document
# Upload a revised copy with some unchanged and some modified paragraphs.
# Verify that the system safely reuses results only when content identity,
# condition version, and dependencies permit it.
# =========================================================================
def test_scenario_i_revised_document():
    # v1
    v1_id = "doc_v1"
    AnalysisTracker.get_or_create_document(v1_id, "fp_v1")
    p1 = create_paragraph("p1", "Unchanged paragraph text across document versions.")
    p2 = create_paragraph("p2", "Paragraph version 1 that will be rewritten.")

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value.text = "[]"

    handler_v1 = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=v1_id,
        condition_version="clarity-v1"
    )
    handler_v1.client = mock_client
    handler_v1.apply_batch([p1, p2])

    # Export analysis from v1 and import into revised document v2
    v1_json = AnalysisTracker.export_analysis_json(v1_id)
    v2_id = "doc_v2"
    v1_json["document_id"] = v2_id
    v1_json["document_version"] = "fp_v2"
    imported_count = AnalysisTracker.import_analysis_json(v1_json)
    assert imported_count == 2

    # Now run analysis on v2: p1 unchanged, p2 revised
    p2_revised = create_paragraph("p2", "Paragraph version 2 rewritten completely differently.")

    mock_client.models.generate_content.reset_mock()
    handler_v2 = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=v2_id,
        condition_version="clarity-v1"
    )
    handler_v2.client = mock_client
    handler_v2.apply_batch([p1, p2_revised])

    # Only p2_revised should trigger API call; p1 was safely reused via content hash!
    assert mock_client.models.generate_content.call_count == 1
    call_args = mock_client.models.generate_content.call_args[1]["contents"]
    assert "Unchanged paragraph text" not in call_args
    assert "Paragraph version 2 rewritten" in call_args


# =========================================================================
# Test J: Concurrent requests
# Start overlapping analysis requests for the same document and conditions.
# Verify that duplicate work and conflicting result writes are prevented or safely handled.
# =========================================================================
def test_scenario_j_concurrent_requests():
    import threading

    doc_id = "doc_test_j"
    AnalysisTracker.get_or_create_document(doc_id, "fingerprint_j")
    paras = [create_paragraph(f"p_{i}", f"Concurrent paragraph test data {i} for stress test.") for i in range(10)]

    mock_client = MagicMock()
    mock_client.models.generate_content.return_value.text = "[]"

    handler = GeminiLLMHandler(
        target_language="uk",
        api_key="mock_key",
        document_id=doc_id,
        condition_version="clarity-v1"
    )
    handler.client = mock_client

    errors = []

    def worker():
        try:
            handler.apply_batch(paras)
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # Confirm no database integrity or concurrency errors occurred
    assert len(errors) == 0
    # Exactly 10 unique records exist in DB
    assert AnalysisRecord.objects.filter(document__document_id=doc_id).count() == 10
