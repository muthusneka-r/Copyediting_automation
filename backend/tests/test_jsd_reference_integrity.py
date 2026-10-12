import os
import pytest
import django
from rest_framework.test import APIClient

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from api_app.models import AnalysisDocument, AnalysisRecord
from journal_engine.tracking.tracker import AnalysisTracker
from journal_engine.checkers.jsd_references import (
    RULE_ID_JSD_REF,
    parse_jsd_citations,
    parse_jsd_reference_entry,
    check_jsd_reference_ordering,
    validate_jsd_document_references,
    is_math_or_syntax_false_positive,
)
from journal_engine.checkers.references import ReferencesChecker
from journal_engine.dom import DocumentDOM, Paragraph, Run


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
# 1. Parsing and Citation Extraction Tests
# =========================================================================
def test_parse_jsd_citations_parenthetical_and_narrative():
    text = (
        "Early dermatological findings (Smith, 2020) and later investigations "
        "by Bacelar-Nicolau et al. (2023) confirmed the prognosis. "
        "Multiple authors agree on the protocol (Holst, 2022; IAU, 2024b)."
    )
    cits = parse_jsd_citations(text, page_number=1, para_index=0)
    assert len(cits) == 4

    c1 = next(c for c in cits if c["author"] == "Smith")
    assert c1["year"] == "2020"
    assert c1["form"] == "parenthetical"

    c2 = next(c for c in cits if c["author"] == "Bacelar-Nicolau")
    assert c2["year"] == "2023"
    assert c2["has_et_al"] is True
    assert c2["form"] == "narrative"

    c3 = next(c for c in cits if c["author"] == "Holst")
    assert c3["year"] == "2022"

    c4 = next(c for c in cits if "iau" in c["author"].lower())
    assert c4["year"] == "2024b"


def test_jsd_bracketed_numeric_citation_flagged_as_discrepancy():
    """In JSD APA 7 style, numeric citations like [1] violate Author-Date format."""
    text = "The surgical technique was described previously [1] and evaluated in [2, 3]."
    cits = parse_jsd_citations(text, page_number=2, para_index=1)
    numeric_cits = [c for c in cits if c["type"] == "numeric_discrepancy"]
    assert len(numeric_cits) == 2
    assert numeric_cits[0]["raw"] == "[1]"
    assert numeric_cits[1]["raw"] == "[2, 3]"

    issues, stats = validate_jsd_document_references(
        citations=cits,
        bibliography_texts=[],
        completeness="complete",
        bib_status="not_detected"
    )
    disc_issues = [i for i in issues if i["classification"] == "DISCREPANCY" and i["original"] == "[1]"]
    assert len(disc_issues) == 1
    assert disc_issues[0]["rule_id"] == RULE_ID_JSD_REF
    assert "Author-Date format" in disc_issues[0]["message"]


def test_jsd_ampersand_and_and_rules():
    """Parenthetical must use '&', Narrative must use 'and'."""
    text_paren = "Surgical outcomes were documented (Miller and Davis, 2021)."
    text_narr = "Miller & Davis (2021) demonstrated surgical efficacy."

    cits_paren = parse_jsd_citations(text_paren, page_number=1)
    assert cits_paren[0]["uses_spelled_and"] is True

    cits_narr = parse_jsd_citations(text_narr, page_number=1)
    assert cits_narr[0]["uses_ampersand_in_narrative"] is True

    issues, _ = validate_jsd_document_references(
        citations=cits_paren + cits_narr,
        bibliography_texts=["Miller, A., & Davis, B. (2021). Surgical outcomes."],
        completeness="complete",
        bib_status="detected"
    )
    paren_issues = [i for i in issues if i["original"] == "(Miller and Davis, 2021)"]
    assert len(paren_issues) == 1
    assert paren_issues[0]["classification"] == "DISCREPANCY"
    assert paren_issues[0]["corrected"] == "(Miller & Davis, 2021)"

    narr_issues = [i for i in issues if i["original"] == "Miller & Davis (2021)"]
    assert len(narr_issues) == 1
    assert narr_issues[0]["classification"] == "DISCREPANCY"
    assert narr_issues[0]["corrected"] == "Miller and Davis (2021)"


