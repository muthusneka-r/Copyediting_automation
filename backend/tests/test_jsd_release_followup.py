import pytest
from journal_engine.dom import DocumentDOM, Paragraph, Run, FrontMatter, BackMatter
from journal_engine.core.models import Issue
from journal_engine.checkers.front_matter import FrontMatterChecker
from journal_engine.checkers.jsd_tagging import JSDTaggingChecker
from journal_engine.checkers.jsd_references import parse_jsd_reference_entry, validate_jsd_document_references
from journal_engine.checkers.style_conventions import StyleConventionsChecker
from journal_engine.rules.engine import RuleEngine
from journal_engine.core.orchestrator import EditorialOrchestrator
from journal_engine.core.rules_db import ProfileDB


def make_para(text: str, idx: int = 0, style: str = "Normal") -> Paragraph:
    return Paragraph(
        id=f"p_{idx}",
        text=text,
        docx_para_index=idx,
        style_name=style,
        runs=[Run(text=text)]
    )


def test_standalone_authors_label_not_tagged_as_author():
    """Verifies that standalone 'Authors:' or 'Author:' labels are never tagged with <Auth>."""
    dom = DocumentDOM()
    dom.raw_paragraphs = [
        make_para("Education for Sustainable Development", 0, "Title"),
        make_para("Authors: ", 1),
        make_para("Jane Doe (Oxford University)", 2),
        make_para("Abstract", 3, "Heading 1"),
        make_para("This study investigates transformative whole-institution education.", 4),
    ]
    dom.front_matter = FrontMatter(
        title="Education for Sustainable Development",
        authors=["Authors: ", "Jane Doe"],
        affiliations=["Oxford University"]
    )
    profile = ProfileDB.load_profile("jsd.json")

    # FrontMatterChecker must strip standalone "Authors:" from dom.front_matter.authors
    fm_checker = FrontMatterChecker()
    fm_issues = fm_checker.check(dom, profile)
    # The label "Authors:" should not be flagged for ALL CAPS
    assert not any(i.rule_id == "AUTHOR_CASE_UPPER" and "Authors" in i.original for i in fm_issues)

    # JSDTaggingChecker must not tag "Authors:" with <Auth>
    tag_checker = JSDTaggingChecker()
    tag_issues = tag_checker.check(dom, profile)

    auth_issues_p1 = [i for i in tag_issues if i.para_index == 1 and "<Auth>" in (i.context or "")]
    assert len(auth_issues_p1) == 0, f"Standalone label P[1] was incorrectly tagged with <Auth>: {auth_issues_p1}"

    # Valid author P[2] must be tagged with <Auth>
    auth_issues_p2 = [i for i in tag_issues if i.para_index == 2 and "<Auth>" in (i.context or "")]
    assert len(auth_issues_p2) == 1
    assert auth_issues_p2[0].corrected is not None
    assert "<Auth>" in auth_issues_p2[0].corrected


def test_acknowledgement_funding_paragraph_not_misclassified_as_affiliation():
    """Verifies that funding/acknowledgement text following <Ack> is not tagged as <Affl>."""
    dom = DocumentDOM()
    dom.raw_paragraphs = [
        make_para("Identifying Building Blocks", 0, "Title"),
        make_para("Jane Doe (Oxford University)", 1),
        make_para("Acknowledgement:", 2, "Heading 1"),
        make_para(
            "This literature review was made possible with funding from UNESCO and conducted at York University.",
            3
        ),
        make_para("Abstract", 4, "Heading 1"),
        make_para("Whole-institution approaches to education are investigated.", 5),
    ]
    dom.front_matter = FrontMatter(
        title="Identifying Building Blocks",
        authors=["Jane Doe"],
        affiliations=["Oxford University"]
    )
    dom.back_matter = BackMatter(
        acknowledgements="This literature review was made possible with funding from UNESCO and conducted at York University."
    )
    profile = ProfileDB.load_profile("jsd.json")

    tag_checker = JSDTaggingChecker()
    tag_issues = tag_checker.check(dom, profile)

    affl_issues_p3 = [i for i in tag_issues if i.para_index == 3 and "<Affl>" in (i.context or "")]
    assert len(affl_issues_p3) == 0, f"Funding paragraph P[3] was incorrectly tagged with <Affl>: {affl_issues_p3}"


