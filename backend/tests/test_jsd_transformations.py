import os
import sys
import pytest
import docx


from journal_engine.parser import DocxParser
from journal_engine.classifier import StructureClassifier
from journal_engine.core.rules_db import ProfileDB
from journal_engine.core.orchestrator import EditorialOrchestrator
from journal_engine.core.transformer import DocumentTransformer
import journal_engine.checkers


def test_jsd_transformations_end_to_end():
    """
    End-to-end regression test for JSD journal transformations:
    1. Author name formatting to ALL CAPS and <Auth> / <Corresp> tagging.
    2. Heading capitalization (Level A ALL CAPS, Level B Title Case).
    3. Structural XML tagging (<AT>, <Auth>, <Corresp>, <Ack>, <Abs>...</Abs>, <Level A>, <Level B>, <Ref>, <BQ>...</BQ>).
    4. Document formatting preservation (paragraph count, tables, runs).
    """
    input_path = "reference materials/SI/JSD/JSD1455966_unedited.docx"
    if not os.path.exists(input_path):
        candidates = [
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "reference materials", "SI", "JSD", "JSD1455966_unedited.docx"),
            os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "docs", "reference_materials", "reference_materials", "SI", "JSD", "JSD1455966_unedited.docx"),
        ]
        for c in candidates:
            if os.path.exists(c):
                input_path = c
                break
    output_path = "output_reference/JSD1455966_e2e_verification.docx"
    
    # 1. Pipeline Execution
    parser = DocxParser(input_path)
    dom = parser.parse()
    classifier = StructureClassifier()
    dom = classifier.classify(dom)
    profile = ProfileDB.load_profile("jsd.json")
    orchestrator = EditorialOrchestrator(profile)
    issues, queries, notes, score = orchestrator.run_pipeline(dom)
    
    # 2. Apply transformations
    applied_editorial = DocumentTransformer.apply_editorial_transformations(dom, issues, profile)
    applied_bq = DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)
    
    # Verify transformations were registered and applied
    assert len(applied_editorial) > 0, "No editorial transformations applied!"
    assert len(applied_bq) > 0, "No block quotes converted!"
    
    # Save output DOCX
    os.makedirs("output_reference", exist_ok=True)
    parser.save_corrected_document(dom, output_path)
    
    # 3. Inspect saved DOCX
    doc = docx.Document(output_path)
    paras = doc.paragraphs
    
    # A. Check Article Title tag
    p4 = paras[4].text.strip()
    assert p4.startswith("<AT>"), f"Expected <AT> at para 4, got: {p4}"
    
    # B. Check Author Formatting & Tags
    # Para 7: Katrin Kohl (corresponding)
    p7 = paras[7].text.strip()
    assert p7.startswith("<Corresp><Auth>"), f"Expected <Corresp><Auth> at para 7, got: {p7}"
    assert "KATRIN KOHL" in p7, f"Expected author Katrin Kohl in ALL CAPS, got: {p7}"
    
    # Paras 8, 9, 10: Other authors
    p8 = paras[8].text.strip()
    assert p8.startswith("<Auth>"), f"Expected <Auth> at para 8, got: {p8}"
    assert "CHARLES HOPKINS" in p8, f"Expected Charles Hopkins in ALL CAPS, got: {p8}"
    
    p9 = paras[9].text.strip()
    assert p9.startswith("<Auth>"), f"Expected <Auth> at para 9, got: {p9}"
    assert "ISABEL TOMAN" in p9, f"Expected Isabel Toman in ALL CAPS, got: {p9}"
    
    p10 = paras[10].text.strip()
    assert p10.startswith("<Auth>"), f"Expected <Auth> at para 10, got: {p10}"
    assert "HILLIGJE VAN" in p10, f"Expected Hilligje van't Land in ALL CAPS, got: {p10}"
    
    # C. Check Acknowledgement tag
    p12 = paras[12].text.strip()
    assert p12.startswith("<Ack>"), f"Expected <Ack> at para 12, got: {p12}"
    
    # D. Check Abstract tagging
    p16 = paras[16].text.strip()
    assert p16.startswith("<Abs>"), f"Expected <Abs> at para 16, got: {p16}"
    assert p16.endswith("</Abs>"), f"Expected </Abs> at para 16, got: {p16}"
    
    # E. Check Level A Headings (ALL CAPS + <Level A>)
    p18 = paras[18].text.strip()
    assert p18 == "<Level A>INTRODUCTION", f"Expected <Level A>INTRODUCTION, got: {p18}"
    
    p25 = paras[25].text.strip()
    assert p25 == "<Level A>LITERATURE REVIEW DESIGN", f"Expected <Level A>LITERATURE REVIEW DESIGN, got: {p25}"
    
    p32 = paras[32].text.strip()
    assert p32 == "<Level A>FINDINGS", f"Expected <Level A>FINDINGS, got: {p32}"
    
    p89 = paras[89].text.strip()
    assert p89 == "<Level A>LIMITATIONS AND FUTURE RESEARCH", f"Expected <Level A>LIMITATIONS AND FUTURE RESEARCH, got: {p89}"
    
    p92 = paras[92].text.strip()
    assert p92 == "<Level A>CONCLUSION, WAYS FORWARD", f"Expected <Level A>CONCLUSION, WAYS FORWARD, got: {p92}"
    
    # F. Check Level B Headings (Title Case + <Level B>)
    p33 = paras[33].text.strip()
    assert p33.startswith("<Level B>"), f"Expected <Level B> at para 33, got: {p33}"
    assert p33 == "<Level B>A Brief Overview on the WIA in the Literature", f"Expected Title Case at para 33, got: {p33}"
    
    p46 = paras[46].text.strip()
    assert p46.startswith("<Level B>"), f"Expected <Level B> at para 46, got: {p46}"
    assert p46 == "<Level B>Moving From an Ideal WIA to Highlighting Diversity Through Considering Compositions of the WIA", f"Expected Title Case at para 46, got: {p46}"
    
    p51 = paras[51].text.strip()
    assert p51.startswith("<Level B>"), f"Expected <Level B> at para 51, got: {p51}"
    assert p51 == "<Level B>Embracing Different Perspectives on the WIA", f"Expected Title Case at para 51, got: {p51}"
    
    p62 = paras[62].text.strip()
    assert p62.startswith("<Level B>"), f"Expected <Level B> at para 62, got: {p62}"
    assert p62 == "<Level B>The 14 Core Components", f"Expected Title Case at para 62, got: {p62}"
    
    # G. Check References tag
    p95 = paras[95].text.strip()
    assert p95 == "<Ref>References", f"Expected <Ref>References at para 95, got: {p95}"
    
    # H. Check Block Quotes
    p39 = paras[39].text.strip()
    assert p39.startswith("<BQ>"), f"Expected <BQ> at para 39, got: {p39}"
    assert not p39.startswith("<BQ><BQ>"), f"Expected single <BQ> tag at para 39, got duplicate: {p39[:20]}"
    
    p42 = paras[42].text.strip()
    assert p42.startswith("<BQ>"), f"Expected <BQ> at para 42, got: {p42}"
    assert not p42.startswith("<BQ><BQ>"), f"Expected single <BQ> tag at para 42, got duplicate: {p42[:20]}"


