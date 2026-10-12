"""
tests/test_hyperlink_run_alignment.py

Regression tests for:
  Bug A - _write_runs_back hyperlink-safe run alignment (URL duplication)
  Bug B - APA7_AMPERSAND only replaces 'and' in pre-year author segment
  Bug D - SINGLE_QUOTES does not leave residual quote characters
  Additional - Number spelling exemption for reference paragraphs
"""
import os
import sys
import tempfile

import docx
from docx.oxml import OxmlElement

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import journal_engine.checkers  # ensure all checkers are registered
from journal_engine.parser import DocxParser
from journal_engine.dom import Paragraph, Run
from journal_engine.parser.docx_parser import _write_runs_back, _collect_wr_elements
from journal_engine.core.transformer import DocumentTransformer
from journal_engine.core.models import Issue


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _make_hyperlink_paragraph(doc, before_text: str, url: str, after_text: str):
    """
    Adds a paragraph containing:
      <w:r>before_text</w:r>
      <w:hyperlink><w:r>url</w:r></w:hyperlink>
      <w:r>after_text</w:r>

    Returns the python-docx Paragraph object.
    """
    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"

    p = doc.add_paragraph()
    p_elem = p._element

    # Clear default empty run
    for child in list(p_elem):
        if child.tag.endswith("}r"):
            p_elem.remove(child)

    def _make_run(text: str):
        r = OxmlElement("w:r")
        t = OxmlElement("w:t")
        t.text = text
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.append(t)
        return r

    # Before run (direct child of w:p)
    p_elem.append(_make_run(before_text))

    # Hyperlink wrapper containing a run
    hl = OxmlElement("w:hyperlink")
    hl.set("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id", "rId1")
    hl.append(_make_run(url))
    p_elem.append(hl)

    # After run (direct child of w:p)
    p_elem.append(_make_run(after_text))

    return p


# ─────────────────────────────────────────────────────────────────────────────
# Bug A: URL duplication / hyperlink-safe _write_runs_back
# ─────────────────────────────────────────────────────────────────────────────

def test_collect_wr_elements_includes_hyperlink_runs():
    """_collect_wr_elements must find w:r elements inside w:hyperlink wrappers."""
    doc = docx.Document()
    p = _make_hyperlink_paragraph(doc, "See: ", "https://example.com", " [Accessed].")
    wr_els = _collect_wr_elements(p)
    # Should have 3 w:r elements: before, url (inside hyperlink), after
    assert len(wr_els) == 3, f"Expected 3 w:r elements, got {len(wr_els)}"


def test_write_runs_back_no_url_duplication():
    """
    After _write_runs_back, the paragraph text must not contain
    any duplicated URL substring, and the text after the hyperlink
    must be preserved intact.
    """
    doc = docx.Document()
    before = "Available at: "
    url = "https://example.org/path"
    after = " [Accessed: 10 Feb 2026]."

    p = _make_hyperlink_paragraph(doc, before, url, after)

    # Build a DOM paragraph that mirrors the parsed structure
    # (boundary + url run + boundary, plus surrounding runs)
    dom_p = Paragraph(
        id="p_test",
        style_name="Normal",
        text=before + " " + url + " " + after,
        runs=[
            Run(text=before, node_type="w:r"),
            Run(text=" ", is_protected=True, node_type="boundary"),
            Run(text=url, node_type="w:r"),
            Run(text=" ", is_protected=True, node_type="boundary"),
            Run(text=after, node_type="w:r"),
        ],
        source="body",
    )

    _write_runs_back(p, dom_p)

    # Reconstruct paragraph text from python-docx
    result_text = p.text
    assert url in result_text, f"URL missing from output: {result_text!r}"
    assert after in result_text, f"Post-link text missing: {result_text!r}"
    # URL must not be duplicated
    assert result_text.count(url) == 1, (
        f"URL duplicated in output! count={result_text.count(url)}: {result_text!r}"
    )


def test_write_runs_back_mailto_no_duplication():
    """Email address in a mailto: hyperlink must not be duplicated."""
    doc = docx.Document()
    before = "Contact: "
    email = "author@example.com"
    after = " for queries."

    p = _make_hyperlink_paragraph(doc, before, email, after)

    dom_p = Paragraph(
        id="p_test2",
        style_name="Normal",
        text=before + " " + email + " " + after,
        runs=[
            Run(text=before, node_type="w:r"),
            Run(text=" ", is_protected=True, node_type="boundary"),
            Run(text=email, node_type="w:r"),
            Run(text=" ", is_protected=True, node_type="boundary"),
            Run(text=after, node_type="w:r"),
        ],
        source="body",
    )

    _write_runs_back(p, dom_p)

    result_text = p.text
    assert email in result_text
    assert result_text.count(email) == 1, (
        f"Email duplicated! {result_text!r}"
    )
    assert after in result_text


