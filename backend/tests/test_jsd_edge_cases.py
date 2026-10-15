import pytest
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.core.registry import CheckerRegistry
from journal_engine.core.rules_db import ProfileDB
from journal_engine.core.orchestrator import EditorialOrchestrator
import journal_engine.checkers


@pytest.fixture
def jsd_profile():
    return ProfileDB.load_profile("jsd.json")


def test_numbers_prose_vs_exceptions(jsd_profile):
    from journal_engine.checkers.style_conventions import StyleConventionsChecker
    checker = StyleConventionsChecker()
    dom = DocumentDOM()
    
    # 1. Normal prose numbers 1-9 should be flagged to spell out
    # 2. Measurements (5 cm, 3 kg, 2 m) should be exempt
    # 3. Percentages (5%) should be exempt
    # 4. Dates (May 3, 2024) should be exempt
    # 5. Statistical values (p < 0.05, N = 3) should be exempt
    # 6. Figures and tables (Figure 2, Table 1) should be exempt
    # 7. Citations ([1]) should be exempt
    text = (
        "There were 3 participants and 5 observations. "
        "The sample measured 5 cm and weighed 3 kg. "
        "A total of 5% showed growth. "
        "The study started on 5 May 2024. "
        "The effect was significant with N = 3 and p < 0.05. "
        "As seen in Figure 2 and Table 1, result was positive. "
        "Previous work [1] confirmed this."
    )
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=text, runs=[Run(text=text)], source="body", docx_para_index=0, style_name="Normal"
    ))
    
    issues = checker.check(dom, jsd_profile)
    num_issues = [i for i in issues if i.rule_id == "NUMBER_SPELLING_1_9"]
    
    # Only "3" (in 3 participants) and "5" (in 5 observations) should be flagged
    assert len(num_issues) == 2
    flagged = {i.original for i in num_issues}
    assert flagged == {"3", "5"}


def test_quotations_and_block_quotes(jsd_profile):
    from journal_engine.checkers.style_conventions import StyleConventionsChecker
    checker = StyleConventionsChecker()
    dom = DocumentDOM()
    
    # 1. Short quotation with double quotes -> flag for single quotes
    short_quote = 'The author stated "this is an important finding" in the report.'
    dom.raw_paragraphs.append(Paragraph(
        id="p1", text=short_quote, runs=[Run(text=short_quote)], source="body", docx_para_index=0, style_name="Normal"
    ))
    
    # 2. 44-word quotation -> within threshold, flags single quote
    words_44 = "word " * 43 + "end"
    quote_44 = f'The participant noted "{words_44}" during interview.'
    dom.raw_paragraphs.append(Paragraph(
        id="p2", text=quote_44, runs=[Run(text=quote_44)], source="body", docx_para_index=1, style_name="Normal"
    ))
    
    # 3. 45-word quotation -> triggers BLOCK_QUOTE_THRESHOLD
    words_45 = "word " * 44 + "end"
    quote_45 = f'The participant stated "{words_45}" clearly.'
    dom.raw_paragraphs.append(Paragraph(
        id="p3", text=quote_45, runs=[Run(text=quote_45)], source="body", docx_para_index=2, style_name="Normal"
    ))
    
    # 4. 100+ word quotation -> triggers BLOCK_QUOTE_THRESHOLD
    words_105 = "evidence " * 104 + "conclusion"
    quote_105 = f'"{words_105}"'
    dom.raw_paragraphs.append(Paragraph(
        id="p4", text=quote_105, runs=[Run(text=quote_105)], source="body", docx_para_index=3, style_name="Normal"
    ))
    
    issues = checker.check(dom, jsd_profile)
    
    single_quote_issues = [i for i in issues if i.rule_id == "SINGLE_QUOTES"]
    block_quote_issues = [i for i in issues if i.rule_id == "BLOCK_QUOTE_THRESHOLD"]
    
    # p1 and p2 should flag SINGLE_QUOTES
    assert len(single_quote_issues) == 2
    # p3 and p4 should flag BLOCK_QUOTE_THRESHOLD
    assert len(block_quote_issues) == 2


