import os
import sys
import json
import docx
import pytest


from journal_engine.parser import DocxParser
from journal_engine.classifier import StructureClassifier
from journal_engine.core.rules_db import ProfileDB
from journal_engine.core.orchestrator import EditorialOrchestrator
from journal_engine.core.transformer import DocumentTransformer


def test_formatting_preservation_regression():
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
    output_path = "output_reference/JSD1455966_preservation_test.docx"
    
    # 1. Parse original document
    parser = DocxParser(input_path)
    dom = parser.parse()
    
    # Classify structure
    classifier = StructureClassifier()
    dom = classifier.classify(dom)
    
    # Load profile and run pipeline
    profile = ProfileDB.load_profile("jsd.json")
    orchestrator = EditorialOrchestrator(profile)
    issues, queries, notes, score = orchestrator.run_pipeline(dom)
    
    # Apply editorial transformations & block quotes
    DocumentTransformer.apply_editorial_transformations(dom, issues, profile)
    DocumentTransformer.apply_block_quote_tagging_and_formatting(dom, profile)
    
    # Save transformed docx
    os.makedirs("output_reference", exist_ok=True)
    parser.save_corrected_document(dom, output_path)
    
    # 2. Open original and processed documents for regression inspection
    doc_orig = docx.Document(input_path)
    doc_proc = docx.Document(output_path)
    
    # A. Paragraph Count & Tables Count Preservation
    assert len(doc_orig.paragraphs) == len(doc_proc.paragraphs), "Paragraph count altered!"
    assert len(doc_orig.tables) == len(doc_proc.tables), "Table count altered!"
    
    # B. Table Row & Cell Count Preservation
    for t_idx, (t_orig, t_proc) in enumerate(zip(doc_orig.tables, doc_proc.tables)):
        assert len(t_orig.rows) == len(t_proc.rows), f"Table {t_idx} row count altered!"
        for r_idx, (row_orig, row_proc) in enumerate(zip(t_orig.rows, t_proc.rows)):
            assert len(row_orig.cells) == len(row_proc.cells), f"Table {t_idx} Row {r_idx} cell count altered!"
            for c_idx, (cell_orig, cell_proc) in enumerate(zip(row_orig.cells, row_proc.cells)):
                assert len(cell_orig.paragraphs) == len(cell_proc.paragraphs), f"Table {t_idx} Cell ({r_idx},{c_idx}) paragraphs altered!"
    
    # C. Section Breaks Preservation
    assert len(doc_orig.sections) == len(doc_proc.sections), "Section count altered!"
    for s_idx, (sec_orig, sec_proc) in enumerate(zip(doc_orig.sections, doc_proc.sections)):
        assert sec_orig.page_height == sec_proc.page_height
        assert sec_orig.page_width == sec_proc.page_width
        assert sec_orig.top_margin == sec_proc.top_margin
        assert sec_orig.bottom_margin == sec_proc.bottom_margin
    
    # D. Inline Formatting Preservation (bold, italic, superscript, subscript)
    # Check body paragraphs that were NOT targeted by Level A heading or Author Caps
    checked_runs = 0
    preserved_bold = 0
    preserved_italic = 0
    for idx, (p_orig, p_proc) in enumerate(zip(doc_orig.paragraphs, doc_proc.paragraphs)):
        # Skip paragraphs with JSD tag prefixes (which modified text)
        if any(p_proc.text.startswith(tag) for tag in ["<AT>", "<Auth>", "<Level A>", "<Ref>", "<Ack>"]):
            continue
        
        for r_orig, r_proc in zip(p_orig.runs, p_proc.runs):
            checked_runs += 1
            if r_orig.bold is not None:
                assert r_orig.bold == r_proc.bold, f"Bold formatting corrupted at paragraph {idx} run '{r_orig.text[:20]}'"
                preserved_bold += 1
            if r_orig.italic is not None:
                assert r_orig.italic == r_proc.italic, f"Italic formatting corrupted at paragraph {idx} run '{r_orig.text[:20]}'"
                preserved_italic += 1
            if r_orig.font.name is not None:
                assert r_orig.font.name == r_proc.font.name, f"Font corrupted at paragraph {idx}"
            if r_orig.font.size is not None:
                assert r_orig.font.size == r_proc.font.size, f"Font size corrupted at paragraph {idx}"
    
    assert checked_runs > 50, "Insufficient runs checked!"
    print(f"Formatting preservation verified across {checked_runs} runs ({preserved_bold} bold, {preserved_italic} italic runs preserved).")
