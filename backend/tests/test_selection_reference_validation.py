import os
import pytest
import django
from rest_framework.test import APIClient

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from api_app.models import AnalysisDocument, AnalysisRecord
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.checkers.references import ReferencesChecker
from journal_engine.checkers.jsd_references import (
    RULE_ID_JSD_REF,
    validate_jsd_document_references,
    parse_jsd_citations,
)


@pytest.fixture(autouse=True)
def clean_db():
    from django.conf import settings
    db_name = str(settings.DATABASES["default"]["NAME"])
    assert "test_db" in db_name or ":memory:" in db_name, f"Safety check: refusing to clean non-test db: {db_name}"
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()
    yield
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()


@pytest.fixture
def client():
    return APIClient()


# =========================================================================
# Scenario 1: Citation in selected text with its reference outside the selection
# =========================================================================
def test_selection_citation_reference_outside_selection(client):
    """
    When analyzing only selected paragraphs (e.g. UNESCO, 2020 and Holst, 2022),
    citations must NOT be classified as confirmed missing errors.
    They must be flagged as pending_document_validation with Info severity.
    """
    selected_text = (
        "Global educational frameworks (UNESCO, 2020) and dermatological practices "
        "described by (Holst, 2022) were examined in this study."
    )
    resp = client.post("/analyze", {
        "text": selected_text,
        "is_selection": True,
        "config": "jsd.json",
        "target_language": "uk"
    }, format="json")

    assert resp.status_code == 200
    data = resp.json()

    # Must contain pending validation issues, NOT confirmed errors or author queries
    ref_issues = [i for i in data if i.get("rule_id") == RULE_ID_JSD_REF]
    assert len(ref_issues) >= 2

    for iss in ref_issues:
        assert iss.get("validation_outcome") == "pending_document_validation"
        assert iss.get("classification") == "PENDING_DOCUMENT_VALIDATION"
        assert iss.get("severity") == "Info"
        assert iss.get("is_provisional") is True
        assert "Reference matching requires full-document analysis" in iss.get("message", "")
        # Must not be an error
        assert iss.get("severity") != "Error"

    # Confirm NO Author Queries were generated for provisional citations
    aq_issues = [i for i in data if i.get("rule_id") == "AUTHOR_QUERY" and any(k in i.get("message", "") for k in ["UNESCO", "Holst"])]
    assert len(aq_issues) == 0


# =========================================================================
# Scenario 2: Citation whose reference exists in the full document -> Matched
# =========================================================================
def test_full_document_validation_matches_citation(client):
    """
    When full-document analysis runs, in-text citations whose references exist
    in the complete bibliography are matched, producing no missing-reference error.
    """
    full_doc_text = (
        "Title of the Manuscript\n"
        "Author One\n"
        "Abstract: A complete study on surgical dermatology protocols.\n"
        "Keywords: dermatology, surgery, excision\n"
        "Global educational frameworks (UNESCO, 2020) and dermatological practices "
        "described by (Holst, 2022) were examined in this study.\n"
        "References\n"
        "Holst, J. (2022). Surgical protocols in dermatology. JSD, 12(3), 45-56.\n"
        "UNESCO. (2020). Global educational and healthcare monitoring report. Paris: UNESCO."
    )
    resp = client.post("/analyze", {
        "text": full_doc_text,
        "is_selection": False,
        "config": "jsd.json",
        "target_language": "uk"
    }, format="json")

    assert resp.status_code == 200
    data = resp.json()

    # UNESCO and Holst must be matched; NO missing reference issues
    missing_issues = [
        i for i in data
        if i.get("rule_id") == RULE_ID_JSD_REF
        and i.get("classification") == "CONFIRMED_MISSING"
    ]
    assert len(missing_issues) == 0

    # Ensure no provisional/pending issues remain in full-document validation
    pending_issues = [
        i for i in data
        if i.get("rule_id") == RULE_ID_JSD_REF
        and i.get("classification") == "PENDING_DOCUMENT_VALIDATION"
    ]
    assert len(pending_issues) == 0


# =========================================================================
# Scenario 3: Citation genuinely absent from complete reference list -> Flagged
# =========================================================================
def test_full_document_validation_flags_genuinely_missing(client):
    """
    When the full reference section is scanned, a citation genuinely absent
    from the reference list must be flagged as confirmed missing with Error severity.
    """
    full_doc_text = (
        "Title of the Manuscript\n"
        "Author One\n"
        "Abstract: A complete study on surgical dermatology protocols.\n"
        "Keywords: dermatology, surgery, excision\n"
        "Dermatological practices were described by (Holst, 2022), but another finding was noted by (Absent, 2019).\n"
        "References\n"
        "Holst, J. (2022). Surgical protocols in dermatology. JSD, 12(3), 45-56."
    )
    resp = client.post("/analyze", {
        "text": full_doc_text,
        "is_selection": False,
        "config": "jsd.json",
        "target_language": "uk"
    }, format="json")

    assert resp.status_code == 200
    data = resp.json()

    # (Absent, 2019) must be CONFIRMED_MISSING with Error severity
    missing_issues = [
        i for i in data
        if i.get("rule_id") == RULE_ID_JSD_REF
        and i.get("classification") == "CONFIRMED_MISSING"
    ]
    assert len(missing_issues) == 1
    assert "(Absent, 2019)" in missing_issues[0]["original"]
    assert missing_issues[0]["severity"] == "Error"
    assert missing_issues[0]["is_provisional"] is False