def test_abstract_and_keywords_rules(jsd_profile):
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    
    # Abstract significantly above 100 words -> flags ABSTRACT_WORD_COUNT
    dom = DocumentDOM()
    abstract_180_words = " ".join(["sustainability"] * 180)
    dom.front_matter.abstract = abstract_180_words
    dom.front_matter.keywords = ["one", "two", "three", "four", "five", "six", "seven"]  # 7 keywords > 6 max
    
    dom.raw_paragraphs.append(Paragraph(id="p1", text=abstract_180_words, runs=[Run(text=abstract_180_words)], source="body", docx_para_index=0, style_name="Normal"))
    dom.raw_paragraphs.append(Paragraph(id="p2", text="Keywords: one, two, three, four, five, six, seven", runs=[Run(text="Keywords: one, two, three, four, five, six, seven")], source="body", docx_para_index=1, style_name="Normal"))
    
    issues = checker.check(dom, jsd_profile)
    
    assert any(i.rule_id == "ABSTRACT_WORD_COUNT" for i in issues)
    assert any(i.rule_id == "KEYWORD_COUNT" for i in issues)
    assert any(i.rule_id == "KEYWORD_PLACEMENT" for i in issues)


def test_corresponding_author_rule_all_cases(jsd_profile):
    from journal_engine.checkers.front_matter import FrontMatterChecker
    checker = FrontMatterChecker()
    
    # CASE A: Author + affiliation + email correctly placed together -> PASS (no placement issue)
    dom_a = DocumentDOM()
    dom_a.front_matter.authors = ["Rafael Pablo Labanino"]
    dom_a.front_matter.affiliations = ["University of Berlin, Germany"]
    dom_a.front_matter.corresponding_author = {
        "author": "Rafael Pablo Labanino",
        "email": "rafl@uni.de",
        "raw": "Rafael Pablo Labanino (University of Berlin, Germany) - corresponding author rafl@uni.de"
    }
    dom_a.raw_paragraphs.append(Paragraph(id="p1", text=dom_a.front_matter.corresponding_author["raw"], runs=[Run(text=dom_a.front_matter.corresponding_author["raw"])], source="body", docx_para_index=0, style_name="Normal"))
    issues_a = checker.check(dom_a, jsd_profile)
    assert not any(i.rule_id == "CORRESPONDING_AUTHOR_PLACEMENT" for i in issues_a)
    assert not any(i.rule_id == "CORRESPONDING_AUTHOR_AFFILIATION_AMBIGUOUS" for i in issues_a)

    # CASE B: Separate standalone corresponding author section -> FAIL
    dom_b = DocumentDOM()
    dom_b.front_matter.authors = ["Rafael Pablo Labanino"]
    dom_b.front_matter.affiliations = ["University of Berlin, Germany"]
    dom_b.raw_paragraphs.append(Paragraph(id="p1", text="Corresponding Author: Rafael Pablo Labanino, email: rafl@uni.de", runs=[Run(text="Corresponding Author...")], source="body", docx_para_index=0, style_name="Normal"))
    issues_b = checker.check(dom_b, jsd_profile)
    assert any(i.rule_id == "CORRESPONDING_AUTHOR_PLACEMENT" for i in issues_b)

    # CASE C: Corresponding author exists but affiliation mapping is ambiguous across multiple affiliations -> QUERY
    dom_c = DocumentDOM()
    dom_c.front_matter.authors = ["Rafael Pablo Labanino", "Johanna Hartmann"]
    dom_c.front_matter.affiliations = ["University of Berlin, Germany", "Oxford University, UK"]
    dom_c.front_matter.corresponding_author = {
        "author": "Rafael Pablo Labanino",
        "email": "rafl@uni.de",
        "raw": "Rafael Pablo Labanino - corresponding author rafl@uni.de"  # No affiliation stated
    }
    dom_c.raw_paragraphs.append(Paragraph(id="p1", text=dom_c.front_matter.corresponding_author["raw"], runs=[Run(text=dom_c.front_matter.corresponding_author["raw"])], source="body", docx_para_index=0, style_name="Normal"))
    issues_c = checker.check(dom_c, jsd_profile)
    assert any(i.rule_id == "CORRESPONDING_AUTHOR_AFFILIATION_AMBIGUOUS" and i.status == "Query" for i in issues_c)

    # CASE D: Multiple authors with different affiliations and one corresponding author correctly linked -> PASS
    dom_d = DocumentDOM()
    dom_d.front_matter.authors = ["Author One", "Author Two"]
    dom_d.front_matter.affiliations = ["University A, Country", "University B, Country"]
    dom_d.front_matter.corresponding_author = {
        "author": "Author One",
        "email": "a1@univ-a.edu",
        "raw": "Author One (University A, Country) - corresponding author a1@univ-a.edu"
    }
    dom_d.raw_paragraphs.append(Paragraph(id="p1", text=dom_d.front_matter.corresponding_author["raw"], runs=[Run(text=dom_d.front_matter.corresponding_author["raw"])], source="body", docx_para_index=0, style_name="Normal"))
    dom_d.raw_paragraphs.append(Paragraph(id="p2", text="Author Two (University B, Country)", runs=[Run(text="Author Two (University B, Country)")], source="body", docx_para_index=1, style_name="Normal"))
    issues_d = checker.check(dom_d, jsd_profile)
    assert not any(i.rule_id == "CORRESPONDING_AUTHOR_PLACEMENT" for i in issues_d)
    assert not any(i.rule_id == "CORRESPONDING_AUTHOR_AFFILIATION_AMBIGUOUS" for i in issues_d)