# =========================================================================
# 2. False Positive Avoidance Tests
# =========================================================================
def test_jsd_false_positive_rejection():
    """Equations, mathematical intervals, coordinates, and list numbers must not be treated as citations."""
    math_text = (
        "The interval was restricted to [0, 1] and [-1, 1]. "
        "We set array value arr[0] = 5 and coordinate (0, 1). "
        r"Here x = 5 \in S is defined. "
        "See (Figure 1) and (Table 2) for the details. "
        "The steps were: (1) sanitize, (2) incise, (3) suture."
    )
    cits = parse_jsd_citations(math_text, page_number=1)
    assert len(cits) == 0


# =========================================================================
# 3. Reference List Formatting and Ordering Tests
# =========================================================================
def test_jsd_reference_entry_parsing_and_ampersand_requirement():
    """Reference entry requires '&' before final author and publication year in parentheses."""
    ref_valid = "Smith, J. A., & Jones, B. C. (2020). Advances in surgical dermatology. JSD, 10(2), 1-10."
    parsed_valid = parse_jsd_reference_entry(ref_valid)
    assert parsed_valid["first_author"] == "Smith"
    assert parsed_valid["year"] == "2020"
    assert parsed_valid["has_year_in_parens"] is True
    assert parsed_valid["uses_spelled_and"] is False

    ref_invalid = "Smith, J. A. and Jones, B. C. (2020). Advances in surgical dermatology."
    parsed_invalid = parse_jsd_reference_entry(ref_invalid)
    assert parsed_invalid["uses_spelled_and"] is True

    issues, _ = validate_jsd_document_references(
        citations=[],
        bibliography_texts=[ref_invalid],
        completeness="complete",
        bib_status="detected"
    )
    amp_issue = next((i for i in issues if "ampersand ('&')" in i["message"]), None)
    assert amp_issue is not None
    assert amp_issue["rule_id"] == RULE_ID_JSD_REF
    assert amp_issue["classification"] == "DISCREPANCY"
    assert amp_issue["corrected"] == "Smith, J. A., & Jones, B. C. (2020). Advances in surgical dermatology."


def test_jsd_reference_alphabetical_ordering():
    """Bibliography entries must be alphabetically ordered by first author surname."""
    refs = [
        "Williams, R. (2021). Wound care protocols.",
        "Adams, K. (2019). Dermatological surgery fundamentals.",
    ]
    issues, _ = validate_jsd_document_references(
        citations=[],
        bibliography_texts=refs,
        completeness="complete",
        bib_status="detected"
    )
    order_issue = next((i for i in issues if "alphabetical order" in i["message"]), None)
    assert order_issue is not None
    assert order_issue["rule_id"] == RULE_ID_JSD_REF
    assert order_issue["classification"] == "DISCREPANCY"
    assert "Adams" in order_issue["message"]


# =========================================================================
# 4. Consistency & Classification Tests: MATCHED, CONFIRMED_MISSING,
#    DISCREPANCY, PROVISIONAL, EXTRA_REFERENCE
# =========================================================================
def test_jsd_citation_reference_matching_and_discrepancy():
    citations = [
        {"type": "author_year", "form": "parenthetical", "author": "Smith", "year": "2020", "raw": "(Smith, 2020)", "page_number": 1},
        {"type": "author_year", "form": "parenthetical", "author": "Taylor", "year": "2018", "raw": "(Taylor, 2018)", "page_number": 2},
        {"type": "author_year", "form": "parenthetical", "author": "Unknown", "year": "2022", "raw": "(Unknown, 2022)", "page_number": 3},
    ]
    bib = [
        "Smith, J. (2020). Surgical excision techniques.",
        "Taylor, M. (2019). Clinical dermatology updates.",
        "Zimmerman, P. (2015). History of skin surgery.",
    ]

    issues, stats = validate_jsd_document_references(
        citations=citations,
        bibliography_texts=bib,
        completeness="complete",
        bib_status="detected"
    )

    # 1. Smith (2020) matches Smith (2020) -> MATCHED
    assert stats["matched_citations"] == 1

    # 2. Taylor (2018) matches Taylor author, but year is 2019 in ref -> DISCREPANCY
    taylor_issue = next(i for i in issues if i["original"] == "(Taylor, 2018)")
    assert taylor_issue["classification"] == "DISCREPANCY"
    assert taylor_issue["rule_id"] == RULE_ID_JSD_REF
    assert taylor_issue["corrected"] == "(Taylor, 2019)"

    # 3. Unknown (2022) is not in ref list and doc is complete -> CONFIRMED_MISSING
    unknown_issue = next(i for i in issues if i["original"] == "(Unknown, 2022)")
    assert unknown_issue["classification"] == "CONFIRMED_MISSING"
    assert unknown_issue["severity"] == "Error"
    assert unknown_issue["page_number"] == 3

    # 4. Zimmerman (2015) is in bib but never cited -> EXTRA_REFERENCE
    extra_issue = next(i for i in issues if "Zimmerman" in i["original"])
    assert extra_issue["classification"] == "EXTRA_REFERENCE"
    assert extra_issue["rule_id"] == RULE_ID_JSD_REF


