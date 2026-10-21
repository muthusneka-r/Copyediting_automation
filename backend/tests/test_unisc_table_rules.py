import pytest
import os
import json
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.checkers.tables_figures import TablesFiguresChecker
from journal_engine.checkers.accessibility import AccessibilityChecker
from journal_engine.checkers.style_conventions import StyleConventionsChecker
from journal_engine.rules.engine import RuleEngine

CONFIG_PATH = os.path.join(
    os.path.dirname(__file__), "..", "configs", "unisc_risepoint.json"
)

UNISC_PROFILE = {
    "publisher": "UniSC Risepoint",
    "heading_case": "sentence_case",
    "numbers_1_9_spelled_out": True
}

JSD_PROFILE = {
    "publisher": "JSD Journal",
    "heading_levels": {"Level A": "uppercase", "Level B": "title_case"},
    "numbers_1_9_spelled_out": True
}

SAGE_INDIA_PROFILE = {
    "publisher": "Sage India",
    "language_variant": "en-GB"
}


def _p(pid: str, text: str, source: str = "body", style: str = "Normal", docx_idx: int = None) -> Paragraph:
    return Paragraph(
        id=pid,
        text=text,
        runs=[Run(text=text)] if text else [],
        source=source,
        style_name=style,
        docx_para_index=docx_idx
    )


@pytest.fixture
def rule_engine():
    return RuleEngine(config_path=CONFIG_PATH)


