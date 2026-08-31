import os
import pytest
from docx import Document
from docx.oxml import parse_xml

from journal_engine.parser.docx_parser import DocxParser
from journal_engine.language.engine import LanguageEngine
from journal_engine.rules.engine import RuleEngine

@pytest.fixture(scope="module")
def setup_test_docx(tmp_path_factory):
    # Create a temporary DOCX file with different test cases
    doc_path = str(tmp_path_factory.mktemp("data") / "test_math.docx")
    doc = Document()

    # Case A: A + math + Choose
    pA = doc.add_paragraph('A')
    math_xml = '<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:r><m:t>x</m:t></m:r></m:oMath>'
    pA._element.append(parse_xml(math_xml))
    pA.add_run('Choose')

    # Case B: Passive + math + Choose
    pB = doc.add_paragraph('Passive')
    pB._element.append(parse_xml(math_xml))
    pB.add_run('Choose')

    # Case C: Literal AChoose
    doc.add_paragraph('AChoose')

    # Case D: Literal PassiveChoose
    doc.add_paragraph('PassiveChoose')

    # Case E: Actual spelling error (recieve)
    doc.add_paragraph('I will recieve the package.')

    # Case F: Actual whitespace error (word  word)
    doc.add_paragraph('word  word')

    # Case G: Actual punctuation error (word ,)
    doc.add_paragraph('word ,')

    doc.save(doc_path)
    return doc_path

def test_source_range_validation(setup_test_docx):
    doc_path = setup_test_docx
    parser = DocxParser(doc_path)
    dom = parser.parse()
    
    # We have 7 paragraphs
    assert len(dom.raw_paragraphs) == 7

    # Resolve config paths relative to the repo root (two levels up from tests/)
    repo_root = os.path.join(os.path.dirname(__file__), "..")
    lang_config_dir = os.path.join(repo_root, "configs", "language")
    rule_config_path = os.path.join(repo_root, "configs", "sage_india.json")

    # Initialize engines
    lang_engine = LanguageEngine("uk", lang_config_dir, None, profile={})
    rule_engine = RuleEngine(rule_config_path)

    # Paragraph 0: A + math + Choose
    _, lang_res, _ = lang_engine.process_document(dom, dry_run=True)
    rule_res = rule_engine.validate_document(dom, dry_run=True, target_language="UK")
    
    all_res = lang_res + rule_res

    # Check for AChoose
    achoose_issues = [r for r in all_res if r.original == "AChoose"]
    # Should only exist in paragraph 2 (literal), NOT paragraph 0
    assert len(achoose_issues) > 0
    for r in achoose_issues:
        assert r.para_index == 2

    # Check for PassiveChoose
    passivechoose_issues = [r for r in all_res if r.original == "PassiveChoose"]
    # Should only exist in paragraph 3 (literal), NOT paragraph 1
    assert len(passivechoose_issues) > 0
    for r in passivechoose_issues:
        assert r.para_index == 3

    # Check spelling error (recieve)
    recieve_issues = [r for r in all_res if r.original == "recieve"]
    assert len(recieve_issues) >= 1
    assert recieve_issues[0].para_index == 4

    # Check whitespace error
    # LanguageTool might flag '  ' or 'word  word'
    whitespace_issues = [r for r in all_res if r.para_index == 5]
    assert len(whitespace_issues) >= 1
    
    # Check punctuation error
    punctuation_issues = [r for r in all_res if r.para_index == 6]
    assert len(punctuation_issues) >= 1
