"""
backend/tests/test_jsd_article_structure_tagging.py

Comprehensive test suite verifying JSD_ARTICLE_STRUCTURE_TAGGING_001
for all required tagging conventions:
- <AType>  Article type (Editorial, Book Review, Case Study, etc.)
- <AT>     Article title
- <Auth>   Authors
- <Affl>   Affiliations
- <Corresp> Corresponding author
- <ES> and </ES>  Executive Summary boundaries (Optional)
- <Abs> and </Abs> Abstract boundaries
- <Epigraph> Epigraph boundaries for quote at body start (Optional)
- <Level A> First-level heading (ALL CAPS)
- <Level B> Second-level heading
- <Level C> Third-level heading
- <BQ> and </BQ> Block quotation boundaries
- <Ack>    Acknowledgements heading
- <Ref>    References heading
"""

import pytest
from journal_engine.checkers.jsd_tagging import JSDTaggingChecker, RULE_ID_JSD_STRUCTURE_TAG
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.core.transformer import DocumentTransformer


@pytest.fixture
def checker():
    return JSDTaggingChecker()


@pytest.fixture
def jsd_profile():
    return {
        "publisher": "JSD Journal",
        "tagging_standard": "JSD_MANUAL_TAGGING_LIST",
        "block_quote_threshold_words": 45
    }


# =========================================================================
# 1. Individual Tag Tests: Front Matter Elements
# =========================================================================

def test_tag_atype_editorial_and_case_study(checker, jsd_profile):
    """Verifies <AType> detects Editorial, Case Study, Book Review, etc."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="Editorial", source="body", docx_para_index=0,
        style_name="Normal", runs=[Run(text="Editorial")]
    ))
    dom.front_matter.title = "Current Developments in Dermatology"
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="Current Developments in Dermatology", source="body",
        docx_para_index=1, style_name="Title", runs=[Run(text="Current Developments in Dermatology")]
    ))

    issues = checker.check(dom, jsd_profile)
    atype_issue = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<AType>"), None)
    assert atype_issue is not None
    assert atype_issue.corrected == "<AType>Editorial"
    assert atype_issue.status == "Fail"


def test_tag_article_title(checker, jsd_profile):
    """Verifies <AT> detects untagged article title."""
    dom = DocumentDOM()
    dom.front_matter.title = "Advances in Mohs Micrographic Surgery"
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="Advances in Mohs Micrographic Surgery", source="body",
        docx_para_index=0, style_name="Title", runs=[Run(text="Advances in Mohs Micrographic Surgery")]
    ))

    issues = checker.check(dom, jsd_profile)
    at_issue = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<AT>"), None)
    assert at_issue is not None
    assert at_issue.corrected == "<AT>Advances in Mohs Micrographic Surgery"


def test_tag_authors(checker, jsd_profile):
    """Verifies <Auth> tags author lines in front matter."""
    dom = DocumentDOM()
    dom.front_matter.title = "Surgical Outcomes"
    dom.front_matter.authors = ["Jane Doe", "John Smith"]
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Surgical Outcomes", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Surgical Outcomes")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="Authors: Jane Doe, John Smith", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="Authors: Jane Doe, John Smith")]
    ))

    issues = checker.check(dom, jsd_profile)
    auth_issue = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<Auth>"), None)
    assert auth_issue is not None
    assert auth_issue.corrected == "<Auth>Jane Doe, John Smith"


def test_tag_affiliations_repeated(checker, jsd_profile):
    """Verifies <Affl> tags multiple affiliation lines."""
    dom = DocumentDOM()
    dom.front_matter.authors = ["Jane Doe", "John Smith"]
    dom.front_matter.affiliations = [
        "1 Department of Dermatology, University Hospital",
        "2 School of Medicine, Oxford University"
    ]
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Surgical Outcomes", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Surgical Outcomes")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="<Auth>Jane Doe, John Smith", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="<Auth>Jane Doe, John Smith")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text="1 Department of Dermatology, University Hospital", source="body", docx_para_index=2,
        style_name="Normal", runs=[Run(text="1 Department of Dermatology, University Hospital")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text="2 School of Medicine, Oxford University", source="body", docx_para_index=3,
        style_name="Normal", runs=[Run(text="2 School of Medicine, Oxford University")]
    ))

    issues = checker.check(dom, jsd_profile)
    affl_issues = [i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<Affl>"]
    assert len(affl_issues) == 2
    assert affl_issues[0].corrected == "<Affl>1 Department of Dermatology, University Hospital"
    assert affl_issues[1].corrected == "<Affl>2 School of Medicine, Oxford University"


def test_tag_correspondence(checker, jsd_profile):
    """Verifies <Corresp> tags corresponding author details."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Title", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Title")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="Correspondence: Dr Jane Doe, Email: jane@example.com", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="Correspondence: Dr Jane Doe, Email: jane@example.com")]
    ))

    issues = checker.check(dom, jsd_profile)
    corresp_issue = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<Corresp>"), None)
    assert corresp_issue is not None
    assert corresp_issue.corrected == "<Corresp>Correspondence: Dr Jane Doe, Email: jane@example.com"


