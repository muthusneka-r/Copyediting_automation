import unittest

from journal_engine.wiley.document_checks import check_document
from test_wiley_rules import run


def found(paragraphs):
    return [(i["rule_id"], i["original"]) for i in check_document(paragraphs)]


REFS = ["References", "1 N. Wang and Q. Zhou, J. A, 2022, 17, 1.",
        "2 W. Lou, Y. Zhang, S. Zheng and P. Li, J. B, 2019, 1, 2."]


class NewParagraphRules(unittest.TestCase):
    def test_no_and_before_last_author(self):
        self.assertEqual(run("WILEY_AUTHOR_AND", "Asha K Satheesana,b and Subrata Kundu*a,b"),
                         [("Satheesana,b and Subrata", "Satheesana,b, Subrata")])
        for text in ("Electrokinetic and Electrosorptive Techniques", "Tamil Nadu and Kerala"):
            self.assertEqual(run("WILEY_AUTHOR_AND", text), [])

    def test_keyword_capitals(self):
        self.assertEqual(run("WILEY_KEYWORD_CAPITAL", "Keywords: electrooxidation; pH; Recovery"),
                         [("electrooxidation", "Electrooxidation")])

    def test_part_labels(self):
        self.assertEqual(run("WILEY_PART_LABELS", "as in Figure 1.4(a) and (b)."),
                         [("Figure 1.4(a) and (b)", "Figure 1.4a,b")])
        self.assertEqual(run("WILEY_PART_LABELS", "Figure 1.4 (A) Cell."), [("(A)", "(a)")])

    def test_equation_citation(self):
        self.assertEqual(run("WILEY_EQ_CITATION", "as given in equation (2.3)."),
                         [("equation (2.3)", "Eq. (2.3)")])
        self.assertEqual(run("WILEY_EQ_CITATION", "Equation (2.3) shows this."), [])

    def test_repeated_unit(self):
        self.assertEqual(run("WILEY_UNIT_REPEAT", "from 5 V to 10 V"), [("5 V to 10 V", "5 to 10\u2009V")])
        self.assertEqual(run("WILEY_UNIT_REPEAT", "5 mA to 10 mA/cm2"), [])
        self.assertEqual(run("WILEY_UNIT_SPACE", "from 5 V to 10 V"), [])

    def test_word_pair_dash(self):
        self.assertEqual(run("WILEY_WORD_PAIR_DASH", "the electrode-electrolyte interface"),
                         [("electrode-electrolyte", "electrode–electrolyte")])


class DocumentChecks(unittest.TestCase):
    def test_cited_names(self):
        self.assertEqual(found(["Wang and Zhou [1] and Lou et al. [2] agree."] + REFS), [])
        self.assertEqual(found(["Li and Zhou [1] showed it."] + REFS),
                         [("WILEY_AQ_CITED_NAMES", "Li and Zhou [1]")])

    def test_order_and_missing_citation(self):
        self.assertEqual(found(["See Figs. 1.1–1.3.", "Figure 1.2 Cell.", "Figure 1.3 Plot."]), [])
        self.assertEqual(found(["See Figure 1.2 and then Figure 1.1."]),
                         [("WILEY_AQ_CITATION_ORDER", "Figure 1.1")])
        self.assertEqual(found(["Text.", "Table 1.1 Data."]), [("WILEY_AQ_NOT_CITED", "Table 1.1 Data.")])

    def test_abstract_is_one_paragraph(self):
        self.assertEqual(found(["Abstract", "One.", "{| Abstract-End |}", "Keywords: A"]), [])
        self.assertEqual(found(["Abstract", "One.", "Two.", "Keywords: A"]),
                         [("WILEY_AQ_ABSTRACT", "Two.")])

    def test_chapter_title(self):
        issues = check_document(["Chapter 2", "Electrochemical transformation methods", "Abstract", "One."])
        self.assertEqual(issues[0]["corrected"], "Electrochemical Transformation Methods")
