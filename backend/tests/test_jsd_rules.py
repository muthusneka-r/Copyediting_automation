import os
import sys
import pytest


from journal_engine.core.models import Issue
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.rules.engine import RuleEngine

@pytest.fixture
def jsd_engine():
    import os
    from journal_engine.core.rules_db import get_configs_dir
    config_path = os.path.join(get_configs_dir(), "jsd.json")
    return RuleEngine(config_path)

def test_jsd_number_spelling(jsd_engine):
    dom = DocumentDOM()
    # 5 birds: should be flagged (5)
    # 6 participants: should be flagged (6)
    # 12 dogs: should NOT be flagged (>= 10)
    # 5 years old: should NOT be flagged (excluded unit)
    # Section 6.1, Figure 6.2, Table 6.1, Equation (6.2), Section 6, Figure 6, Table 6, Equation (6), Page 6, [6]: should NOT be flagged (structural)
    test_text = "There are 5 birds and 12 dogs. He is 5 years old. 6 participants. Section 6.1, Figure 6.2, Table 6.1, Equation (6.2), Section 6, Figure 6, Table 6, Equation (6), Page 6, and [6]."
    dom.raw_paragraphs.append(Paragraph(
        id="p1",
        text=test_text,
        runs=[Run(text=test_text)],
        source="body",
        docx_para_index=0,
        style_name="Normal"
    ))
    
    results = jsd_engine.validate_document(dom, dry_run=True, target_language="uk")
    
    number_issues = [r for r in results if r.rule_id == "JSD_NUMBER_SPELLING_1_9"]
    
    # Only "5" and "6" should be flagged
    assert len(number_issues) == 2
    flagged_numbers = {i.original for i in number_issues}
    assert flagged_numbers == {"5", "6"}

def test_jsd_single_quotes(jsd_engine):
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1",
        text='He said "Hello" to me.',
        runs=[Run(text='He said "Hello" to me.')],
        source="body",
        docx_para_index=0,
        style_name="Normal"
    ))
    
    results = jsd_engine.validate_document(dom, dry_run=True, target_language="uk")
    quote_issues = [r for r in results if r.rule_id == "JSD_SINGLE_QUOTES"]
    
    assert len(quote_issues) == 1
    assert quote_issues[0].original == '"Hello"'
    assert quote_issues[0].corrected == "'Hello'"

def test_jsd_block_quote(jsd_engine):
    dom = DocumentDOM()
    # Need > 45 words, > 250 chars
    long_quote = "'This is a very long quote that goes on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on and on.'"
    
    dom.raw_paragraphs.append(Paragraph(
        id="p1",
        text=long_quote,
        runs=[Run(text=long_quote)],
        source="body",
        docx_para_index=0,
        style_name="Normal"
    ))
    
    results = jsd_engine.validate_document(dom, dry_run=True, target_language="uk")
    block_quote_issues = [r for r in results if r.rule_id == "JSD_BLOCK_QUOTE_WARNING"]
    
    assert len(block_quote_issues) == 1

def test_australian_english_spelling():
    from journal_engine.language.handlers import SpellingHandler
    config = {
        "us_to_uk": {
            "color": "colour",
            "center": "centre"
        },
        "uk_to_us": {
            "colour": "color",
            "centre": "center"
        }
    }
    # Target language "au" should pick up "us_to_uk" to map "color" -> "colour"
    handler = SpellingHandler("au", config, [])
    assert handler.mappings == config["us_to_uk"]

def test_jsd_century_spelling(jsd_engine):
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1",
        text="This happened in the 19th century and continued into the 20th century.",
        runs=[Run(text="This happened in the 19th century and continued into the 20th century.")],
        source="body",
        docx_para_index=0,
        style_name="Normal"
    ))
    results = jsd_engine.validate_document(dom, dry_run=True, target_language="uk")
    century_issues = [r for r in results if r.rule_id == "JSD_CENTURY_SPELLING"]
    assert len(century_issues) == 2