# =========================================================================
# 2. Executive Summary (<ES> / </ES>) Tests (Optional vs Present)
# =========================================================================

def test_executive_summary_absent_does_not_flag(checker, jsd_profile):
    """Verifies that when an Executive Summary is absent, it is NOT required."""
    dom = DocumentDOM()
    dom.front_matter.title = "Standard Article"
    dom.front_matter.abstract = "This is a regular abstract with no executive summary."
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Standard Article", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Standard Article")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="<Abs>This is a regular abstract with no executive summary.</Abs>", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="<Abs>This is a regular abstract with no executive summary.</Abs>")]
    ))

    issues = checker.check(dom, jsd_profile)
    # MUST NOT flag any <ES> issues
    assert not any(i.context in ("<ES>", "</ES>") for i in issues)


def test_executive_summary_present_single_para(checker, jsd_profile):
    """Verifies <ES> and </ES> boundary tagging on single-paragraph executive summary."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Policy Report", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Policy Report")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="Executive Summary: This report outlines guidelines for clinical governance.", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="Executive Summary: This report outlines guidelines for clinical governance.")]
    ))

    issues = checker.check(dom, jsd_profile)
    es_issue = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<ES>"), None)
    assert es_issue is not None
    assert es_issue.corrected.startswith("<ES>")
    assert es_issue.corrected.endswith("</ES>")


def test_executive_summary_present_multi_para(checker, jsd_profile):
    """Verifies <ES> on opening paragraph and </ES> on closing paragraph."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Special Report", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Special Report")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="Executive Summary", source="body", docx_para_index=1,
        style_name="Heading 1", runs=[Run(text="Executive Summary")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text="Here is the comprehensive summary of clinical findings.", source="body", docx_para_index=2,
        style_name="Normal", runs=[Run(text="Here is the comprehensive summary of clinical findings.")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text="Introduction", source="body", docx_para_index=3,
        style_name="Heading 1", is_heading=True, heading_level=1, runs=[Run(text="Introduction")]
    ))

    issues = checker.check(dom, jsd_profile)
    es_start = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<ES>"), None)
    es_end = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "</ES>"), None)
    assert es_start is not None and es_start.para_index == 1
    assert es_start.corrected == "<ES>Executive Summary"
    assert es_end is not None and es_end.para_index == 2
    assert es_end.corrected.endswith("</ES>")


# =========================================================================
# 3. Abstract (<Abs> / </Abs>) Tests
# =========================================================================

def test_abstract_boundaries(checker, jsd_profile):
    """Verifies <Abs> and </Abs> boundaries on untagged abstract."""
    dom = DocumentDOM()
    dom.front_matter.abstract = "Background: Skin lesions require prompt excision. Methods: Retrospective study."
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="Background: Skin lesions require prompt excision. Methods: Retrospective study.", source="body",
        docx_para_index=0, style_name="Normal", runs=[Run(text="Background: Skin lesions require prompt excision. Methods: Retrospective study.")]
    ))

    issues = checker.check(dom, jsd_profile)
    abs_issue = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<Abs>"), None)
    assert abs_issue is not None
    assert abs_issue.corrected.startswith("<Abs>")
    assert abs_issue.corrected.endswith("</Abs>")


# =========================================================================
# 4. Epigraph vs Block Quote Distinction Tests
# =========================================================================