def test_write_runs_back_multiple_hyperlinks():
    """A paragraph with two hyperlinks must write each URL exactly once."""
    doc = docx.Document()
    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

    p = doc.add_paragraph()
    p_elem = p._element

    def _make_run(text):
        r = OxmlElement("w:r")
        t = OxmlElement("w:t")
        t.text = text
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        r.append(t)
        return r

    def _make_hyperlink(url):
        hl = OxmlElement("w:hyperlink")
        hl.append(_make_run(url))
        return hl

    p_elem.append(_make_run("See "))
    p_elem.append(_make_hyperlink("https://first.example.com"))
    p_elem.append(_make_run(" and "))
    p_elem.append(_make_hyperlink("https://second.example.com"))
    p_elem.append(_make_run(" for details."))

    dom_p = Paragraph(
        id="p_multi",
        style_name="Normal",
        text="See  https://first.example.com  and  https://second.example.com  for details.",
        runs=[
            Run(text="See ", node_type="w:r"),
            Run(text=" ", is_protected=True, node_type="boundary"),
            Run(text="https://first.example.com", node_type="w:r"),
            Run(text=" ", is_protected=True, node_type="boundary"),
            Run(text=" and ", node_type="w:r"),
            Run(text=" ", is_protected=True, node_type="boundary"),
            Run(text="https://second.example.com", node_type="w:r"),
            Run(text=" ", is_protected=True, node_type="boundary"),
            Run(text=" for details.", node_type="w:r"),
        ],
        source="body",
    )

    _write_runs_back(p, dom_p)

    result = p.text
    assert result.count("https://first.example.com") == 1, f"First URL duplicated: {result!r}"
    assert result.count("https://second.example.com") == 1, f"Second URL duplicated: {result!r}"
    assert "for details." in result


# ─────────────────────────────────────────────────────────────────────────────
# Bug B: APA7_AMPERSAND scope restriction
# ─────────────────────────────────────────────────────────────────────────────

def _make_dom_para(text: str, para_idx: int = 0) -> Paragraph:
    return Paragraph(
        id=f"p_{para_idx}",
        style_name="Normal",
        text=text,
        runs=[Run(text=text, node_type="w:r")],
        source="body",
        docx_para_index=para_idx,
    )


def _make_apa7_issue(para_index: int) -> Issue:
    return Issue(
        rule_id="APA7_AMPERSAND",
        category="References",
        severity="Warning",
        message="APA 7 requires & between last two authors",
        original="and",
        corrected="&",
        para_index=para_index,
    )


def test_apa7_ampersand_only_in_author_segment():
    """
    APA7_AMPERSAND transformation must replace 'and' only in the pre-year
    author segment, leaving prose 'and' after the year untouched.
    """
    text = "Smith, J., and Jones, K. (2023). Clarity and applicability in research."
    para = _make_dom_para(text, 0)
    from journal_engine.dom import DocumentDOM
    dom = DocumentDOM(raw_paragraphs=[para])
    issue = _make_apa7_issue(0)

    DocumentTransformer.apply_editorial_transformations(dom, [issue], {})

    result = dom.raw_paragraphs[0].text
    # Author 'and' → '&'
    assert " & " in result
    # Prose 'and' in title must not be changed
    assert "Clarity and applicability" in result, (
        f"Prose 'and' was incorrectly converted: {result!r}"
    )


def test_apa7_ampersand_does_not_touch_prose_only():
    """
    If 'and' appears only after the year (not in the author list),
    the transformer must not change it at all.
    """
    text = "Smith, J. (2023). Studying clarity and depth in mixed methods."
    para = _make_dom_para(text, 0)
    from journal_engine.dom import DocumentDOM
    dom = DocumentDOM(raw_paragraphs=[para])
    issue = _make_apa7_issue(0)

    DocumentTransformer.apply_editorial_transformations(dom, [issue], {})

    result = dom.raw_paragraphs[0].text
    # No ampersand should have been introduced since there is no 'and' before year
    assert " & " not in result, f"Ampersand unexpectedly introduced: {result!r}"
    assert "clarity and depth" in result


def test_apa7_ampersand_multiple_authors():
    """
    Three-author reference: each 'and' in the author segment should be converted.
    """
    text = "Smith, J., Jones, K., and Brown, L. (2021). Title here."
    para = _make_dom_para(text, 0)
    from journal_engine.dom import DocumentDOM
    dom = DocumentDOM(raw_paragraphs=[para])
    issue = _make_apa7_issue(0)

    DocumentTransformer.apply_editorial_transformations(dom, [issue], {})

    result = dom.raw_paragraphs[0].text
    assert " & " in result
    # The title 'here' should be untouched — no prose 'and' in this text
    assert "Title here." in result


# ─────────────────────────────────────────────────────────────────────────────
# Quote normalisation interactions
# ─────────────────────────────────────────────────────────────────────────────