# =========================================================================
# Scenario 4: Partial analysis followed by full-document analysis -> Resolves
# =========================================================================
def test_partial_followed_by_full_document_analysis(client):
    """
    Step 1: Partial analysis on selected text produces pending_document_validation (Info).
    Step 2: Full document analysis on the manuscript resolves the citation cleanly.
    """
    # Step 1: Selected portion analysis
    sel_text = "Dermatological protocols follow (Holst, 2022)."
    resp1 = client.post("/analyze", {
        "text": sel_text,
        "is_selection": True,
        "config": "jsd.json",
        "target_language": "uk"
    }, format="json")
    assert resp1.status_code == 200
    p1_issues = resp1.json()
    holst_p1 = [i for i in p1_issues if i.get("rule_id") == RULE_ID_JSD_REF and "Holst" in i.get("original", "")]
    assert len(holst_p1) == 1
    assert holst_p1[0]["classification"] == "PENDING_DOCUMENT_VALIDATION"
    assert holst_p1[0]["severity"] == "Info"

    # Step 2: Full document analysis
    full_text = (
        "Manuscript Title\n"
        "Author Name\n"
        "Abstract: Full text abstract discussing dermatology and excisions.\n"
        "Keywords: dermatology, surgery, excisions\n"
        "Dermatological protocols follow (Holst, 2022).\n"
        "References\n"
        "Holst, J. (2022). Surgical protocols in dermatology. JSD, 12(3), 45-56."
    )
    resp2 = client.post("/analyze", {
        "text": full_text,
        "is_selection": False,
        "config": "jsd.json",
        "target_language": "uk"
    }, format="json")
    assert resp2.status_code == 200
    p2_issues = resp2.json()

    # Holst is now matched! No missing or pending error for Holst
    holst_p2 = [i for i in p2_issues if "Holst" in i.get("original", "") and i.get("rule_id") == RULE_ID_JSD_REF]
    assert len(holst_p2) == 0


# =========================================================================
# Scenario 5: Ambiguous and unparseable citations distinguished
# =========================================================================
def test_ambiguous_and_unparseable_citations_not_classified_as_missing():
    """
    Ambiguous citations (matching multiple reference entries) and unparseable citations
    must NOT be silently classified as CONFIRMED_MISSING.
    """
    # 1. Ambiguous citation: two Smith (2020) references in bibliography without suffixes (2020a, 2020b)
    citations = [
        {"type": "author_year", "form": "parenthetical", "author": "Smith", "year": "2020", "raw": "(Smith, 2020)", "page_number": 1}
    ]
    bib = [
        "Smith, A. (2020). First article on surgical dermatology.",
        "Smith, B. (2020). Second article on surgical dermatology.",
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
    assert "ambiguous" in ambig_issues[0]["message"].lower()

    # Must NOT be classified as CONFIRMED_MISSING
    missing_issues = [i for i in issues if i.get("classification") == "CONFIRMED_MISSING"]
    assert len(missing_issues) == 0

    # 2. Unparseable citation
    unparseable_cit = [
        {"type": "author_year", "form": "parenthetical", "author": "", "year": "", "raw": "( , )", "is_unparseable": True}
    ]
    issues_unp, _ = validate_jsd_document_references(
        citations=unparseable_cit,
        bibliography_texts=["Smith, A. (2020). Title."],
        completeness="complete",
        bib_status="detected"
    )
    unp_issues = [i for i in issues_unp if i.get("classification") == "UNPARSEABLE"]
    assert len(unp_issues) == 1
    assert unp_issues[0]["severity"] == "Warning"


# =========================================================================
# Scenario 6: Document edited after validation invalidates stale results
# =========================================================================
def test_document_edited_after_validation_invalidates_session(client):
    """
    Session tracking: When a page is re-submitted with edited text,
    stale records from the previous validation are invalidated.
    """
    session_id = "sess_edit_invalidation_scope"

    # Initial submission of page 1 with citation (OldAuthor, 2015)
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1_v1",
        "total_pages_expected": 2,
        "text": "Initial text cited (OldAuthor, 2015).",
        "config": "jsd.json"
    }, format="json")
    assert resp1.status_code == 200

    # Page 1 edited: OldAuthor removed, NewAuthor (2022) added
    resp1_edit = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1_v2",
        "total_pages_expected": 2,
        "text": "Corrected text cited (NewAuthor, 2022).",
        "config": "jsd.json"
    }, format="json")
    assert resp1_edit.status_code == 200

    # Submit Page 2 containing References for NewAuthor only
    client.post("/analyze", {
        "session_id": session_id,
        "page_start": 2,
        "page_end": 2,
        "batch_id": "b2_p2",
        "total_pages_expected": 2,
        "text": "References\nNewAuthor, C. (2022). Modern dermatology techniques.",
        "config": "jsd.json"
    }, format="json")

    fin_resp = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "jsd.json"
    }, format="json")
    assert fin_resp.status_code == 200
    fin_data = fin_resp.data

    # OldAuthor was invalidated upon edit, so it must NOT appear as missing
    assert not any("OldAuthor" in i.get("original", "") for i in fin_data["issues"])
    assert fin_data["doc_stats"]["matched_citations"] == 1
    assert fin_data["doc_stats"]["missing_citations"] == 0