def test_epigraph_absent_does_not_flag(checker, jsd_profile):
    """Verifies that when an epigraph is absent, it is NOT required."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Skin Cancers", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Skin Cancers")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="<Abs>Abstract text.</Abs>", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="<Abs>Abstract text.</Abs>")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text="<Level A>INTRODUCTION", source="body", docx_para_index=2,
        style_name="Heading 1", is_heading=True, heading_level=1, runs=[Run(text="<Level A>INTRODUCTION")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text="Dermatological conditions represent a major healthcare burden.", source="body", docx_para_index=3,
        style_name="Normal", runs=[Run(text="Dermatological conditions represent a major healthcare burden.")]
    ))

    issues = checker.check(dom, jsd_profile)
    # MUST NOT flag <Epigraph> when absent
    assert not any(i.context == "<Epigraph>" for i in issues)


def test_epigraph_at_beginning_of_main_body(checker, jsd_profile):
    """Verifies quotation at start of main body is tagged as <Epigraph>."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Medicine and Ethics", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Medicine and Ethics")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="<Abs>Abstract text.</Abs>", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="<Abs>Abstract text.</Abs>")]
    ))
    # Epigraph placed right before the first Level A heading
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text='"Cure sometimes, treat often, comfort always." — Hippocrates', source="body", docx_para_index=2,
        style_name="Quote", runs=[Run(text='"Cure sometimes, treat often, comfort always." — Hippocrates')]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text="<Level A>INTRODUCTION", source="body", docx_para_index=3,
        style_name="Heading 1", is_heading=True, heading_level=1, runs=[Run(text="<Level A>INTRODUCTION")]
    ))

    issues = checker.check(dom, jsd_profile)
    epi_issue = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<Epigraph>"), None)
    assert epi_issue is not None
    assert epi_issue.corrected.startswith("<Epigraph>")
    # Must NOT flag as an ordinary block quote
    assert not any(i.context == "<BQ>" for i in issues)


def test_block_quote_in_body_distinguished_from_epigraph(checker, jsd_profile):
    """Verifies that quotes inside subsequent body text are tagged as <BQ>...</BQ>."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Surgical Education", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Surgical Education")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="<Abs>Abstract text.</Abs>", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="<Abs>Abstract text.</Abs>")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text="<Level A>INTRODUCTION", source="body", docx_para_index=2,
        style_name="Heading 1", is_heading=True, heading_level=1, runs=[Run(text="<Level A>INTRODUCTION")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text="First introductory paragraph discussing surgical methods.", source="body", docx_para_index=3,
        style_name="Normal", runs=[Run(text="First introductory paragraph discussing surgical methods.")]
    ))
    # Block quote occurring later in the body
    dom.raw_paragraphs.append(Paragraph(
        id="p5", text="The operative field was meticulously cleared to demonstrate the underlying neural anatomical landmarks before proceeding to resection.",
        source="body", docx_para_index=4, style_name="Block Quote",
        runs=[Run(text="The operative field was meticulously cleared to demonstrate the underlying neural anatomical landmarks before proceeding to resection.")]
    ))

    issues = checker.check(dom, jsd_profile)
    # Must flag <BQ>, not <Epigraph>
    bq_issue = next((i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG and i.context == "<BQ>"), None)
    assert bq_issue is not None
    assert bq_issue.corrected.startswith("<BQ>")
    assert bq_issue.corrected.endswith("</BQ>")
    assert not any(i.context == "<Epigraph>" for i in issues)


# =========================================================================
# 5. Heading Levels (<Level A>, <Level B>, <Level C>) & Ordinary Text Rejection
# =========================================================================

def test_heading_levels_a_b_c(checker, jsd_profile):
    """Verifies headings 1, 2, and 3 are tagged with Level A (ALL CAPS), Level B, and Level C."""
    dom = DocumentDOM()
    # Front matter
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Clinical Trial", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Clinical Trial")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="<Abs>Abstract text.</Abs>", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="<Abs>Abstract text.</Abs>")]
    ))
    # Headings
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text="Methods", source="body", docx_para_index=2,
        style_name="Heading 1", is_heading=True, heading_level=1, runs=[Run(text="Methods")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text="Patient Selection", source="body", docx_para_index=3,
        style_name="Heading 2", is_heading=True, heading_level=2, runs=[Run(text="Patient Selection")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p5", text="Inclusion Criteria", source="body", docx_para_index=4,
        style_name="Heading 3", is_heading=True, heading_level=3, runs=[Run(text="Inclusion Criteria")]
    ))

    issues = checker.check(dom, jsd_profile)
    la = next((i for i in issues if i.context == "<Level A>"), None)
    lb = next((i for i in issues if i.context == "<Level B>"), None)
    lc = next((i for i in issues if i.context == "<Level C>"), None)

    assert la is not None
    assert la.corrected == "<Level A>METHODS"  # In JSD style, Level A is ALL CAPS
    assert lb is not None
    assert lb.corrected == "<Level B>Patient Selection"
    assert lc is not None
    assert lc.corrected == "<Level C>Inclusion Criteria"


def test_reject_ordinary_paragraphs_and_list_items_as_headings(checker, jsd_profile):
    """Guards against false positives on ordinary paragraphs, list items, and captions."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Title", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Title")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="<Abs>Abstract</Abs>", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="<Abs>Abstract</Abs>")]
    ))
    # Ordinary body paragraph (short sentence, must NOT be tagged as heading)
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text="We observed significant recovery.", source="body", docx_para_index=2,
        style_name="Normal", is_heading=False, runs=[Run(text="We observed significant recovery.")]
    ))
    # List item (must NOT be tagged as heading)
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text="1. Biopsy completed within 24 hours.", source="body", docx_para_index=3,
        style_name="List Bullet", is_heading=False, is_list_item=True,
        runs=[Run(text="1. Biopsy completed within 24 hours.")]
    ))
    # Caption (must NOT be tagged as heading)
    dom.raw_paragraphs.append(Paragraph(
        id="p5", text="Figure 1: Histopathology cross-section.", source="body", docx_para_index=4,
        style_name="Caption", is_heading=False, runs=[Run(text="Figure 1: Histopathology cross-section.")]
    ))

    issues = checker.check(dom, jsd_profile)
    # Must NOT flag any of p3, p4, p5 as Level A, B, or C
    heading_issues = [i for i in issues if i.context in ("<Level A>", "<Level B>", "<Level C>")]
    assert len(heading_issues) == 0


