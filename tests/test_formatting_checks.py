import sys
import os
import unittest
from unittest.mock import MagicMock

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.dom import Paragraph, Run, DocumentDOM
from journal_engine.language.engine import replace_text_in_paragraph_runs
from journal_engine.checkers.formatting import FormattingChecker

class TestFormattingChecks(unittest.TestCase):
    def test_run_formatting_preservation(self):
        # Create a paragraph with multiple runs having different bold/italic properties
        p = Paragraph(
            id="p1",
            style_name="Normal",
            text="The colur is bold and italic.",
            runs=[
                Run(text="The "),
                Run(text="colur", is_bold=True, is_italic=True),
                Run(text=" is bold and italic.")
            ]
        )
        # Apply the correction
        replace_text_in_paragraph_runs(p, "colur", "colour")
        
        # Verify the text is correct
        self.assertEqual(p.text, "The colour is bold and italic.")
        # Verify run count is preserved
        self.assertEqual(len(p.runs), 3)
        # Verify formatting of the corrected run is preserved
        self.assertEqual(p.runs[0].text, "The ")
        self.assertEqual(p.runs[0].is_bold, False)
        
        self.assertEqual(p.runs[1].text, "colour")
        self.assertEqual(p.runs[1].is_bold, True)
        self.assertEqual(p.runs[1].is_italic, True)
        
        self.assertEqual(p.runs[2].text, " is bold and italic.")
        self.assertEqual(p.runs[2].is_bold, False)

    def test_math_variable_italics_jsd_si(self):
        # Under SI/JSD, variables in equations (e.g., x = 5) must be italicized
        p = Paragraph(
            id="p1",
            style_name="Normal",
            text="where x = 5 is a value.",
            runs=[
                Run(text="where "),
                Run(text="x", is_italic=False),
                Run(text=" = 5 is a value.")
            ]
        )
        dom = DocumentDOM(raw_paragraphs=[p])
        checker = FormattingChecker()
        
        # SI profile should flag the non-italic variable 'x'
        si_profile = {"publisher": "Sage India"}
        issues = checker.check(dom, si_profile)
        self.assertTrue(any(iss.rule_id == "SI_MATH_VARIABLE_ITALIC" for iss in issues))

    def test_math_roman_numerals_operators_jsd_si(self):
        # Numerals and operators must be roman (not italic)
        p = Paragraph(
            id="p1",
            style_name="Normal",
            text="where x = 5 is a value.",
            runs=[
                Run(text="where x "),
                Run(text="=", is_italic=True),
                Run(text=" "),
                Run(text="5", is_italic=True),
                Run(text=" is a value.")
            ]
        )
        dom = DocumentDOM(raw_paragraphs=[p])
        checker = FormattingChecker()
        
        # SI profile should flag the italicized operator and numeral
        si_profile = {"publisher": "Sage India"}
        issues = checker.check(dom, si_profile)
        roman_issues = [iss for iss in issues if iss.rule_id == "SI_MATH_ROMAN_NUMERAL_OPERATOR"]
        self.assertEqual(len(roman_issues), 2)

    def test_table_headers_casing_and_unexplained_formatting(self):
        # Table header Title Case violation & unexplained formatting check
        p_hdr = Paragraph(
            id="p1",
            style_name="Normal",
            source="table:0:r0c0",
            text="employee names",
            runs=[
                Run(text="employee names", is_bold=True) # bold header is unexplained formatting
            ]
        )
        dom = DocumentDOM(raw_paragraphs=[p_hdr])
        checker = FormattingChecker()
        si_profile = {"publisher": "Sage India"}
        issues = checker.check(dom, si_profile)
        
        # Title case should be flagged
        self.assertTrue(any(iss.rule_id == "SI_TABLE_HEADER_CASE" for iss in issues))
        # Bold should trigger an AUTHOR QUERY
        self.assertTrue(any(iss.rule_id == "AUTHOR_QUERY" for iss in issues))

    def test_table_body_casing_and_unexplained_formatting(self):
        # Table body Sentence case violation & unexplained formatting check
        p_body = Paragraph(
            id="p2",
            style_name="Normal",
            source="table:0:r1c0",
            text="john Doe",
            runs=[
                Run(text="john Doe", is_italic=True) # italic is unexplained formatting
            ]
        )
        dom = DocumentDOM(raw_paragraphs=[p_body])
        checker = FormattingChecker()
        si_profile = {"publisher": "Sage India"}
        issues = checker.check(dom, si_profile)
        
        # Sentence case should be flagged
        self.assertTrue(any(iss.rule_id == "SI_TABLE_BODY_CASE" for iss in issues))
        # Italic should trigger an AUTHOR QUERY
        self.assertTrue(any(iss.rule_id == "AUTHOR_QUERY" for iss in issues))

    def test_unisc_conservative_formatting(self):
        # Under UniSC, no formatting check failures should be flagged
        p_hdr = Paragraph(
            id="p1",
            style_name="Normal",
            source="table:0:r0c0",
            text="employee names",
            runs=[Run(text="employee names", is_bold=True)]
        )
        p_math = Paragraph(
            id="p2",
            style_name="Normal",
            text="where x = 5.",
            runs=[
                Run(text="where "),
                Run(text="x", is_italic=False),
                Run(text=" = 5.")
            ]
        )
        dom = DocumentDOM(raw_paragraphs=[p_hdr, p_math])
        checker = FormattingChecker()
        
        # UniSC profile should not raise any issues, preserving existing author format
        unisc_profile = {"publisher": "UniSC Risepoint"}
        issues = checker.check(dom, unisc_profile)
        self.assertEqual(len(issues), 0)
