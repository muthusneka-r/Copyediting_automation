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
    assert any(i.rule_id == "TAG_ARTICLE_TYPE" for i in issues)
    assert any(i.rule_id == "TAG_ARTICLE_TITLE" for i in issues)
    assert any(i.rule_id == "TAG_AUTHORS" for i in issues)
    assert any(i.rule_id == "TAG_LEVEL_A" for i in issues)
    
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
    article_issue = next((i for i in issues1 if i.rule_id == "TAG_ARTICLE_TYPE"), None)
    assert article_issue is not None
    assert article_issue.corrected == "<AType>Research Article"
    
    # 2. Figure caption -> should NOT trigger TAG_ARTICLE_TYPE
    dom2 = DocumentDOM()
    dom2.raw_paragraphs.append(Paragraph(id="p1", text="Figure 1: Compositions of a Whole-Institution Approach (IAU, 2024a).", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="Figure 1: Compositions")]))
    issues2 = checker.check(dom2, profile)
    assert not any(i.rule_id == "TAG_ARTICLE_TYPE" for i in issues2)
    
    # 3. Table caption -> should NOT trigger TAG_ARTICLE_TYPE
    dom3 = DocumentDOM()
    dom3.raw_paragraphs.append(Paragraph(id="p1", text="Table 1: Some table data", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="Table 1:")]))
    issues3 = checker.check(dom3, profile)
    assert not any(i.rule_id == "TAG_ARTICLE_TYPE" for i in issues3)
    
    # 4. Unknown text (short, but not an article type) -> should trigger manual review Warning without auto-fix
    dom4 = DocumentDOM()
    dom4.raw_paragraphs.append(Paragraph(id="p1", text="A Random Title", source="body", docx_para_index=0, style_name="Normal", runs=[Run(text="A Random Title")]))
    issues4 = checker.check(dom4, profile)
    manual_issue = next((i for i in issues4 if i.rule_id == "TAG_ARTICLE_TYPE"), None)
    assert manual_issue is not None
    assert manual_issue.corrected is None
    assert "Cannot auto-infer" in manual_issue.message

