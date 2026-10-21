"""
test_unisc_cross_page_citations_e2e.py

End-to-end verification of UniSC cross-page citation and reference validation
using the real document-session, batch-analysis (/analyze), and finalization (/finalize)
production workflows, asserting on both persisted database records and API responses.
"""
import os
import pytest
import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from rest_framework.test import APIClient
from api_app.models import AnalysisDocument, AnalysisRecord


@pytest.fixture(autouse=True)
def clean_db():
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()
    yield
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()


@pytest.fixture
def client():
    return APIClient()


def test_unisc_numeric_citation_cross_batch_resolution(client):
    """
    Test:
    1. Pages 1-2 contain numeric citation [1] and genuinely unmatched [99].
       Initial batch analysis flags both as provisional (pending full-document validation).
    2. Batch 2 (pages 30-31) submitted with intermediate courseware text.
    3. Batch 3 (pages 59-60) submitted with matching bibliography for [1].
    4. Finalization resolves citation [1] while genuinely unmatched citation [99]
       transitions to a confirmed missing-reference finding.
    5. Database records and API response verified.
    """
    session_id = "unisc_cross_page_sess_01"
    config = "unisc_risepoint.json"

    # Batch 1: Pages 1-2 with citations [1] and [99]
    b1_text = (
        "Module 1.1 Introductory Concepts\n"
        "Advanced educational research frameworks [1] indicate that active participation "
        "improves student engagement across digital learning environments [99]."
    )
    resp1 = client.post("/analyze", {
        "text": b1_text,
        "session_id": session_id,
        "batch_id": "b1",
        "page_start": 1,
        "page_end": 2,
        "total_pages_expected": 60,
        "config": config,
        "target_language": "uk"
    }, format="json")

    assert resp1.status_code == 200
    data1 = resp1.json()

    # Verify provisional status in Batch 1 response
    cits_b1 = [i for i in data1 if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]
    assert len(cits_b1) >= 2
    for c in cits_b1:
        assert c.get("is_provisional") is True
        assert c.get("validation_outcome") in ("provisional", "pending_document_validation")

    # Verify database records persisted for Batch 1
    recs_b1 = AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT"
    )
    assert recs_b1.count() >= 2
    raw_cits = [r.result.get("raw") for r in recs_b1]
    assert "[1]" in raw_cits
    assert "[99]" in raw_cits

    # Batch 2: Pages 3-58 (intermediate courseware content covering up to page 58)
    b2_text = (
        "Activity: Reviewing Case Studies\n"
        "Students will evaluate practical applications of the curriculum model across modules."
    )
    resp2 = client.post("/analyze", {
        "text": b2_text,
        "session_id": session_id,
        "batch_id": "b2",
        "page_start": 3,
        "page_end": 58,
        "total_pages_expected": 60,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp2.status_code == 200

    # Batch 3: Pages 59-60 with bibliography entry for [1] only
    b3_text = (
        "References\n"
        "[1] Smith, J. (2020). Engineering Foundations and Digital Pedagogy. Brisbane: UniSC Press."
    )
    resp3 = client.post("/analyze", {
        "text": b3_text,
        "session_id": session_id,
        "batch_id": "b3",
        "page_start": 59,
        "page_end": 60,
        "total_pages_expected": 60,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp3.status_code == 200

    # Verify bibliography persisted
    bib_recs = AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_BIBLIOGRAPHY_EXTRACT"
    )
    assert bib_recs.count() >= 1

    # Finalize document session
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 60,
        "config": config
    }, format="json")

    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()

    # Citation [1] must be matched and resolved (not present in missing reference issues)
    fin_issues = fin_data.get("issues", [])
    missing_issues = [i for i in fin_issues if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]

    matched_in_missing = [i for i in missing_issues if i.get("original") == "[1]"]
    assert len(matched_in_missing) == 0, f"Citation [1] should be resolved, but found: {matched_in_missing}"

    # Unmatched citation [99] must remain as confirmed missing reference
    unmatched_99 = [i for i in missing_issues if i.get("original") == "[99]"]
    assert len(unmatched_99) == 1, f"Expected [99] to be confirmed missing, got: {missing_issues}"
    assert unmatched_99[0]["validation_outcome"] == "confirmed_missing"
    assert unmatched_99[0]["severity"] == "Error"
    assert unmatched_99[0]["is_provisional"] is False

    # Verify doc_stats
    stats = fin_data.get("doc_stats", {})
    assert stats.get("matched_citations") == 1
    assert stats.get("missing_citations") == 1


def test_unisc_bibliography_before_citation(client):
    """
    Test: Bibliography batch arrives before the citation batch.
    Validates that finalization correctly reconciles citations regardless
    of submission order.
    """
    session_id = "unisc_cross_page_sess_02"
    config = "unisc_risepoint.json"

    # Step 1: Submit Bibliography batch first (Pages 50-51)
    bib_text = (
        "References\n"
        "[1] Harrison, P. (2021). Systems Architecture and Design. Brisbane: UniSC."
    )
    resp1 = client.post("/analyze", {
        "text": bib_text,
        "session_id": session_id,
        "batch_id": "batch_bib",
        "page_start": 50,
        "page_end": 51,
        "total_pages_expected": 51,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp1.status_code == 200

    # Step 2: Submit Citation batch second (Pages 1-49)
    cite_text = (
        "Module 3.2 System Components\n"
        "Recent architectural models [1] highlight decoupled service integration."
    )
    resp2 = client.post("/analyze", {
        "text": cite_text,
        "session_id": session_id,
        "batch_id": "batch_cite",
        "page_start": 1,
        "page_end": 49,
        "total_pages_expected": 51,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp2.status_code == 200

    # Finalize
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 51,
        "config": config
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()

    # Citation [1] must be matched and resolved
    fin_issues = fin_data.get("issues", [])
    missing_issues = [i for i in fin_issues if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]
    assert len(missing_issues) == 0

    stats = fin_data.get("doc_stats", {})
    assert stats.get("matched_citations") == 1
    assert stats.get("missing_citations") == 0


def test_unisc_idempotent_repeated_batches_and_repeated_finalization(client):
    """
    Test: Re-submitting identical batches and invoking finalization multiple times
    must be completely idempotent and not create duplicate records or findings.
    """
    session_id = "unisc_cross_page_sess_03"
    config = "unisc_risepoint.json"

    batch_text = (
        "Module 1.1 Foundations\n"
        "Foundational principles [1] were established early."
    )
    payload = {
        "text": batch_text,
        "session_id": session_id,
        "batch_id": "b1",
        "page_start": 1,
        "page_end": 1,
        "total_pages_expected": 2,
        "config": config,
        "target_language": "uk"
    }

    # Submit batch once
    resp1 = client.post("/analyze", payload, format="json")
    assert resp1.status_code == 200

    # Re-submit identical batch
    resp2 = client.post("/analyze", payload, format="json")
    assert resp2.status_code == 200

    # Check database records count: citation record must not be duplicated
    cits = AnalysisRecord.objects.filter(
        document__document_id=session_id,
        condition_id="REF_CITATION_EXTRACT"
    )
    assert cits.count() == 1

    # Finalize once
    fin1 = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": config
    }, format="json")
    assert fin1.status_code == 200
    data_fin1 = fin1.json()

    # Finalize twice
    fin2 = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": config
    }, format="json")
    assert fin2.status_code == 200
    data_fin2 = fin2.json()

    # Issues count must be identical
    assert len(data_fin1.get("issues", [])) == len(data_fin2.get("issues", []))


def test_unisc_incomplete_document_keeps_provisional(client):
    """
    Test: When document completeness is partial (expected 10 pages, only pages 1-2 submitted),
    unmatched citations must remain provisional and NOT be incorrectly confirmed as missing.
    """
    session_id = "unisc_cross_page_sess_04"
    config = "unisc_risepoint.json"

    b1_text = (
        "Module 1.1 Overview\n"
        "A key study [1] discussed these principles."
    )
    resp = client.post("/analyze", {
        "text": b1_text,
        "session_id": session_id,
        "batch_id": "b1",
        "page_start": 1,
        "page_end": 2,
        "total_pages_expected": 10,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp.status_code == 200

    # Finalize with expected 10 pages
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 10,
        "config": config
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()

    assert fin_data.get("completeness") == "incomplete"
    issues = fin_data.get("issues", [])
    c_issues = [i for i in issues if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]

    # All unmatched citations must be provisional/unresolved, NEVER confirmed missing
    for ci in c_issues:
        assert ci.get("is_provisional") is True
        assert ci.get("validation_outcome") != "confirmed_missing"


def test_unisc_author_date_citation_cross_batch_resolution(client):
    """
    Test: APA 7 author-date citations cross-batch resolution in UniSC.
    (Williams, 2022) is resolved by bibliography on page 20.
    (Taylor, 2019) is genuinely missing and confirmed.
    """
    session_id = "unisc_cross_page_sess_05"
    config = "unisc_risepoint.json"

    # Batch 1: Pages 1-18 with citations
    b1_text = (
        "Module 2.1 Research Methodology\n"
        "Recent pedagogical literature (Williams, 2022) demonstrates that blended learning "
        "improves student outcomes, whereas earlier models (Taylor, 2019) were less comprehensive."
    )
    resp1 = client.post("/analyze", {
        "text": b1_text,
        "session_id": session_id,
        "batch_id": "b1",
        "page_start": 1,
        "page_end": 18,
        "total_pages_expected": 20,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp1.status_code == 200

    # Batch 2: Pages 19-20 with references
    b2_text = (
        "References\n"
        "Williams, R. (2022). Higher Education Pedagogies. Sunshine Coast: UniSC Press."
    )
    resp2 = client.post("/analyze", {
        "text": b2_text,
        "session_id": session_id,
        "batch_id": "b2",
        "page_start": 19,
        "page_end": 20,
        "total_pages_expected": 20,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp2.status_code == 200

    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 20,
        "config": config
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()

    missing_issues = [i for i in fin_data.get("issues", []) if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]

    # Williams, 2022 matched and resolved
    williams_missing = [i for i in missing_issues if "Williams" in i.get("original", "")]
    assert len(williams_missing) == 0

    # Taylor, 2019 confirmed missing
    taylor_missing = [i for i in missing_issues if "Taylor" in i.get("original", "")]
    assert len(taylor_missing) == 1
    assert taylor_missing[0]["validation_outcome"] == "confirmed_missing"
    assert taylor_missing[0]["is_provisional"] is False

    stats = fin_data.get("doc_stats", {})
    assert stats.get("matched_citations") == 1
    assert stats.get("missing_citations") == 1


def test_unisc_instructional_prose_negative_tests(client):
    """
    Regression Test (Requirement 5):
    Negative tests verifying that ordinary instructional prose containing parentheses,
    quoted phrases, and references to templates is NEVER classified as MISSING_REFERENCE_INFORMATION
    or CE_REFERENCE_INTEGRITY_001, either in selection mode, batch analysis, or full-document finalization.
    """
    exact_sentence = (
        "Put in-page component content into a single-cell table (as shown in the templates below) "
        "to make it clear which content relates to the component."
    )
    other_instructional_sentences = [
        "Use comments to read guiding information and refer to the 'Module Template' (see guidelines on the portal).",
        "Review the storyboard structure (e.g. check cell alignments and component headings) before publishing.",
        "Ensure every activity includes clear learning outcomes (as outlined in the unit guide) and relevant multimedia.",
        "Include the phrase 'Refer to the Learning Guide' in each module overview (as specified in the template)."
    ]

    config = "unisc_risepoint.json"

    # 1. Test exact sentence and other instructional sentences in selection mode
    all_sentences = [exact_sentence] + other_instructional_sentences
    for text in all_sentences:
        resp_sel = client.post("/analyze", {
            "text": text,
            "is_selection": True,
            "config": config,
            "target_language": "uk"
        }, format="json")
        assert resp_sel.status_code == 200
        issues = resp_sel.json()
        ref_issues = [
            i for i in issues
            if i.get("rule_id") in ("MISSING_REFERENCE_INFORMATION", "CE_REFERENCE_INTEGRITY_001")
            or i.get("category") == "References"
        ]
        assert len(ref_issues) == 0, f"False positive reference issue on selection: '{text}' -> {ref_issues}"

    # 2. Test exact sentence and instructional prose in batch session mode through finalization
    session_id = "unisc_negative_prose_sess"
    b1_text = (
        "Module 6: Advanced Structural Methods\n"
        + "\n".join(all_sentences)
    )
    resp1 = client.post("/analyze", {
        "text": b1_text,
        "session_id": session_id,
        "batch_id": "b1",
        "page_start": 1,
        "page_end": 5,
        "total_pages_expected": 10,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp1.status_code == 200
    b1_issues = resp1.json()
    b1_ref_issues = [
        i for i in b1_issues
        if i.get("rule_id") in ("MISSING_REFERENCE_INFORMATION", "CE_REFERENCE_INTEGRITY_001")
    ]
    assert len(b1_ref_issues) == 0, f"Provisional reference issue on batch 1: {b1_ref_issues}"

    # Finalize without any bibliography (no genuine citations were present)
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 10,
        "config": config
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()
    fin_ref_issues = [
        i for i in fin_data.get("issues", [])
        if i.get("rule_id") in ("MISSING_REFERENCE_INFORMATION", "CE_REFERENCE_INTEGRITY_001")
    ]
    assert len(fin_ref_issues) == 0, f"Finalized reference issue on instructional prose: {fin_ref_issues}"


def test_unisc_frontmatter_reference_style_and_module_references_pipeline(client):
    """
    End-to-end regression test replicating the MEC701 Module 6-Test.docx scenario:
    - Frontmatter contains metadata: 'Reference style: < Harvard unless otherwise advised >'
    - Body contains instructional prose with parentheses ('Put in-page component content...')
    - Body contains genuine citation: Blazek (2015) and genuinely unmatched citation: (Unknown, 2024)
    - Heading: 'Module 6 references'
    - Bibliography contains Harvard entry: 'Blazek, J 2015, Computational Fluid Dynamics...'
    
    Verifies:
    1. Frontmatter 'Reference style:' does NOT prematurely trigger back-matter section.
    2. Instructional prose is NEVER flagged as MISSING_REFERENCE_INFORMATION.
    3. Matched citation Blazek (2015) is resolved.
    4. Genuinely unmatched citation (Unknown, 2024) transitions to confirmed missing.
    5. No duplicate findings during pending and final validation.
    """
    session_id = "unisc_mec701_pipeline_sess"
    config = "unisc_risepoint.json"

    # Batch 1: Front matter and courseware body
    b1_text = (
        "Learning Material Template\n"
        "Reference style: < Harvard unless otherwise advised >\n"
        "Activity: Review Computational Principles\n"
        "Put in-page component content into a single-cell table (as shown in the templates below) "
        "to make it clear which content relates to the component.\n"
        "As established by Blazek (2015), grid generation requires careful boundary definitions, "
        "although alternative approaches (Unknown, 2024) lack empirical verification."
    )
    resp1 = client.post("/analyze", {
        "text": b1_text,
        "session_id": session_id,
        "batch_id": "b1",
        "page_start": 1,
        "page_end": 10,
        "total_pages_expected": 25,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp1.status_code == 200
    b1_issues = resp1.json()

    # The single-cell sentence must NEVER be flagged as a missing reference
    sc_issues = [
        i for i in b1_issues
        if "single-cell" in i.get("original", "").lower()
        and i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"
    ]
    assert len(sc_issues) == 0

    # Genuine citations Blazek (2015) and Unknown (2024) should be provisional in Batch 1
    provisional_cits = [
        i for i in b1_issues
        if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"
    ]
    assert any("Blazek" in c.get("original", "") for c in provisional_cits)
    assert any("Unknown" in c.get("original", "") for c in provisional_cits)

    # Batch 2: Later page with Module 6 references
    b2_text = (
        "Module 6 references\n"
        "Blazek, J 2015, Computational Fluid Dynamics: Principles and Applications, 3rd edn, Butterworth-Heinemann, Oxford."
    )
    resp2 = client.post("/analyze", {
        "text": b2_text,
        "session_id": session_id,
        "batch_id": "b2",
        "page_start": 11,
        "page_end": 25,
        "total_pages_expected": 25,
        "config": config,
        "target_language": "uk"
    }, format="json")
    assert resp2.status_code == 200

    # Finalization
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 25,
        "config": config
    }, format="json")
    assert resp_fin.status_code == 200
    fin_data = resp_fin.json()
    missing_issues = [i for i in fin_data.get("issues", []) if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]

    # 1. Instructional prose sentence must NOT be in missing issues
    assert not any("single-cell" in i.get("original", "").lower() for i in missing_issues)

    # 2. Blazek (2015) is matched and resolved -> must NOT be in missing issues
    assert not any("Blazek" in i.get("original", "") for i in missing_issues)

    # 3. (Unknown, 2024) is genuinely missing -> confirmed missing
    unknown_issues = [i for i in missing_issues if "Unknown" in i.get("original", "")]
    assert len(unknown_issues) == 1
    assert unknown_issues[0]["validation_outcome"] == "confirmed_missing"
    assert unknown_issues[0]["is_provisional"] is False

    # 4. Check doc stats
    stats = fin_data.get("doc_stats", {})
    assert stats.get("matched_citations") == 1
    assert stats.get("missing_citations") == 1