def test_block_quote_already_tagged_preserved():
    """Paragraph already tagged with <BQ> must not be re-tagged or receive duplicate <BQ><BQ>."""
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.transformer import DocumentTransformer

    dom = DocumentDOM()
    quote_text = " ".join(["word"] * 50)
    para = Paragraph(
        id="p1",
        style_name="Normal",
        text=f"<BQ>{quote_text}</BQ>",
        runs=[Run(text=f"<BQ>{quote_text}</BQ>")],
        source="body",
        docx_para_index=0
    )
    dom.raw_paragraphs.append(para)

    profile = {"block_quote_threshold_words": 45}
    applied = DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)

    assert len(applied) == 0, "Already tagged block quote should not trigger new transformation"
    assert para.text == f"<BQ>{quote_text}</BQ>"
    assert not para.text.startswith("<BQ><BQ>")


def test_block_quote_requires_tagging():
    """Un-tagged quotation exceeding threshold words must receive exactly one <BQ> and </BQ>."""
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.transformer import DocumentTransformer

    dom = DocumentDOM()
    quote_text = " ".join(["sustainability"] * 50)
    para = Paragraph(
        id="p1",
        style_name="Normal",
        text=f'“{quote_text}”',
        runs=[Run(text=f'“{quote_text}”')],
        source="body",
        docx_para_index=0
    )
    dom.raw_paragraphs.append(para)

    profile = {"block_quote_threshold_words": 45}
    applied = DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)

    assert len(applied) == 1
    assert para.text.startswith("<BQ>")
    assert para.text.endswith("</BQ>")
    assert not para.text.startswith("<BQ><BQ>")