def test_jsd_provisional_classification_for_incomplete_document():
    """Incomplete documents must classify unmatched citations as PROVISIONAL, not CONFIRMED_MISSING."""
    citations = [
        {"type": "author_year", "form": "parenthetical", "author": "Johnson", "year": "2021", "raw": "(Johnson, 2021)", "page_number": 1}
    ]
    # Page 1 submitted, references section on later pages not yet processed
    issues, stats = validate_jsd_document_references(
        citations=citations,
        bibliography_texts=[],
        completeness="incomplete",
        bib_status="not_detected"
    )
    assert stats["provisional_citations"] == 1
    assert stats["missing_citations"] == 0

    prov_issue = next(i for i in issues if i["original"] == "(Johnson, 2021)")
    assert prov_issue["classification"] == "PROVISIONAL"
    assert prov_issue["is_provisional"] is True
    assert prov_issue["severity"] == "Warning"


# =========================================================================
# 5. ReferencesChecker DOM Plugin Integration Tests
# =========================================================================
def test_references_checker_jsd_integration():
    """ReferencesChecker with JSD profile must yield CE_REFERENCE_INTEGRITY_001 issues."""
    checker = ReferencesChecker()
    dom = DocumentDOM()

    # Add body paragraphs
    dom.raw_paragraphs.append(Paragraph(
        id="p1",
        text="A study by (Smith, 2020) and another report [1] gave insights.",
        runs=[Run(text="A study by (Smith, 2020) and another report [1] gave insights.")],
        source="body",
        docx_para_index=0,
        style_name="Normal"
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2",
        text="Furthermore, (Taylor, 2018) presented alternative methods.",
        runs=[Run(text="Furthermore, (Taylor, 2018) presented alternative methods.")],
        source="body",
        docx_para_index=1,
        style_name="Normal"
    ))

    # Add reference list: note Taylor has year 2019 (discrepancy)
    dom.back_matter.references.append("Smith, J. (2020). Excisions in dermatology.")
    dom.back_matter.references.append("Taylor, B. (2019). Alternative methods.")

    profile = {"publisher": "JSD Journal", "reference_style": "APA 7"}
    issues = checker.check(dom, profile)

    jsd_issues = [i for i in issues if i.rule_id == RULE_ID_JSD_REF]
    assert len(jsd_issues) >= 2

    # Verify numeric citation [1] flagged under CE_REFERENCE_INTEGRITY_001
    num_issue = next(i for i in jsd_issues if i.original == "[1]")
    assert num_issue.validation_outcome == "discrepancy"

    # Verify year discrepancy for Taylor flagged under CE_REFERENCE_INTEGRITY_001
    taylor_issue = next(i for i in jsd_issues if "(Taylor, 2018)" in i.original)
    assert taylor_issue.validation_outcome == "discrepancy"
    assert taylor_issue.corrected == "(Taylor, 2019)"