def test_headings_capitalization_and_jumps(jsd_profile):
    from journal_engine.checkers.headings import HeadingsChecker
    checker = HeadingsChecker()
    dom = DocumentDOM()
    
    # Level 1 heading in Title Case (should be ALL CAPS)
    dom.raw_paragraphs.append(Paragraph(id="p1", text="Literature Review Design", runs=[Run(text="Literature Review Design", is_bold=True)], source="body", docx_para_index=0, style_name="Heading 1"))
    # Level 3 heading immediately following Level 1 (skipped Level 2)
    dom.raw_paragraphs.append(Paragraph(id="p2", text="Specific Sub-theme", runs=[Run(text="Specific Sub-theme", is_bold=True, is_italic=True)], source="body", docx_para_index=1, style_name="Heading 3"))
    
    issues = checker.check(dom, jsd_profile)
    assert any(i.rule_id == "HEADING_LEVEL_A_CAPS" for i in issues)
    assert any(i.rule_id == "HEADING_LEVEL_JUMP" for i in issues)


def test_references_missing_and_discrepancy(jsd_profile):
    from journal_engine.checkers.references import ReferencesChecker
    checker = ReferencesChecker()
    dom = DocumentDOM()
    
    # In-text citations
    body_text = "According to (Smith, 2020) and (Jones, 2019), research is ongoing."
    dom.raw_paragraphs.append(Paragraph(id="p1", text=body_text, runs=[Run(text=body_text)], source="body", docx_para_index=0, style_name="Normal"))
    
    # References list has Smith with wrong year (2021 instead of 2020) and Jones is missing
    dom.back_matter.references.append("Smith, J. (2021). Foundations of research.")
    
    issues = checker.check(dom, jsd_profile)
    # Jones should be missing reference
    assert any((i.rule_id in ("MISSING_REFERENCE_INFORMATION", "CE_REFERENCE_INTEGRITY_001") and i.validation_outcome == "confirmed_missing") and "Jones" in i.original for i in issues)
    # Smith should be a discrepancy
    assert any((i.rule_id in ("DISCREPANCY", "CE_REFERENCE_INTEGRITY_001") and i.validation_outcome == "discrepancy") and "Smith" in i.original for i in issues)