def test_block_quote_idempotency_repeated_calls():
    """Calling block quote transformations repeatedly must produce identical results without duplicating tags."""
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.transformer import DocumentTransformer

    dom = DocumentDOM()
    quote_text = " ".join(["pedagogy"] * 52)
    para = Paragraph(
        id="p1",
        style_name="Normal",
        text=f'"{quote_text}"',
        runs=[Run(text=f'"{quote_text}"')],
        source="body",
        docx_para_index=0
    )
    dom.raw_paragraphs.append(para)

    profile = {"block_quote_threshold_words": 45}
    # Pass 1
    applied1 = DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)
    text_pass1 = para.text
    assert len(applied1) == 1

    # Pass 2 (immediate repeat)
    applied2 = DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)
    text_pass2 = para.text
    assert len(applied2) == 0
    assert text_pass1 == text_pass2
    assert not para.text.startswith("<BQ><BQ>")


def test_ordinary_quoted_prose_not_converted_to_block_quote():
    """Quotations under the 45-word threshold must remain ordinary inline quotes without <BQ> tags."""
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.transformer import DocumentTransformer

    dom = DocumentDOM()
    short_quote = "Education for sustainable development is essential for all learners."
    para = Paragraph(
        id="p1",
        style_name="Normal",
        text=f'As noted by researchers, "{short_quote}" throughout institutional curricula.',
        runs=[Run(text=f'As noted by researchers, "{short_quote}" throughout institutional curricula.')],
        source="body",
        docx_para_index=0
    )
    dom.raw_paragraphs.append(para)

    profile = {"block_quote_threshold_words": 45}
    applied = DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)

    assert len(applied) == 0
    assert "<BQ>" not in para.text
    assert "</BQ>" not in para.text


def test_block_quote_malformed_tags_handling():
    """Paragraph with missing closing </BQ> receives closing tag without duplicating opening <BQ>."""
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.transformer import DocumentTransformer
    from journal_engine.core.models import Issue, RuleExplanation

    dom = DocumentDOM()
    quote_text = "This is a block quotation with an opening tag but an accidental omission of the closing boundary tag."
    para = Paragraph(
        id="p1",
        style_name="Normal",
        text=f"<BQ>{quote_text}",
        runs=[Run(text=f"<BQ>{quote_text}")],
        source="body",
        docx_para_index=0
    )
    dom.raw_paragraphs.append(para)

    # Simulate issue from JSDTaggingChecker flagging missing </BQ>
    issue = Issue(
        rule_id="JSD_ARTICLE_STRUCTURE_TAGGING_001",
        category="Structure",
        severity="Warning",
        message="Missing JSD Block Quotation boundary tag(s) (<BQ>...</BQ>).",
        original=f"<BQ>{quote_text}",
        corrected=f"<BQ>{quote_text}</BQ>",
        context="<BQ>",
        para_index=0,
        status="Fail"
    )

    profile = {"block_quote_threshold_words": 45}
    # 1. Apply editorial transformations
    applied_ed = DocumentTransformer.apply_editorial_transformations(dom, [issue], profile)
    # 2. Apply block quote formatting
    applied_bq = DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)

    assert para.text.startswith("<BQ>")
    assert para.text.endswith("</BQ>")
    assert not para.text.startswith("<BQ><BQ>"), "Must not create nested/duplicate opening tags"
    assert not para.text.endswith("</BQ></BQ>"), "Must not create nested/duplicate closing tags"
    assert para.text.count("<BQ>") == 1
    assert para.text.count("</BQ>") == 1


def test_block_quote_missing_opening_tag_repaired():
    """Paragraph with missing opening <BQ> receives opening tag without duplicating closing </BQ>."""
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.transformer import DocumentTransformer
    from journal_engine.core.models import Issue

    dom = DocumentDOM()
    quote_text = "This is a block quotation with a closing tag but an accidental omission of the opening tag."
    para = Paragraph(
        id="p1",
        style_name="Normal",
        text=f"{quote_text}</BQ>",
        runs=[Run(text=f"{quote_text}</BQ>")],
        source="body",
        docx_para_index=0
    )
    dom.raw_paragraphs.append(para)

    issue = Issue(
        rule_id="JSD_ARTICLE_STRUCTURE_TAGGING_001",
        category="Structure",
        severity="Warning",
        message="Missing JSD Block Quotation boundary tag(s) (<BQ>...</BQ>).",
        original=f"{quote_text}</BQ>",
        corrected=f"<BQ>{quote_text}</BQ>",
        context="<BQ>",
        para_index=0,
        status="Fail"
    )

    profile = {"block_quote_threshold_words": 45}
    DocumentTransformer.apply_editorial_transformations(dom, [issue], profile)
    DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)

    assert para.text.startswith("<BQ>")
    assert para.text.endswith("</BQ>")
    assert not para.text.startswith("<BQ><BQ>")
    assert not para.text.endswith("</BQ></BQ>")
    assert para.text.count("<BQ>") == 1
    assert para.text.count("</BQ>") == 1