def test_valid_author_and_affiliation_tagging_preserved():
    """Verifies that standard, legitimate authors and affiliations are correctly tagged."""
    dom = DocumentDOM()
    dom.raw_paragraphs = [
        make_para("Sustainable Futures in Education", 0, "Title"),
        make_para("Mark Ullrich", 1),
        make_para("Institute of Psychology, Goethe University Frankfurt", 2),
        make_para("Abstract", 3, "Heading 1"),
        make_para("An empirical analysis of transformative higher education practices.", 4),
    ]
    dom.front_matter = FrontMatter(
        title="Sustainable Futures in Education",
        authors=["Mark Ullrich"],
        affiliations=["Institute of Psychology, Goethe University Frankfurt"]
    )
    profile = ProfileDB.load_profile("jsd.json")

    tag_checker = JSDTaggingChecker()
    tag_issues = tag_checker.check(dom, profile)

    auth_issues = [i for i in tag_issues if i.para_index == 1 and "<Auth>" in (i.context or "")]
    assert len(auth_issues) == 1, "Valid author Mark Ullrich should receive <Auth> tag"

    affl_issues = [i for i in tag_issues if i.para_index == 2 and "<Affl>" in (i.context or "")]
    assert len(affl_issues) == 1, "Valid affiliation Goethe University Frankfurt should receive <Affl> tag"


def test_reference_ampersand_normalization_preserves_titles_containing_and():
    """Verifies that ampersand normalization only replaces 'and' in author lists, never inside titles."""
    test_references = [
        "Hanisch, S and Eirdosch, D. (2023). Behavioral Science and Education for Sustainable Development: Towards Metacognitive Competency. Sustainability, 15(9), 7413.",
        "Holst, J., Grund, J., and Brock, A. (2024). Whole Institution Approach: measurable and highly effective in empowering learners and educators for sustainability. Sustainability Science, 19(2), 57-69.",
        "Taylor, P. and Francis, G. (2021). Research and Practice in Higher Education. London: Sage.",
    ]

    issues, stats = validate_jsd_document_references(
        citations=[],
        bibliography_texts=test_references,
        completeness="complete",
        bib_status="detected"
    )

    amp_issues = [i for i in issues if i.get("classification") == "DISCREPANCY" and i.get("corrected")]
    assert len(amp_issues) == 3

    # 1. Hanisch: author segment must have '&', title 'Behavioral Science and Education' must be unchanged
    corr_0 = amp_issues[0]["corrected"]
    assert "Hanisch, S, & Eirdosch, D." in corr_0 or "Hanisch, S, & Eirdosch, D" in corr_0
    assert "Behavioral Science and Education" in corr_0
    assert "Behavioral Science, & Education" not in corr_0

    # 2. Holst: author segment must have '&', title 'learners and educators' must be unchanged
    corr_1 = amp_issues[1]["corrected"]
    assert "Grund, J., & Brock, A." in corr_1 or "Grund, J.,, & Brock, A." in corr_1 or "Grund, J., & Brock" in corr_1
    assert "learners and educators" in corr_1
    assert "learners, & educators" not in corr_1

    # 3. Taylor & Francis: title 'Research and Practice' must be unchanged
    corr_2 = amp_issues[2]["corrected"]
    assert "Taylor, P., & Francis, G." in corr_2 or "Taylor, P, & Francis" in corr_2
    assert "Research and Practice" in corr_2
    assert "Research, & Practice" not in corr_2


def test_number_spelling_rules_suppressed_in_reference_entries():
    """Verifies that Arabic numerals in reference entries (years, volumes, issues, pages) are not changed."""
    dom = DocumentDOM()
    dom.raw_paragraphs = [
        make_para("References", 0, "Heading 1"),
        make_para("Gericke, N. (2024). Whole School Approaches. Springer, 57-69.", 1),
        make_para("Hanisch, S. (2023). Behavioral Science. Sustainability, 15(9), 1-9.", 2),
        make_para("UNESCO. (2020). Education for 2030 Agenda. Report Vol. 3, No. 2, pp. 5-8.", 3),
    ]
    dom.back_matter = BackMatter(references=[
        "Gericke, N. (2024). Whole School Approaches. Springer, 57-69.",
        "Hanisch, S. (2023). Behavioral Science. Sustainability, 15(9), 1-9.",
        "UNESCO. (2020). Education for 2030 Agenda. Report Vol. 3, No. 2, pp. 5-8.",
    ])

    profile = ProfileDB.load_profile("jsd.json")

    # 1. StyleConventionsChecker check
    sc_checker = StyleConventionsChecker()
    sc_issues = sc_checker.check(dom, profile)

    ref_num_issues = [i for i in sc_issues if i.rule_id == "NUMBER_SPELLING_1_9"]
    assert len(ref_num_issues) == 0, f"Reference entries should not trigger NUMBER_SPELLING_1_9: {ref_num_issues}"

    # 2. RuleEngine check
    rule_engine = RuleEngine("configs/jsd.json")
    rule_results = rule_engine.validate_document(dom, dry_run=True)

    rule_num_issues = [r for r in rule_results if r.rule_id in ["JSD_NUMBER_SPELLING_1_9", "NUMBER_SPELLING_1_9"]]
    assert len(rule_num_issues) == 0, f"RuleEngine should not flag reference numbers: {rule_num_issues}"


