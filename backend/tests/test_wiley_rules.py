import json
import os
import sys
import unittest

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BACKEND, "core"))

from journal_engine.wiley.math_style import M, fix_ooxml  # noqa: E402
from journal_engine.wiley.text_rules import HANDLERS  # noqa: E402
from journal_engine.rules import RuleEngine  # noqa: E402

CONFIG = os.path.join(BACKEND, "configs", "wiley.json")


class _Rule:
    rule_id = "T"
    description = "t"
    category = "c"
    severity = "Warning"
    auto_fix = True


def run(rule_id, text):
    return [(r.original, r.corrected) for r in HANDLERS[rule_id](text, _Rule())]


def equation(*runs):
    body = "".join(f"<m:r><m:t>{t}</m:t></m:r>" for t in runs)
    return f'<m:oMath xmlns:m="{M}">{body}</m:oMath>'


def upright(xml):
    from lxml import etree
    out = []
    for r in etree.fromstring(xml.encode()).iter(f"{{{M}}}r"):
        sty = r.find(f"{{{M}}}rPr/{{{M}}}sty")
        if sty is not None and sty.get(f"{{{M}}}val") == "p":
            out.append("".join(t.text for t in r.findall(f"{{{M}}}t")))
    return out


class WileyTextRules(unittest.TestCase):
    def test_config_rules_all_load(self):
        engine = RuleEngine(CONFIG)
        with open(CONFIG, encoding="utf-8") as fh:
            ids = [r["rule_id"] for r in json.load(fh)["rules"]]
        for rule_id in ids:
            if rule_id.startswith("WILEY_"):
                self.assertIn(rule_id, engine.custom_handlers)

    def test_number_words(self):
        self.assertEqual(run("WILEY_NUMBER_WORDS", "There are 3 electrodes."), [("3", "three")])
        for text in ("after 3 hours", "Figure 2 shows", "a 5 V cell", "Section 2.1 gives"):
            self.assertEqual(run("WILEY_NUMBER_WORDS", text), [], text)

    def test_fixes_never_start_or_end_with_space(self):
        # The add-in trims "original" before searching for it.
        for original, corrected in run("WILEY_MULTIPLE_SPACES", "Part B  is here"):
            self.assertEqual((original, corrected), ("B  i", "B i"))

    def test_arrows_without_spaces_are_left_alone(self):
        self.assertEqual(run("WILEY_REACTION_ARROW_SPACE", "Mn→M"), [])

    def test_unspaced_arrow_in_a_reaction_line_is_spaced(self):
        self.assertEqual(run("WILEY_REACTION_ARROW_SPACE", "CO2 + H2O→H2CO3"),
                         [("O→H", "O\u2009→\u2009H")])

    def test_email_label(self):
        self.assertEqual(run("WILEY_CORRESPONDING_AUTHOR", "*E-mail: a@b.in"),
                         [("*E-mail", "*Corresponding author")])


def finding(rule, original, corrected, message="m", start=0):
    from journal_engine.rules.engine import RuleResult
    return RuleResult(rule_id=rule, status="Auto-fixed", message=message, original=original,
                      corrected=corrected, char_start=start, char_end=start + len(original))


class WileyPrecision(unittest.TestCase):
    def refine(self, result, text):
        from journal_engine.wiley.spelling import refine_results
        return refine_results([result], text)

    def test_scientific_compounds_are_not_split(self):
        for word, guess in (("electrooxidation", "electro oxidation"), ("electrosorptive", "electromotive")):
            res = finding("LANG_GRAMMAR_MORFOLOGIK_RULE_EN_US", word, guess)
            self.assertEqual(self.refine(res, f"The {word} step."), [])

    def test_likely_typo_is_flagged_not_applied(self):
        res = finding("LANG_GRAMMAR_MORFOLOGIK_RULE_EN_US", "floatation", "flotation")
        out = self.refine(res, "Recovered by floatation.")
        self.assertEqual([(r.rule_id, r.corrected) for r in out], [("LANG_TYPO", "")])

    def test_ai_rewrite_becomes_small_edits(self):
        old = "The cell were tested at 5 V and the data was plotted [3]."
        new = "The cell was tested at 5 V, and the data were plotted [3]."
        out = self.refine(finding("LANG_GEMINI_AI", old, new), old)
        self.assertTrue(out)
        for r in out:
            self.assertIn(r.original, old)
            self.assertLess(len(r.original), 30)
            self.assertEqual(old[r.char_start:r.char_end], r.original)

    def test_ai_may_not_change_numbers(self):
        old, new = "It ran for 240 min.", "It ran for 24 min."
        self.assertEqual(self.refine(finding("LANG_GEMINI_AI", old, new), old), [])

    def test_ai_query_gets_au_prefix(self):
        res = finding("AUTHOR_QUERY", "x", "", "[DISCREPANCY] Author: AU: Please check the value.")
        self.assertEqual(self.refine(res, "x")[0].message, "AU: Please check the value.")

    def test_figure_label(self):
        self.assertEqual(run("WILEY_FIGURE", "Fig. 2.1."), [("Fig. 2.1.", "Figure 2.1")])
        self.assertEqual(run("WILEY_FIGURE", "shown in Fig. 2.4."), [("Fig. 2.4", "Figure 2.4")])