# =========================================================================
# 6. Back Matter Titles: <Ack> and <Ref> Tests
# =========================================================================

def test_acknowledgements_and_references_headers(checker, jsd_profile):
    """Verifies <Ack> and <Ref> headings in back matter."""
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text="<AT>Title", source="body", docx_para_index=0,
        style_name="Title", runs=[Run(text="<AT>Title")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text="<Abs>Abstract text.</Abs>", source="body", docx_para_index=1,
        style_name="Normal", runs=[Run(text="<Abs>Abstract text.</Abs>")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text="Acknowledgements", source="body", docx_para_index=2,
        style_name="Heading 1", is_heading=True, runs=[Run(text="Acknowledgements")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text="We thank Dr Watson for clinical support.", source="body", docx_para_index=3,
        style_name="Normal", runs=[Run(text="We thank Dr Watson for clinical support.")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p5", text="References", source="body", docx_para_index=4,
        style_name="Heading 1", is_heading=True, runs=[Run(text="References")]
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p6", text="Smith, J. (2020). Dermatology Journal, 12(3), 45-50.", source="body", docx_para_index=5,
        style_name="Normal", is_reference=True, runs=[Run(text="Smith, J. (2020). Dermatology Journal, 12(3), 45-50.")]
    ))

    issues = checker.check(dom, jsd_profile)
    ack_issue = next((i for i in issues if i.context == "<Ack>"), None)
    ref_issue = next((i for i in issues if i.context == "<Ref>"), None)

    assert ack_issue is not None
    assert ack_issue.corrected == "<Ack>Acknowledgements"
    assert ref_issue is not None
    assert ref_issue.corrected == "<Ref>References"
    # Ensure individual reference item (p6) is NOT tagged with <Ref>
    assert not any(i.para_index == 5 for i in issues)


# =========================================================================
# 7. Already-Tagged Documents (Zero Duplicate Issues)
# =========================================================================

def test_already_tagged_document_clean(checker, jsd_profile):
    """Verifies that a fully tagged document produces zero structure tagging issues."""
    dom = DocumentDOM()
    dom.raw_paragraphs.extend([
        Paragraph(id="p0", text="<AType>Research Article", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="<AType>Research Article")]),
        Paragraph(id="p1", text="<AT>Surgical Innovations in Dermatology", source="body", docx_para_index=1, style_name="Title", runs=[Run(text="<AT>Surgical Innovations in Dermatology")]),
        Paragraph(id="p2", text="<Auth>JANE DOE, JOHN SMITH", source="body", docx_para_index=2, style_name="Normal", runs=[Run(text="<Auth>JANE DOE, JOHN SMITH")]),
        Paragraph(id="p3", text="<Affl>Department of Dermatology, Oxford University", source="body", docx_para_index=3, style_name="Normal", runs=[Run(text="<Affl>Department of Dermatology, Oxford University")]),
        Paragraph(id="p4", text="<Corresp>Correspondence: jane@oxford.ac.uk", source="body", docx_para_index=4, style_name="Normal", runs=[Run(text="<Corresp>Correspondence: jane@oxford.ac.uk")]),
        Paragraph(id="p5", text="<Abs>Background and findings summary.</Abs>", source="body", docx_para_index=5, style_name="Normal", runs=[Run(text="<Abs>Background and findings summary.</Abs>")]),
        Paragraph(id="p6", text="<Level A>INTRODUCTION", source="body", docx_para_index=6, style_name="Heading 1", is_heading=True, heading_level=1, runs=[Run(text="<Level A>INTRODUCTION")]),
        Paragraph(id="p7", text="Body text paragraph.", source="body", docx_para_index=7, style_name="Normal", runs=[Run(text="Body text paragraph.")]),
        Paragraph(id="p8", text="<BQ>Quotation text exceeding length threshold.</BQ>", source="body", docx_para_index=8, style_name="Quote", runs=[Run(text="<BQ>Quotation text exceeding length threshold.</BQ>")]),
        Paragraph(id="p9", text="<Ack>Acknowledgements", source="body", docx_para_index=9, style_name="Heading 1", is_heading=True, runs=[Run(text="<Ack>Acknowledgements")]),
        Paragraph(id="p10", text="<Ref>References", source="body", docx_para_index=10, style_name="Heading 1", is_heading=True, runs=[Run(text="<Ref>References")]),
    ])
    dom.front_matter.title = "Surgical Innovations in Dermatology"
    dom.front_matter.authors = ["JANE DOE", "JOHN SMITH"]
    dom.front_matter.affiliations = ["Department of Dermatology, Oxford University"]
    dom.front_matter.abstract = "Background and findings summary."

    issues = checker.check(dom, jsd_profile)
    structure_issues = [i for i in issues if i.rule_id == RULE_ID_JSD_STRUCTURE_TAG]
    assert len(structure_issues) == 0