def test_block_quote_nested_tags_normalized():
    """Paragraph with nested/duplicate <BQ><BQ> tags is normalized to exactly one pair of <BQ>...</BQ>."""
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.transformer import DocumentTransformer
    from journal_engine.core.models import Issue

    dom = DocumentDOM()
    quote_text = "This paragraph accidentally has nested or duplicated block quote tags from manual author input."
    para = Paragraph(
        id="p1",
        style_name="Normal",
        text=f"<BQ><BQ>{quote_text}</BQ></BQ>",
        runs=[Run(text=f"<BQ><BQ>{quote_text}</BQ></BQ>")],
        source="body",
        docx_para_index=0
    )
    dom.raw_paragraphs.append(para)

    issue = Issue(
        rule_id="JSD_ARTICLE_STRUCTURE_TAGGING_001",
        category="Structure",
        severity="Warning",
        message="Missing JSD Block Quotation boundary tag(s) (<BQ>...</BQ>).",
        original=para.text,
        corrected=f"<BQ>{quote_text}</BQ>",
        context="<BQ>",
        para_index=0,
        status="Fail"
    )

    profile = {"block_quote_threshold_words": 45}
    DocumentTransformer.apply_editorial_transformations(dom, [issue], profile)
    DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)

    assert para.text == f"<BQ>{quote_text}</BQ>"
    assert para.text.count("<BQ>") == 1
    assert para.text.count("</BQ>") == 1


def test_block_quote_unrelated_inline_tags_preserved():
    """Unrelated inline tags/formatting inside a block quote are preserved without corruption."""
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.transformer import DocumentTransformer

    dom = DocumentDOM()
    quote_words = ["pedagogy"] * 48
    inner_text = f"The implementation of {' '.join(quote_words)} remained robust."
    runs = [
        Run(text=f'"{inner_text[:30]}'),
        Run(text="UNESCO guidelines", is_italic=True),
        Run(text=f'{inner_text[30:]}"')
    ]
    full_text = "".join(r.text for r in runs)
    para = Paragraph(
        id="p1",
        style_name="Normal",
        text=full_text,
        runs=runs,
        source="body",
        docx_para_index=0
    )
    dom.raw_paragraphs.append(para)

    profile = {"block_quote_threshold_words": 45}
    applied = DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)

    assert len(applied) == 1
    assert para.text.startswith("<BQ>")
    assert para.text.endswith("</BQ>")
    assert para.text.count("<BQ>") == 1
    assert para.text.count("</BQ>") == 1
    assert "UNESCO guidelines" in para.text


def test_write_runs_back_preserves_last_rendered_page_break():
    """
    Regression test ensuring _write_runs_back:
    1. Preserves w:lastRenderedPageBreak elements in unchanged runs by skipping redundant writes.
    2. Preserves w:lastRenderedPageBreak elements in modified runs by retaining the tag before w:t.
    """
    from journal_engine.parser.docx_parser import _write_runs_back
    from journal_engine.dom import Paragraph, Run
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls

    doc = docx.Document()
    p = doc.add_paragraph()
    r1 = p.add_run("Unchanged run")
    r2 = p.add_run("Original text")

    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    ns = nsdecls("w")
    lpb1 = parse_xml(f"<w:lastRenderedPageBreak {ns}/>")
    lpb2 = parse_xml(f"<w:lastRenderedPageBreak {ns}/>")
    r1._r.insert(0, lpb1)
    r2._r.insert(0, lpb2)

    dom_p = Paragraph(
        id="p1",
        style_name="Normal",
        text="Unchanged runUpdated text",
        runs=[
            Run(text="Unchanged run"),
            Run(text="Updated text"),
        ],
        source="body",
        docx_para_index=0,
    )

    _write_runs_back(p, dom_p)

    # Verify r1 unchanged and retained page break
    assert len(r1._r.findall(f"{{{W_NS}}}lastRenderedPageBreak")) == 1
    assert r1.text == "Unchanged run"

    # Verify r2 updated and retained page break
    assert len(r2._r.findall(f"{{{W_NS}}}lastRenderedPageBreak")) == 1
    assert r2.text == "Updated text"