class TestTableCaptionFormat:
    """UniSC §4.15: Table captions must use colon separator after table number."""

    def test_caption_colon_format_valid(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: Key performance indicators"),
            _p("p2", "As shown in table 6.1, metrics improve.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        format_issues = [i for i in issues if i.rule_id == "TABLE_CAPTION_FORMAT"]
        assert len(format_issues) == 0

    def test_caption_hyphen_or_period_separator_flagged(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1 - Key performance indicators"),
            _p("p2", "Table 6.2. Comparison of algorithms"),
            _p("p3", "Table 6.3 — Architecture overview"),
            _p("p4", "Refer to table 6.1, table 6.2 and table 6.3.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        format_issues = [i for i in issues if i.rule_id == "TABLE_CAPTION_FORMAT"]
        assert len(format_issues) == 3
        assert "Table 6.1" in format_issues[0].message
        assert "Table 6.2" in format_issues[1].message
        assert "Table 6.3" in format_issues[2].message


class TestTableCaptionSentenceCase:
    """UniSC §4.15: Sentence case for captions (e.g. Table 1: Model of reflection)."""

    def test_caption_sentence_case_valid(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: Model of reflection"),
            _p("p2", "Table 6.2: Overview of UniSC courseware architecture"),
            _p("p3", "Table 6.3: Evaluation of AI and ML parameters"),
            _p("p4", "See table 6.1, table 6.2, and table 6.3.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        case_issues = [i for i in issues if i.rule_id == "TABLE_CAPTION_SENTENCE_CASE"]
        assert len(case_issues) == 0

    def test_caption_title_case_flagged(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: Summary of Key Terms and Definitions"),
            _p("p2", "In table 6.1 we provide summaries.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        case_issues = [i for i in issues if i.rule_id == "TABLE_CAPTION_SENTENCE_CASE"]
        assert len(case_issues) == 1
        assert "sentence case" in case_issues[0].message


class TestTableCaptionPunctuation:
    """UniSC §6: Full stops after captions that are full sentences; omitted after nominal phrases."""

    def test_nominal_fragment_without_full_stop_passes(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: Summary of key terms"),
            _p("p2", "In table 6.1 we provide terms.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        punc_issues = [i for i in issues if i.rule_id == "TABLE_CAPTION_PUNCTUATION"]
        assert len(punc_issues) == 0

    def test_nominal_fragment_with_trailing_full_stop_flagged(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: Summary of key terms."),
            _p("p2", "In table 6.1 we provide terms.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        punc_issues = [i for i in issues if i.rule_id == "TABLE_CAPTION_PUNCTUATION"]
        assert len(punc_issues) == 1
        assert "title phrase" in punc_issues[0].message

    def test_full_sentence_with_full_stop_passes(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: This table summarises the core requirements for project submission."),
            _p("p2", "In table 6.1 we show submissions.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        punc_issues = [i for i in issues if i.rule_id == "TABLE_CAPTION_PUNCTUATION"]
        assert len(punc_issues) == 0

    def test_full_sentence_without_full_stop_flagged(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: This table summarises the core requirements for project submission"),
            _p("p2", "In table 6.1 we show submissions.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        punc_issues = [i for i in issues if i.rule_id == "TABLE_CAPTION_PUNCTUATION"]
        assert len(punc_issues) == 1
        assert "full sentence" in punc_issues[0].message


class TestTableNumberingAndDuplicates:
    """Validates sequence, module-dotted numbering, and duplicate table number detection."""

    def test_duplicate_table_number_flagged(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: First table"),
            _p("p2", "Table 6.1: Duplicate table with same number"),
            _p("p3", "Refer to table 6.1 in text.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        dup_issues = [i for i in issues if i.rule_id == "TABLE_DUPLICATE_NUMBER"]
        assert len(dup_issues) == 1
        assert "Duplicate Table number" in dup_issues[0].message

    def test_dotted_numbering_sequence_and_gap(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: First table"),
            _p("p2", "Table 6.3: Third table with gap"),
            _p("p3", "Refer to table 6.1 and table 6.3.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        seq_issues = [i for i in issues if i.rule_id == "TABLE_SEQUENCE"]
        assert len(seq_issues) == 1
        assert "expected 'Table 6.2'" in seq_issues[0].message


class TestTableReferencesAndDirectionalRules:
    """UniSC §1, §4.2, §4.15: Directional references and uncited table checks."""

    def test_uncited_table_warning(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: Summary of key terms"),
            _p("p2", "The narrative here does not mention the table.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        uncited = [i for i in issues if i.rule_id == "TABLE_UNCITED"]
        assert len(uncited) == 1

    def test_uncited_table_distinguishes_table_cells_and_storyboard_instructions(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: Summary of key terms"),
            # Mention in another table's cell: must NOT count as body citation
            _p("tc", "See Table 6.1 for definitions.", source="table:1:r0c0"),
            # Mention in instructional storyboard template box: must NOT count as body citation
            _p("sb", "Put in-page component content into a single-cell table (as per Table 6.1).", source="body"),
            # Actual body text mentions nothing
            _p("p2", "The core concept of fluid dynamics involves continuity.", source="body")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        uncited = [i for i in issues if i.rule_id == "TABLE_UNCITED"]
        assert len(uncited) == 1
        assert "Table 6.1" in uncited[0].message

    def test_directional_reference_patterns(self, rule_engine):
        examples = [
            "The parameters are summarised in the table below.",
            "As shown in the table above, results are consistent.",
            "Details are listed in the following table for review.",
            "From the following table, it can be seen that rates rise."
        ]
        for ex in examples:
            p = _p("p", ex, source="body")
            results = rule_engine.process_paragraph(p, para_index=0, dry_run=True)
            assert any(r.rule_id == "UNISC_DIRECTIONAL_REFERENCE" for r in results), f"Failed to flag: '{ex}'"


class TestTableNotesTerminalPeriod:
    """UniSC §5.2: Final full stop included after every note or source line."""

    def test_table_note_terminal_period_enforced(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 6.1: Overview of metrics"),
            _p("p2", "Note: Values are expressed as mean ± SD"),
            _p("p3", "Notes: Adapted from Smith (2020)."),
            _p("p4", "Table 6.1 is shown above.")
        ]
        checker = TablesFiguresChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        note_issues = [i for i in issues if i.rule_id == "TABLE_NOTE_TERMINAL_PERIOD"]
        assert len(note_issues) == 1
        assert "mean ± SD" in note_issues[0].original


class TestTableCellContentRules:
    """Table cells must be exempt from narrative number-spelling (1-9)."""

    def test_table_cell_number_spelling_exemption(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            # In table cell: numbers 1-9 should NOT be flagged
            _p("tc1", "4 items", source="table:0:r1c1", docx_idx=0),
            # In body paragraph: numbers 1-9 should be flagged
            _p("b1", "There were 4 items in the study.", source="body", docx_idx=1)
        ]
        checker = StyleConventionsChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        num_issues = [i for i in issues if i.rule_id == "NUMBER_SPELLING_1_9"]
        assert len(num_issues) == 1
        assert num_issues[0].para_index == 1
        assert num_issues[0].original == "4"


class TestTableAccessibilityHeaders:
    """WCAG 1.3.1: Data tables require non-empty header rows; storyboard boxes exempt."""

    def test_multi_row_table_with_headers_passes(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Header 1", source="table:0:r0c0"),
            _p("p2", "Header 2", source="table:0:r0c1"),
            _p("p3", "Data 1", source="table:0:r1c0"),
            _p("p4", "Data 2", source="table:0:r1c1"),
        ]
        checker = AccessibilityChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        assert not any(i.rule_id == "TABLE_ACCESSIBILITY_HEADER" for i in issues)

    def test_multi_row_table_missing_headers_flagged(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p0", "Table 6.1: Data Table Summary"),
            _p("p1", "", source="table:0:r0c0", style="Table Header"),
            _p("p2", "", source="table:0:r0c1", style="Table Header"),
            _p("p3", "Data 1", source="table:0:r1c0"),
            _p("p4", "Data 2", source="table:0:r1c1"),
        ]
        checker = AccessibilityChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        hdr_issues = [i for i in issues if i.rule_id == "TABLE_ACCESSIBILITY_HEADER"]
        assert len(hdr_issues) == 1

    def test_single_cell_storyboard_component_exempt(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Put in-page component content into a single-cell table.", source="table:0:r0c0")
        ]
        checker = AccessibilityChecker()
        issues = checker.check(dom, UNISC_PROFILE)
        assert not any(i.rule_id == "TABLE_ACCESSIBILITY_HEADER" for i in issues)


class TestProfileIsolation:
    """Verifies that UniSC table rules do not alter JSD or Sage India behavior."""

    def test_jsd_title_case_caption_not_flagged(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 1: Summary of Key Terms and Definitions"),
            _p("p2", "Table 1 describes findings.")
        ]
        checker = TablesFiguresChecker()
        issues_jsd = checker.check(dom, JSD_PROFILE)
        assert not any(i.rule_id == "TABLE_CAPTION_SENTENCE_CASE" for i in issues_jsd)

    def test_sage_india_table_caption_rules_isolated(self):
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            _p("p1", "Table 1 - Summary of Demographic Data"),
            _p("p2", "Note: Unadjusted values"),
            _p("p3", "As shown in Table 1.")
        ]
        checker = TablesFiguresChecker()
        issues_si = checker.check(dom, SAGE_INDIA_PROFILE)
        assert not any(i.rule_id == "TABLE_CAPTION_FORMAT" for i in issues_si)
        assert not any(i.rule_id == "TABLE_NOTE_TERMINAL_PERIOD" for i in issues_si)
