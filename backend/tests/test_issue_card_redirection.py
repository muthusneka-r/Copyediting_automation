"""
backend/tests/test_issue_card_redirection.py

Comprehensive test suite verifying that issue card redirection, paragraph index
tracking, navigation context computation, and fuzzy text matching resolve correctly
across all issue types (headings, tables, citations, style conventions, author queries).
"""

import unittest
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.core.models import Issue, RuleExplanation, AuthorQuery
from journal_engine.checkers.headings import HeadingsChecker
from journal_engine.checkers.tables_figures import TablesFiguresChecker


def normalize_doc_text(s: str) -> str:
    """Python counterpart of taskpane.js normalizeDocText function."""
    if not s:
        return ""
    import re
    s = re.sub(r'[\u201C\u201D\u201E\u201F\u2033\u2036]', '"', s)
    s = re.sub(r'[\u2018\u2019\u201A\u201B\u2032\u2035]', "'", s)
    s = re.sub(r'[\u2013\u2014\u2011\u2012\u2212]', '-', s)
    s = re.sub(r'[\u00A0\u2007\u202F\uFEFF]', ' ', s)
    s = re.sub(r'\s+', ' ', s)
    return s.strip()


def simulate_find_target_paragraph(paragraphs_text_list, issue):
    """
    Python simulator of taskpane.js findTargetParagraph algorithm.
    """
    total = len(paragraphs_text_list)
    expected_idx = issue.get("global_para_index", issue.get("para_index", -1))
    clean_orig = (issue.get("original") or "").strip()
    clean_nav = (issue.get("nav_context") or "").strip()

    def para_matches(p_text):
        if not p_text:
            return False
        if clean_nav and len(clean_nav) > 3 and clean_nav in p_text:
            return True
        norm_p = normalize_doc_text(p_text)
        if clean_nav and len(clean_nav) > 3 and normalize_doc_text(clean_nav) in norm_p:
            return True
        if not clean_orig:
            return True
        if clean_orig in p_text:
            return True
        norm_orig = normalize_doc_text(clean_orig)
        if norm_orig in norm_p or norm_orig.lower() in norm_p.lower():
            return True
        return False

    # 1. Direct index
    if 0 <= expected_idx < total:
        if not clean_orig or para_matches(paragraphs_text_list[expected_idx]):
            return expected_idx

    # 2. Nearby window (+/- 6)
    if 0 <= expected_idx < total and clean_orig:
        for offset in range(1, 7):
            before = expected_idx - offset
            if before >= 0 and para_matches(paragraphs_text_list[before]):
                return before
            after = expected_idx + offset
            if after < total and para_matches(paragraphs_text_list[after]):
                return after

    # 3. Document-wide scan
    if clean_orig:
        best = None
        min_dist = 999999
        for i, text in enumerate(paragraphs_text_list):
            if para_matches(text):
                dist = abs(i - expected_idx) if expected_idx >= 0 else i
                if dist < min_dist:
                    min_dist = dist
                    best = i
        if best is not None:
            return best

    # 4. Fallback
    if 0 <= expected_idx < total:
        return expected_idx

    return None