def test_narrative_number_spelling_still_enforced_outside_references():
    """Verifies that number spelling 1-9 is still enforced in narrative text."""
    dom = DocumentDOM()
    dom.raw_paragraphs = [
        make_para("In this study, 3 participants completed the evaluation across 4 sessions.", 0),
    ]
    profile = ProfileDB.load_profile("jsd.json")

    sc_checker = StyleConventionsChecker()
    sc_issues = sc_checker.check(dom, profile)

    narrative_num_issues = [i for i in sc_issues if i.rule_id == "NUMBER_SPELLING_1_9"]
    assert len(narrative_num_issues) == 2, f"Narrative digits 3 and 4 should be flagged: {narrative_num_issues}"
    assert any(i.original == "3" and i.corrected == "three" for i in narrative_num_issues)
    assert any(i.original == "4" and i.corrected == "four" for i in narrative_num_issues)


def test_word_addin_profile_dropdown_identifies_journal_of_surgical_dermatology():
    """Verifies that the Word Add-in HTML dropdown and JS subtitle mapping explicitly identify Journal of Surgical Dermatology."""
    import os
    addin_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "word_addin", "src"))
    html_path = os.path.join(addin_dir, "taskpane.html")
    js_path = os.path.join(addin_dir, "taskpane.js")

    assert os.path.exists(html_path), f"taskpane.html not found at {html_path}"
    assert os.path.exists(js_path), f"taskpane.js not found at {js_path}"

    with open(html_path, "r", encoding="utf-8") as f:
        html_content = f.read()

    # Verify option value is jsd.json and label contains Journal of Surgical Dermatology
    import re
    option_match = re.search(r'<option\s+value=["\']jsd\.json["\']\s*>([^<]+)</option>', html_content)
    assert option_match is not None, "Option value='jsd.json' not found in taskpane.html"
    option_text = option_match.group(1)
    assert "Journal of Surgical Dermatology" in option_text, f"Option text must include 'Journal of Surgical Dermatology', got: {option_text}"
    assert "(JSD)" in option_text

    with open(js_path, "r", encoding="utf-8") as f:
        js_content = f.read()

    assert "'jsd.json':             'Journal of Surgical Dermatology (JSD) Copyeditor'" in js_content or \
           "'jsd.json': 'Journal of Surgical Dermatology (JSD) Copyeditor'" in js_content or \
           "Journal of Surgical Dermatology (JSD) Copyeditor" in js_content


def test_jsd_profile_mapping_and_aliases():
    """Verifies that ProfileDB and API views resolve all variations of JSD and Journal of Surgical Dermatology to jsd.json."""
    from journal_engine.core.rules_db import ProfileDB
    from api_app.views import _resolve_profile_config

    aliases = [
        "jsd.json",
        "jsd",
        "Journal of Surgical Dermatology",
        "journal_of_surgical_dermatology",
        "journal of surgical dermatology (jsd)",
    ]

    for alias in aliases:
        # 1. API views resolver
        resolved = _resolve_profile_config(alias)
        assert resolved == "jsd.json", f"Expected {alias} to resolve to jsd.json, got {resolved}"

        # 2. ProfileDB load
        profile = ProfileDB.load_profile(alias)
        assert profile.get("journal_name") == "Journal of Surgical Dermatology", f"Failed for {alias}: {profile.get('journal_name')}"
        assert profile.get("tagging_standard") == "JSD_MANUAL_TAGGING_LIST"
        assert profile.get("reference_style") == "APA 7"


def test_education_for_sustainable_development_does_not_resolve_to_jsd():
    """Verifies that Journal of Education for Sustainable Development does NOT silently resolve to JSD (Journal of Surgical Dermatology)."""
    from journal_engine.core.rules_db import ProfileDB
    from api_app.views import _resolve_profile_config

    disallowed_queries = [
        "journal of education for sustainable development",
        "journal of sustainable development",
        "jesd",
    ]

    for q in disallowed_queries:
        # 1. API resolver must NOT return jsd.json
        resolved = _resolve_profile_config(q)
        assert resolved != "jsd.json", f"Query '{q}' must not resolve to jsd.json; resolved to {resolved}"
        assert resolved == "sage_india.json"

        # 2. ProfileDB must NOT load Journal of Surgical Dermatology
        profile = ProfileDB.load_profile(q)
        assert profile.get("journal_name") != "Journal of Surgical Dermatology", f"Query '{q}' loaded Surgical Dermatology profile!"
        assert profile.get("publisher") == "Sage India"