def test_single_quotes_rule_replaces_full_match():
    """
    SINGLE_QUOTES corrected value must replace the full matched string
    (including both quote delimiters) without leaving a residual character.
    """
    from journal_engine.language.engine import replace_text_in_paragraph_runs

    text = 'He refers to \u201cinvolving the entire institution\u201d in context.'
    para = _make_dom_para(text, 0)

    original = '\u201cinvolving the entire institution\u201d'
    corrected = "'involving the entire institution'"

    replace_text_in_paragraph_runs(para, original, corrected)

    assert original not in para.text, f"Original curly-quote string still present: {para.text!r}"
    assert corrected in para.text, f"Replacement not found: {para.text!r}"
    # Must not have both ' and " adjacent
    assert '\'\"' not in para.text and '\"\'' not in para.text, (
        f"Residual quote characters found: {para.text!r}"
    )


def test_straight_double_quote_replaced_cleanly():
    """Straight double quotes must be replaced to single without residual chars."""
    from journal_engine.language.engine import replace_text_in_paragraph_runs

    text = 'She said "hello world" to everyone.'
    para = _make_dom_para(text, 0)

    original = '"hello world"'
    corrected = "'hello world'"

    replace_text_in_paragraph_runs(para, original, corrected)

    assert corrected in para.text
    assert '"' not in para.text, f"Original double quote still present: {para.text!r}"


# ─────────────────────────────────────────────────────────────────────────────
# Number-in-references exemption
# ─────────────────────────────────────────────────────────────────────────────

def test_number_spelling_exempt_for_reference_paragraphs():
    """
    Paragraphs whose text matches an entry in dom.back_matter.references
    must not receive NUMBER_SPELLING_1_9 issues even when the paragraph's
    is_reference flag is False.
    """
    from journal_engine.dom import DocumentDOM, BackMatter
    from journal_engine.checkers.style_conventions import StyleConventionsChecker

    ref_text = "Smith, J. (2023). Journal of Education, 5(1), 23-45."
    para = _make_dom_para(ref_text, 0)
    para.is_reference = False  # classifier did not flag it

    dom = DocumentDOM(
        raw_paragraphs=[para],
        back_matter=BackMatter(references=[ref_text]),
    )
    profile = {"numbers_1_9_spelled_out": True}

    checker = StyleConventionsChecker()
    issues = checker.check(dom, profile)

    number_issues = [i for i in issues if i.rule_id == "NUMBER_SPELLING_1_9"]
    assert len(number_issues) == 0, (
        f"NUMBER_SPELLING_1_9 fired on a reference paragraph: {number_issues}"
    )


def test_number_spelling_fires_in_prose():
    """
    NUMBER_SPELLING_1_9 must still fire for digits in regular prose paragraphs.
    """
    from journal_engine.dom import DocumentDOM, BackMatter
    from journal_engine.checkers.style_conventions import StyleConventionsChecker

    prose = "The study involved 5 participants in the first group."
    para = _make_dom_para(prose, 0)
    dom = DocumentDOM(
        raw_paragraphs=[para],
        back_matter=BackMatter(references=[]),
    )
    profile = {"numbers_1_9_spelled_out": True}

    checker = StyleConventionsChecker()
    issues = checker.check(dom, profile)

    number_issues = [i for i in issues if i.rule_id == "NUMBER_SPELLING_1_9"]
    assert len(number_issues) >= 1, "Expected NUMBER_SPELLING_1_9 for digit '5' in prose"


# ─────────────────────────────────────────────────────────────────────────────
# Integration: parse → transform → save → check no URL duplication
# ─────────────────────────────────────────────────────────────────────────────

def test_end_to_end_hyperlink_preservation():
    """
    Full parse→save cycle: a paragraph with a URL hyperlink and trailing text
    must survive the round-trip without URL duplication or text loss.
    """
    tmp_in_fd,  tmp_in  = tempfile.mkstemp(suffix=".docx")
    tmp_out_fd, tmp_out = tempfile.mkstemp(suffix=".docx")
    try:
        # Build a minimal DOCX with a hyperlink paragraph
        src_doc = docx.Document()
        _make_hyperlink_paragraph(
            src_doc,
            "Available at: ",
            "https://example.org/resource",
            " [Accessed: 1 Jan 2025].",
        )
        src_doc.save(tmp_in)

        # Parse
        parser = DocxParser(tmp_in)
        dom = parser.parse()
        assert len(dom.raw_paragraphs) >= 1

        # Save (no transformations applied — pure round-trip)
        parser.save_corrected_document(dom, tmp_out)

        # Load output and verify
        out_doc = docx.Document(tmp_out)
        out_texts = [p.text for p in out_doc.paragraphs if p.text.strip()]
        combined = " ".join(out_texts)

        url = "https://example.org/resource"
        after = "[Accessed: 1 Jan 2025]."

        assert url in combined, f"URL missing from output: {combined!r}"
        assert combined.count(url) == 1, f"URL duplicated: {combined!r}"
        assert after in combined, f"Post-link text lost: {combined!r}"

    finally:
        os.close(tmp_in_fd)
        os.close(tmp_out_fd)
        for f in (tmp_in, tmp_out):
            if os.path.exists(f):
                os.remove(f)