def test_jsd_oxford_spelling():
    from journal_engine.language.handlers import SpellingHandler
    config = {
        "us_to_uk": {
            "color": "colour",
            "center": "centre",
            "organize": "organise",
            "analyze": "analyse"
        },
        "uk_to_us": {
            "colour": "color",
            "centre": "center",
            "organise": "organize",
            "analyse": "analyze"
        }
    }
    profile = {"publisher": "JSD Journal"}
    handler = SpellingHandler("uk", config, [], profile=profile)
    
    # 1. US words should go to UK spelling (colour, centre)
    res_text, results = handler.apply("the color of the center", None)
    assert "colour" in res_text
    assert "centre" in res_text

    # 2. Suffix -ise should go to -ize
    res_text2, results2 = handler.apply("let us organise the meeting", None)
    assert "organize" in res_text2

    # 3. Suffix -yse should go to -yze (analyze)
    res_text3, results3 = handler.apply("we need to analyse the data", None)
    assert "analyze" in res_text3

def test_jsd_author_caps_and_tagging():
    from journal_engine.checkers.jsd_tagging import JSDTaggingChecker
    checker = JSDTaggingChecker()
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(id="p1", text="Research Article", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="Research Article")]))
    dom.raw_paragraphs.append(Paragraph(id="p2", text="Unveiling Quiet Ego", source="body", docx_para_index=1, style_name="Title", runs=[Run(text="Unveiling Quiet Ego")]))
    for i in range(2, 6):
        dom.raw_paragraphs.append(Paragraph(id=f"p_dummy{i}", text="", source="body", docx_para_index=i, style_name="Normal", runs=[]))
    dom.raw_paragraphs.append(Paragraph(id="p3", text="Katrin Kohl, Charles Hopkins", source="body", docx_para_index=6, style_name="Normal", runs=[Run(text="Katrin Kohl, Charles Hopkins")]))
    for i in range(7, 11):
        dom.raw_paragraphs.append(Paragraph(id=f"p_dummy{i}", text="", source="body", docx_para_index=i, style_name="Normal", runs=[]))
    dom.raw_paragraphs.append(Paragraph(id="p4", text="Introduction", source="body", docx_para_index=11, style_name="Heading 1", runs=[Run(text="Introduction")]))
    
    # Simulate detected authors in front matter
    dom.front_matter.authors = ["Katrin Kohl", "Charles Hopkins"]
    
    profile = {"publisher": "JSD Journal"}
    issues = checker.check(dom, profile)
    
    # Missing tags should be flagged
    assert any((i.rule_id == "TAG_ARTICLE_TYPE" or i.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001") and "<AType>" in i.message for i in issues)
    assert any((i.rule_id == "TAG_ARTICLE_TITLE" or i.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001") and "<AT>" in i.message for i in issues)
    assert any((i.rule_id == "TAG_AUTHORS" or i.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001") and "<Auth>" in i.message for i in issues)
    assert any((i.rule_id == "TAG_LEVEL_A" or i.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001") and "<Level A>" in i.message for i in issues)
    
    # JSD_AUTHOR_CAPS should be flagged since authors are in Title Case
    assert any(i.rule_id == "JSD_AUTHOR_CAPS" for i in issues)

    # If authors are uppercase, it should not be flagged
    dom.front_matter.authors = ["KATRIN KOHL", "CHARLES HOPKINS"]
    issues2 = checker.check(dom, profile)
    assert not any(i.rule_id == "JSD_AUTHOR_CAPS" for i in issues2)

def test_jsd_reference_cross_matching():
    from journal_engine.checkers.references import ReferencesChecker
    checker = ReferencesChecker()
    dom = DocumentDOM()
    
    # Add body paragraphs with citations
    dom.raw_paragraphs.append(Paragraph(id="p1", text="According to (Holst, 2022) and UNESCO (2024), quiet ego is important.", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="According to (Holst, 2022) and UNESCO (2024), quiet ego is important.")]))
    # Reference with 'and' instead of '&'
    dom.back_matter.references.append("Holst, J. and Smith, J. (2022). Quiet Ego studies.")
    dom.back_matter.references.append("UNESCO. (2024). Green schooling.")
    
    profile = {"publisher": "JSD Journal"}
    issues = checker.check(dom, profile)
    
    # Holst should flag APA7_AMPERSAND warning because 'and' is used in author list
    assert any(i.rule_id == "APA7_AMPERSAND" for i in issues)

def test_tables_figures_excluding_captions():
    from journal_engine.checkers.tables_figures import TablesFiguresChecker
    checker = TablesFiguresChecker()
    dom = DocumentDOM()
    
    # Caption itself: Table 1. Quiet Ego traits
    dom.raw_paragraphs.append(Paragraph(id="p1", text="Table 1. Quiet Ego traits", source="body", docx_para_index=0, style_name="Caption", runs=[Run(text="Table 1. Quiet Ego traits")]))
    # No other body text mentioning Table 1
    
    issues = checker.check(dom, {})
    # Since caption does not count, Table 1 is uncited
    assert any(i.rule_id == "TABLE_UNCITED" for i in issues)

def test_tag_article_type_detection():
    from journal_engine.checkers.jsd_tagging import JSDTaggingChecker
    checker = JSDTaggingChecker()
    profile = {"publisher": "JSD Journal"}
    
    # 1. Genuine article type -> should trigger Warning with auto-fix
    dom1 = DocumentDOM()
    dom1.raw_paragraphs.append(Paragraph(id="p1", text="Research Article", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="Research Article")]))
    issues1 = checker.check(dom1, profile)
    article_issue = next((i for i in issues1 if (i.rule_id == "TAG_ARTICLE_TYPE" or i.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001") and "<AType>" in i.message), None)
    assert article_issue is not None
    assert article_issue.corrected == "<AType>Research Article"
    
    # 2. Figure caption -> should NOT trigger TAG_ARTICLE_TYPE / AType
    dom2 = DocumentDOM()
    dom2.raw_paragraphs.append(Paragraph(id="p1", text="Figure 1: Compositions of a Whole-Institution Approach (IAU, 2024a).", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="Figure 1: Compositions")]))
    issues2 = checker.check(dom2, profile)
    assert not any((i.rule_id == "TAG_ARTICLE_TYPE" or i.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001") and "<AType>" in i.message for i in issues2)
    
    # 3. Table caption -> should NOT trigger TAG_ARTICLE_TYPE / AType
    dom3 = DocumentDOM()
    dom3.raw_paragraphs.append(Paragraph(id="p1", text="Table 1: Some table data", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="Table 1:")]))
    issues3 = checker.check(dom3, profile)
    assert not any((i.rule_id == "TAG_ARTICLE_TYPE" or i.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001") and "<AType>" in i.message for i in issues3)
    
    # 4. Unknown text (short, but not an article type) -> should trigger manual review Warning without auto-fix
    dom4 = DocumentDOM()
    dom4.raw_paragraphs.append(Paragraph(id="p1", text="A Random Title", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="A Random Title")]))
    issues4 = checker.check(dom4, profile)
    manual_issue = next((i for i in issues4 if (i.rule_id == "TAG_ARTICLE_TYPE" or i.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001") and "<AType>" in i.message), None)
    assert manual_issue is not None
    assert manual_issue.corrected is None
    assert "Cannot auto-infer" in manual_issue.message


@pytest.fixture
def jsd_profile():
    import json
    import os
    from journal_engine.core.rules_db import get_configs_dir
    config_path = os.path.join(get_configs_dir(), "profiles", "jsd.json")
    with open(config_path, "r", encoding="utf-8") as f:
        return json.load(f)


def test_title_acronym_expanded_in_title(jsd_profile):
    """
    Regression test: Title containing 'WIA' expanded as 'Whole-Institution Approach (WIA)'
    must NOT be flagged as an unexplained acronym.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "Identifying the “Building Blocks” of a Transformative Whole-Institution Approach (WIA): A Comprehensive Literature Review"
    dom.front_matter.title = title_text
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 0, f"Expected no title acronym issues for expanded WIA, got: {acronym_issues}"


def test_title_acronym_unexpanded_and_undefined(jsd_profile):
    """
    Regression test: Title containing unexplained 'WIA' without expansion in title
    and without definition in abstract MUST be flagged with TITLE_UNEXPANDED_ACRONYM.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "Identifying the “Building Blocks” of a Transformative WIA: A Comprehensive Literature Review"
    dom.front_matter.title = title_text
    dom.front_matter.abstract = "This article reviews the literature on sustainability learnings."
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text=dom.front_matter.abstract, runs=[Run(text=dom.front_matter.abstract)],
        source="body", docx_para_index=1, style_name="Normal"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 1
    assert acronym_issues[0].original == "WIA"
    assert "WIA" in acronym_issues[0].message
    assert acronym_issues[0].category == "Author Query"


def test_title_acronym_defined_in_abstract(jsd_profile):
    """
    Regression test: Per SAGE Style Guide p. 7, acronym retained without expansion in title
    is PERMITTED if it has been defined in the abstract.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "Identifying the “Building Blocks” of a Transformative WIA: A Comprehensive Literature Review"
    dom.front_matter.title = title_text
    dom.front_matter.abstract = (
        "Whole-institution approaches (WIA) have become a promising instrument promoting holistic "
        "implementation of sustainability in the global discourse on Education for Sustainable Development."
    )
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text=dom.front_matter.abstract, runs=[Run(text=dom.front_matter.abstract)],
        source="body", docx_para_index=1, style_name="Normal"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 0, f"Expected no title acronym issues when defined in abstract, got: {acronym_issues}"


def test_title_acronym_permitted_standard(jsd_profile):
    """
    Standard well-known acronyms permitted by SAGE (UNESCO, DNA, WHO, etc.)
    must NOT be flagged in article titles.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "A Global Assessment of UNESCO Guidelines on Education for Sustainable Development"
    dom.front_matter.title = title_text
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 0


def test_title_acronym_no_duplicate_queries(jsd_profile):
    """
    Multiple occurrences of the same unexplained acronym in title must NOT create duplicate queries.
    """
    from journal_engine.core.orchestrator import EditorialOrchestrator
    dom = DocumentDOM()
    title_text = "A Transformative WIA: Assessing WIA in Practice"
    dom.front_matter.title = title_text
    dom.front_matter.abstract = "This article reviews institutional transformation."
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text=dom.front_matter.abstract, runs=[Run(text=dom.front_matter.abstract)],
        source="body", docx_para_index=1, style_name="Normal"
    ))
    orchestrator = EditorialOrchestrator(jsd_profile)
    all_issues, author_queries, notes, score = orchestrator.run_pipeline(dom)
    wia_queries = [q for q in author_queries if "WIA" in q.text]
    assert len(wia_queries) == 1, f"Expected exactly 1 author query for WIA, got {len(wia_queries)}: {wia_queries}"


def test_title_acronym_unrelated_words_accidental_initials(jsd_profile):
    """
    Regression test: Unrelated words elsewhere in the title whose initials happen
    to spell 'WIA' (e.g. 'Water In Africa') must NOT falsely count as its expansion.
    The unexplained 'WIA' at the end must be flagged.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "Water In Africa: A Critical Study of WIA Implementation"
    dom.front_matter.title = title_text
    dom.front_matter.abstract = "This study examines rural water systems in eastern sub-Saharan communities."
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text=dom.front_matter.abstract, runs=[Run(text=dom.front_matter.abstract)],
        source="body", docx_para_index=1, style_name="Normal"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 1
    assert acronym_issues[0].original == "WIA"


def test_title_acronym_western_indigenous_agriculture(jsd_profile):
    """
    Regression test: 'Western Indigenous Agriculture' has initials W-I-A, but does
    not locally expand the trailing acronym in 'A Comparative Analysis of WIA'.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "Western Indigenous Agriculture: A Comparative Analysis of WIA"
    dom.front_matter.title = title_text
    dom.front_matter.abstract = "A study of agricultural paradigms in western geographic regions."
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text=dom.front_matter.abstract, runs=[Run(text=dom.front_matter.abstract)],
        source="body", docx_para_index=1, style_name="Normal"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 1
    assert acronym_issues[0].original == "WIA"


def test_title_acronym_abstract_mention_without_definition(jsd_profile):
    """
    Regression test: Per SAGE Style Guide p. 7, acronym retained without expansion in title
    is permitted only when DEFINED in the abstract. Merely using/mentioning 'WIA' in the
    abstract without providing its expansion does NOT satisfy the rule.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "Transformative WIA: A Literature Review"
    dom.front_matter.title = title_text
    # Abstract uses 'WIA' but never defines what WIA stands for
    dom.front_matter.abstract = "The WIA has become an increasingly popular instrument across educational systems."
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text=dom.front_matter.abstract, runs=[Run(text=dom.front_matter.abstract)],
        source="body", docx_para_index=1, style_name="Normal"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 1
    assert acronym_issues[0].original == "WIA"


def test_title_acronym_plural_and_delimiter_forms(jsd_profile):
    """
    Regression test: Plural form 'Whole-institution approaches (WIAs)' and delimiter
    forms 'Whole-Institution Approach: WIA' or 'WIA - Whole-Institution Approach'
    must be recognized as valid local expansions.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()

    # Case 1: Plural parenthetical
    dom1 = DocumentDOM()
    dom1.front_matter.title = "Whole-institution approaches (WIAs) in Higher Education"
    dom1.raw_paragraphs.append(Paragraph(id="p1", text=dom1.front_matter.title, runs=[Run(text=dom1.front_matter.title)], source="body", docx_para_index=0, style_name="Title"))
    assert len([i for i in checker.check(dom1, jsd_profile) if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]) == 0

    # Case 2: Colon delimiter syntax
    dom2 = DocumentDOM()
    dom2.front_matter.title = "Whole-Institution Approach: WIA in Practice"
    dom2.raw_paragraphs.append(Paragraph(id="p1", text=dom2.front_matter.title, runs=[Run(text=dom2.front_matter.title)], source="body", docx_para_index=0, style_name="Title"))
    assert len([i for i in checker.check(dom2, jsd_profile) if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]) == 0

    # Case 3: Dash delimiter syntax
    dom3 = DocumentDOM()
    dom3.front_matter.title = "WIA - Whole-Institution Approach: A Critical Review"
    dom3.raw_paragraphs.append(Paragraph(id="p1", text=dom3.front_matter.title, runs=[Run(text=dom3.front_matter.title)], source="body", docx_para_index=0, style_name="Title"))
    assert len([i for i in checker.check(dom3, jsd_profile) if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]) == 0


def test_title_acronym_roman_numerals_and_degrees(jsd_profile):
    """
    Regression test: Roman numerals (Part II, Volume IV) and standard degree abbreviations
    (PhD, MA, MSc) explicitly cited in SAGE Guide p. 28 must NOT produce queries.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "Educational Policy in the 21st Century (Part II): Perspectives from PhD and MA Graduates"
    dom.front_matter.title = title_text
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 0


def test_title_acronym_singular_and_plural_deduplication(jsd_profile):
    """
    Regression test: When both singular ('WIA') and plural ('WIAs') appear in the title,
    they are deduplicated by their base acronym and generate exactly one query.
    """
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    dom = DocumentDOM()
    title_text = "Implementation of WIA and Comparative Assessment of WIAs Across Institutions"
    dom.front_matter.title = title_text
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=title_text, runs=[Run(text=title_text)],
        source="body", docx_para_index=0, style_name="Title"
    ))
    issues = checker.check(dom, jsd_profile)
    acronym_issues = [i for i in issues if i.rule_id == "TITLE_UNEXPANDED_ACRONYM"]
    assert len(acronym_issues) == 1
    assert acronym_issues[0].original == "WIA"


