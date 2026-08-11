import pytest
from journal_engine.core.models import Issue
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.rules.engine import RuleEngine

@pytest.fixture
def jsd_engine():
    import os
    config_path = os.path.join(os.getcwd(), "configs", "jsd.json")
    return RuleEngine(config_path)

def test_jsd_number_spelling(jsd_engine):
    dom = DocumentDOM()
    dom.raw_paragraphs.append(Paragraph(
        id="p1",
        text="There are 5 birds and 12 dogs. He is 5 years old. She took 3 percent of it. It takes 4 days.",
        runs=[Run(text="There are 5 birds and 12 dogs. He is 5 years old. She took 3 percent of it. It takes 4 days.")],
        source="body",
        docx_para_index=0,
        style_name="Normal"
    ))
    
    results = jsd_engine.validate_document(dom, dry_run=True, target_language="uk")
    
    number_issues = [r for r in results if r.rule_id == "JSD_NUMBER_SPELLING_1_9"]
    
    # "5" birds should be flagged (it's between 1 and 9 and not followed by a unit)
    # "12" dogs should NOT be flagged (>= 10)
    # "5" years old should NOT be flagged (years old is excluded)
    # "3" percent should NOT be flagged (percent is excluded)
    # "4" days should NOT be flagged (days is excluded)
    
    assert len(number_issues) == 1
    assert number_issues[0].original == "5"
    assert "birds" in dom.raw_paragraphs[0].text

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