# =========================================================================
# 6. End-to-End API / Multi-Batch Cross-Page Session Tests
# =========================================================================
def test_jsd_multi_batch_cross_page_lifecycle(client):
    """
    Validates cross-page matching across multi-batch submissions with finalization:
    - Page 1 has citation (Smith, 2020) and (Missing, 2023)
    - Page 2 has references section containing Smith (2020) and Uncited (2019)
    - Before finalization, citations on Page 1 are PROVISIONAL.
    - After Page 2 arrives and session is finalized:
      - (Smith, 2020) is MATCHED.
      - (Missing, 2023) is CONFIRMED_MISSING.
      - Uncited (2019) is EXTRA_REFERENCE.
    """
    session_id = "sess_jsd_cross_page_001"

    # Step 1: Submit Page 1 with JSD config
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1_p1",
        "total_pages_expected": 2,
        "text": "Observations recorded in (Smith, 2020) and challenged by (Missing, 2023).",
        "config": "jsd.json"
    }, format="json")
    assert resp1.status_code == 200

    # Intermediate check: before page 2, citations should be PROVISIONAL
    p1_issues = resp1.data if isinstance(resp1.data, list) else resp1.data.get("issues", [])
    jsd_p1 = [i for i in p1_issues if i.get("rule_id") == RULE_ID_JSD_REF]
    assert len(jsd_p1) >= 2
    assert all(i.get("classification") == "PROVISIONAL" or i.get("validation_outcome") == "provisional" for i in jsd_p1)

    # Step 2: Submit Page 2 containing References
    p2_text = (
        "References\n"
        "Smith, J. (2020). Comprehensive surgical dermatology. JSD, 1(1), 10-20.\n"
        "Uncited, A. (2019). Unrelated experimental paper."
    )
    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 2,
        "page_end": 2,
        "batch_id": "b2_p2",
        "total_pages_expected": 2,
        "text": p2_text,
        "config": "jsd.json"
    }, format="json")
    assert resp2.status_code == 200

    # Step 3: Finalize Session
    fin_resp = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "jsd.json"
    }, format="json")
    assert fin_resp.status_code == 200
    fin_data = fin_resp.data

    assert fin_data["status"] == "finalized"
    assert fin_data["completeness"] == "complete"
    assert fin_data["bibliography_status"] == "detected"
    assert fin_data["doc_stats"]["matched_citations"] == 1
    assert fin_data["doc_stats"]["missing_citations"] == 1
    assert fin_data["doc_stats"]["extra_references"] == 1

    fin_issues = fin_data["issues"]

    # (Missing, 2023) must be CONFIRMED_MISSING
    missing_issue = next(i for i in fin_issues if i.get("original") == "(Missing, 2023)")
    assert missing_issue["rule_id"] == RULE_ID_JSD_REF
    assert missing_issue["classification"] == "CONFIRMED_MISSING"
    assert missing_issue["severity"] == "Error"
    assert missing_issue["is_provisional"] is False

    # Uncited (2019) must be EXTRA_REFERENCE
    extra_issue = next(i for i in fin_issues if "Uncited" in i.get("original", ""))
    assert extra_issue["rule_id"] == RULE_ID_JSD_REF
    assert extra_issue["classification"] == "EXTRA_REFERENCE"


def test_jsd_stale_invalidation_on_page_edit(client):
    """Resubmission of edited page replaces old citations without leftover stale findings."""
    session_id = "sess_jsd_edit_invalidation"

    # Page 1 submitted with (Flawed, 2010)
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1_v1",
        "total_pages_expected": 2,
        "text": "Discussion references (Flawed, 2010).",
        "config": "jsd.json"
    }, format="json")
    assert resp1.status_code == 200

    # User corrects text on Page 1 to (Smith, 2020)
    resp1_rev = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1_v2",
        "total_pages_expected": 2,
        "text": "Discussion references (Smith, 2020).",
        "config": "jsd.json"
    }, format="json")
    assert resp1_rev.status_code == 200

    # Submit Page 2 with References
    client.post("/analyze", {
        "session_id": session_id,
        "page_start": 2,
        "page_end": 2,
        "batch_id": "b2_p2",
        "total_pages_expected": 2,
        "text": "References\nSmith, J. (2020). Surgical excision techniques.",
        "config": "jsd.json"
    }, format="json")

    fin_resp = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "jsd.json"
    }, format="json")
    assert fin_resp.status_code == 200
    fin_data = fin_resp.data

    # (Flawed, 2010) must NOT appear anywhere in finalized issues
    assert not any("(Flawed, 2010)" in i.get("original", "") for i in fin_data["issues"])
    # (Smith, 2020) was matched, so zero missing citations
    assert fin_data["doc_stats"]["missing_citations"] == 0
    assert fin_data["doc_stats"]["matched_citations"] == 1