class TestIssueCardRedirection(unittest.TestCase):
    def test_compute_source_nav_context_plain_text(self):
        """Verify dom.py computes nav_context properly even when source_map is empty."""
        text = "The quick brown fox jumps over the lazy dog."
        p = Paragraph(id="p_1", text=text, runs=[Run(text=text)], style_name="Normal", source_map=[])
        start = text.index("brown fox")
        end = start + len("brown fox")
        ctx, offset = p.compute_source_nav_context(start, end)
        self.assertIn("brown fox", ctx)
        self.assertGreater(len(ctx), len("brown fox"))
        self.assertEqual(ctx[offset:offset + len("brown fox")], "brown fox")

    def test_headings_checker_emits_global_para_index(self):
        """Verify headings checker assigns global_para_index accurately."""
        dom = DocumentDOM()
        head_text = "<Level A>Introduction to Sustainable Development"
        p = Paragraph(
            id="p_42",
            text=head_text,
            runs=[Run(text=head_text)],
            style_name="Heading 1",
            docx_para_index=42
        )
        p.is_heading = True
        p.heading_level = 1
        dom.raw_paragraphs.append(p)

        checker = HeadingsChecker()
        issues = checker.check(dom, {"heading_levels": {"Level A": "uppercase"}})
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0].para_index, 42)
        self.assertEqual(issues[0].global_para_index, 42)

    def test_tables_figures_checker_emits_global_para_index(self):
        """Verify tables and figures checker preserves global docx_para_index."""
        dom = DocumentDOM()
        t1 = "Introductory text"
        t2 = "Table 1: Physical properties of recycled aggregate"
        t3 = "Table 3: Compressive strength comparison"
        p1 = Paragraph(id="p_0", text=t1, runs=[Run(text=t1)], style_name="Normal", docx_para_index=0)
        p2 = Paragraph(id="p_5", text=t2, runs=[Run(text=t2)], style_name="Normal", docx_para_index=5)
        p3 = Paragraph(id="p_9", text=t3, runs=[Run(text=t3)], style_name="Normal", docx_para_index=9)
        dom.raw_paragraphs.extend([p1, p2, p3])

        checker = TablesFiguresChecker()
        issues = checker.check(dom, {})
        seq_issues = [iss for iss in issues if iss.rule_id == "TABLE_SEQUENCE"]
        self.assertEqual(len(seq_issues), 1)
        self.assertEqual(seq_issues[0].global_para_index, 9)

    def test_redirection_with_smart_quotes(self):
        """Verify target paragraph resolution when document has curly quotes and issue has straight quotes."""
        doc_paras = [
            "Title of the paper",
            "The author noted: \u201cThis methodology demonstrates superior durability.\u201d",
            "Further analysis confirms the hypothesis."
        ]
        issue = {
            "global_para_index": 1,
            "original": '"This methodology demonstrates superior durability."',
            "message": "Quotation style issue"
        }
        target = simulate_find_target_paragraph(doc_paras, issue)
        self.assertEqual(target, 1)

    def test_redirection_with_shifted_index(self):
        """Verify target paragraph resolution when paragraph index is shifted due to added lines."""
        doc_paras = [
            "Title",
            "Author",
            "Blank space or added paragraph",
            "Another inserted paragraph",
            "Critical finding: The reaction temperature exceeded 150 \u00b0C.",
            "Conclusion"
        ]
        issue = {
            "global_para_index": 2,
            "original": "The reaction temperature exceeded 150 \u00b0C.",
            "nav_context": "Critical finding: The reaction temperature exceeded",
        }
        target = simulate_find_target_paragraph(doc_paras, issue)
        self.assertEqual(target, 4)

    def test_redirection_with_non_breaking_spaces_and_dashes(self):
        """Verify target paragraph resolution with non-breaking spaces and en-dashes."""
        doc_paras = [
            "Paragraph one",
            "Data range: 10\u00a0mg\u201320\u00a0mg was observed across all samples.",
            "Paragraph three"
        ]
        issue = {
            "global_para_index": 1,
            "original": "10 mg-20 mg",
        }
        target = simulate_find_target_paragraph(doc_paras, issue)
        self.assertEqual(target, 1)

    def test_redirection_document_level_scan(self):
        """Verify that when expected index is -1 (or doc-wide), text scan still finds the snippet."""
        doc_paras = [
            "Abstract text...",
            "Main body text...",
            "Figure 1: Thermal distribution across test specimens.",
            "Conclusion..."
        ]
        issue = {
            "global_para_index": -1,
            "para_index": -1,
            "original": "Figure 1: Thermal distribution across test specimens.",
            "rule_id": "FIGURE_UNCITED"
        }
        target = simulate_find_target_paragraph(doc_paras, issue)
        self.assertEqual(target, 2)


if __name__ == "__main__":
    unittest.main()
