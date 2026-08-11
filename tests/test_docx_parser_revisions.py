"""
tests/test_docx_parser_revisions.py

Unit tests to verify that the DocxParser correctly processes Track Changes
revisions:
- Includes normal runs (<w:r>).
- Includes inserted runs (<w:ins>/<w:r>).
- Ignores deleted runs (<w:del>).
"""
import os
import sys
import tempfile
import docx

# Make sure the src package is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.parser import DocxParser


def test_docx_parser_ignores_deletions_and_keeps_insertions():
    # Create a temporary docx file with revisions
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".docx")
    try:
        doc = docx.Document()
        p = doc.add_paragraph()
        
        # Add normal text
        p.add_run("This is ")
        
        # Manually construct XML for deleted and inserted text to simulate Track Changes
        # <w:del><w:r><w:delText>deleted text</w:delText></w:r></w:del>
        # <w:ins><w:r><w:t>inserted text</w:t></w:r></w:ins>
        p_elem = p._element
        
        # Namespace map
        nsmap = p_elem.nsmap
        w_ns = nsmap.get('w', 'http://schemas.openxmlformats.org/wordprocessingml/2006/main')
        
        # 1. Add deleted text element
        w_del = docx.oxml.OxmlElement('w:del')
        w_r_del = docx.oxml.OxmlElement('w:r')
        w_delText = docx.oxml.OxmlElement('w:delText')
        w_delText.text = "bad "
        w_r_del.append(w_delText)
        w_del.append(w_r_del)
        p_elem.append(w_del)
        
        # 2. Add inserted text element
        w_ins = docx.oxml.OxmlElement('w:ins')
        w_r_ins = docx.oxml.OxmlElement('w:r')
        w_t_ins = docx.oxml.OxmlElement('w:t')
        w_t_ins.text = "good "
        w_r_ins.append(w_t_ins)
        w_ins.append(w_r_ins)
        p_elem.append(w_ins)
        
        # Add final normal text
        p.add_run("result.")
        
        doc.save(tmp_path)
        
        # Parse using DocxParser
        parser = DocxParser(tmp_path)
        dom = parser.parse()
        
        assert len(dom.raw_paragraphs) == 1
        para = dom.raw_paragraphs[0]
        
        # Effective text should include "good " and ignore "bad "
        assert para.text == "This is good result."
        
        # Verify run count
        run_texts = [r.text for r in para.runs]
        assert "good " in run_texts
        assert "bad " not in run_texts

    finally:
        os.close(tmp_fd)
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