# =========================================================================
# 8. Transformer Auto-Fix Integration
# =========================================================================

def test_transformer_applies_jsd_structure_tags():
    """Verifies DocumentTransformer applies corrections generated by JSD_ARTICLE_STRUCTURE_TAGGING_001."""
    dom = DocumentDOM()
    dom.raw_paragraphs.extend([
        Paragraph(id="p1", text="Research Article", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="Research Article")]),
        Paragraph(id="p2", text="Modern Melanoma Therapies", source="body", docx_para_index=1, style_name="Title", runs=[Run(text="Modern Melanoma Therapies")]),
        Paragraph(id="p3", text="Abstract text summarizing clinical findings.", source="body", docx_para_index=2, style_name="Normal", runs=[Run(text="Abstract text summarizing clinical findings.")]),
    ])
    dom.front_matter.title = "Modern Melanoma Therapies"
    dom.front_matter.abstract = "Abstract text summarizing clinical findings."

    checker = JSDTaggingChecker()
    profile = {"publisher": "JSD Journal", "tagging_standard": "JSD_MANUAL_TAGGING_LIST"}
    issues = checker.check(dom, profile)

    transformer = DocumentTransformer()
    applied = transformer.apply_transformations(dom, issues, profile)

    assert any(a["action"] == "Generated JSD Tag: <AType>" for a in applied)
    assert any(a["action"] == "Generated JSD Tag: <AT>" for a in applied)
    assert any(a["action"] == "Generated JSD Tag: <Abs>" for a in applied)

    assert dom.raw_paragraphs[0].text == "<AType>Research Article"
    assert dom.raw_paragraphs[1].text == "<AT>Modern Melanoma Therapies"
    assert dom.raw_paragraphs[2].text == "<Abs>Abstract text summarizing clinical findings.</Abs>"