class WileyStylesheetGaps(unittest.TestCase):
    def fixed(self, rule_id, text):
        return [r for r in run(rule_id, text) if r[1]]

    def test_serial_comma_only_when_unmistakable(self):
        self.assertEqual(run("SERIAL_COMMA", "Fe, Co and Ni"), [("Co and", "Co, and")])
        self.assertEqual(self.fixed("SERIAL_COMMA", "We recovered copper, nickel and cobalt."), [])
        self.assertEqual(run("SERIAL_COMMA", "In a RED configuration, dilute and concentrated streams."), [])

    def test_numbers_and_punctuation(self):
        self.assertEqual(run("WILEY_FOLD", "a 2-fold rise"), [("2-fold", "twofold")])
        self.assertEqual(run("WILEY_FOLD", "a 10-fold rise"), [])
        self.assertEqual(run("WILEY_CENTURY", "the 21st century"), [("21st century", "twenty-first century")])
        self.assertEqual(run("WILEY_LABEL_RANGE", "Samples 1-3 and 2,4-D"), [("Samples 1-3", "Samples 1\u20133")])
        self.assertEqual(run("WILEY_NESTED_PARENTHESES", "salt (copper sulfate (CuSO4))"), [("(CuSO4)", "[CuSO4]")])
        self.assertEqual(run("WILEY_NESTED_PARENTHESES", "(see Eq. (2.1)) and (as Cu(OH)2)"), [])

    def test_structure(self):
        self.assertEqual(run("WILEY_HEADING_TITLE_CASE", "2.5 Metal Recovery."), [("Metal Recovery.", "Metal Recovery")])
        self.assertEqual(run("WILEY_HEADING_TITLE_CASE", "2.4 The Electro-Fenton Process"), [])
        self.assertEqual(run("WILEY_KEYWORDS", "Keywords: copper, nickel"), [("copper,", "copper;")])
        self.assertEqual(run("WILEY_AFFILIATION", "CSIR Institute, Karaikudi-630003, Tamil Nadu, India."),
                         [("Karaikudi-630003, Tamil Nadu, India.", "Karaikudi, India")])


class WileyEquations(unittest.TestCase):
    def test_word_upright_variables_italic(self):
        result = fix_ooxml(equation("rate=i/nFA"))
        self.assertEqual(upright(result["ooxml"]), ["rate"])

    def test_capital_greek_is_upright_beside_a_variable(self):
        result = fix_ooxml(equation("ΔG=−nFE"))
        self.assertEqual(upright(result["ooxml"]), ["Δ"])

    def test_reaction_is_upright_and_product_m_queried(self):
        result = fix_ooxml(equation("Mn", "+ne→M"))
        self.assertIn("Mn", "".join(upright(result["ooxml"])))
        self.assertEqual(len(result["queries"]), 1)

    def test_second_pass_changes_nothing(self):
        once = fix_ooxml(equation("ln k=ln A"))["ooxml"]
        self.assertEqual(fix_ooxml(once)["changes"], [])

    def test_entities_are_not_resolved(self):
        xml = ('<!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/hostname">]>'
               f'<m:oMath xmlns:m="{M}"><m:r><m:t>&a;</m:t></m:r></m:oMath>')
        self.assertEqual(fix_ooxml(xml)["changes"], [])


if __name__ == "__main__":
    unittest.main()
