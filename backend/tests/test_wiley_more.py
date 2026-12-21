import unittest
from unittest import mock

from journal_engine.wiley import links
from journal_engine.wiley.document_checks import check_document
from journal_engine.wiley.formatting import find_formatting
from journal_engine.wiley.headings import heading_context
from journal_engine.wiley.math_style import fix_ooxml
from test_wiley_rules import equation, run


class ReferenceRules(unittest.TestCase):
    def test_authors_journal_year_volume_period(self):
        ref = "1 W. Jin and Y. Zhang, Science of The Total Environment, 2021, 03, 89"
        self.assertEqual(run("WILEY_REF_AUTHOR_AND", ref), [("Jin and Y.", "Jin, Y.")])
        self.assertEqual(run("WILEY_REF_JOURNAL", ref),
                         [("Science of The Total Environment", "Sci. Total Environ.")])
        self.assertEqual(run("WILEY_REF_VOLUME", ref), [("03", "3")])
        self.assertEqual(run("WILEY_REF_YEAR", "2 A. Roy, B. Sen, Journal 2024, 46, 1."),
                         [(" 2024,", ", 2024,")])
        self.assertEqual(run("WILEY_REF_PERIOD", "3 A. Roy, B. Sen, J. X, 2024, 46, 2400122"),
                         [("2400122", "2400122.")])

    def test_prose_is_left_alone(self):
        for rule in ("WILEY_REF_AUTHOR_AND", "WILEY_REF_JOURNAL", "WILEY_REF_PERIOD"):
            self.assertEqual(run(rule, "In 2021, Water Research and B. Sen reported 2400"), [])


class BondsAndCaptions(unittest.TestCase):
    def test_bonds(self):
        self.assertEqual(run("WILEY_BONDS", "the C=C and C-C bonds"), [("C=C", "C═C"), ("C-C", "C─C")])
        self.assertEqual(run("WILEY_BONDS", "a C-N compound, pH-based, Ni-Fe"), [])

    def test_sentence_case_lowers_ordinary_words(self):
        self.assertEqual([c for _, c in run("WILEY_SENTENCE_CASE", "Figure 1.1 Schematic Diagram Of The Reactor Setup.")],
                         ["diagram", "of", "the", "reactor", "setup"])
        self.assertEqual(run("WILEY_SENTENCE_CASE", "Figure 1.1 Schematic diagram of the reactor."), [])


class Formatting(unittest.TestCase):
    def labels(self, *paragraphs):
        return [(a["kind"], a["find"], a["sub"]) for a in find_formatting(list(paragraphs))]

    def test_formula_and_species(self):
        self.assertEqual(self.labels("Add H2O now."), [("roman", "H2O", None), ("subscript", "H2O", "2")])
        self.assertEqual(self.labels("E. coli grew."), [("italic", "E. coli", None)])
        self.assertIn(("superscript", "Cu2+", "2+"), self.labels("The Cu2+ ions."))

    def test_occurrence_number(self):
        actions = [a for a in find_formatting(["H2O2 then H2O and H2O."]) if a["find"] == "H2O"]
        self.assertEqual(sorted({a["nth"] for a in actions}), [1, 2])

    def test_links_and_references_are_skipped(self):
        self.assertEqual(self.labels("See https://x.org/CO2 now.", "1 A. Roy, B. Sen, CO2, 2020."), [])


class KeywordsOnNextLine(unittest.TestCase):
    def test_next_line(self):
        out = check_document(["Keywords:", "Electrooxidation, pH, recovery."])
        self.assertEqual(out[0]["corrected"], "Electrooxidation; pH; Recovery")


class Links(unittest.TestCase):
    def check(self, url, public, status=200):
        reply = mock.Mock(status_code=status, headers={})
        with mock.patch.object(links, "_public", return_value=public), \
                mock.patch.object(links.requests, "get", return_value=reply) as get:
            return links.check_links(["See " + url + "."]), get

    def test_missing_page_is_queried(self):
        out, _ = self.check("https://example.org/gone", True, 404)
        self.assertEqual(out[0]["rule_id"], "WILEY_AQ_LINK")

    def test_private_address_is_never_contacted(self):
        out, get = self.check("http://10.0.0.1/admin", False)
        self.assertEqual(out, [])
        get.assert_not_called()

    def test_private_hosts_are_refused(self):
        for url in ("http://127.0.0.1/", "http://169.254.169.254/x", "http://[::1]/", "ftp://example.org/"):
            self.assertIs(links._public(url), False)


class EquationPreview(unittest.TestCase):
    def test_before_and_after(self):
        change = fix_ooxml(equation("rate=i"))["changes"][0]
        self.assertEqual(change["before"], [["rate=i", True]])
        self.assertEqual(change["after"], [["rate", False], ["=i", True]])


class RomanAndItalicText(unittest.TestCase):
    def found(self, text):
        return [(a["kind"], a["find"]) for a in find_formatting([text])]

    def test_source_units_in_situ(self):
        self.assertEqual(self.found("Source: Author."), [("roman", "Source:")])
        self.assertEqual(self.found("at 5 mA in situ"), [("roman", "5 mA"), ("roman", "in situ")])

    def test_affiliation_markers(self):
        actions = find_formatting(["Li Weia and Bo Sunb", "a School of X", "b School of Y"])
        self.assertEqual({(a["index"], a["find"], a["replace"]) for a in actions},
                         {(0, "a", "1"), (0, "b", "2"), (1, "a", "1"), (2, "b", "2")})


class HeadingsInCapitals(unittest.TestCase):
    def fixed(self, text):
        out = run("WILEY_HEADING_TITLE_CASE", text)
        return out[0][1] if out else None

    def test_capitals(self):
        self.assertEqual(self.fixed("2.1 INTRODUCTION"), "Introduction")
        self.assertEqual(self.fixed("2.2 FUNDAMENTAL PRINCIPLES OF ELECTROCHEMICAL TRANSFORMATION"),
                         "Fundamental Principles of Electrochemical Transformation")
        self.assertEqual(self.fixed("4.3 HOMOGENEOUS EF AND PEF PROCESSES"), "Homogeneous EF and PEF Processes")
        self.assertEqual(self.fixed("2.4.2 EFFECT OF PH ON CO2 REDUCTION"), "Effect of pH on CO2 Reduction")
        self.assertEqual(self.fixed("4.2.1 ELECTRO-FENTON PROCESSES"), "Electro-Fenton Processes")

    def test_word_pair(self):
        self.assertEqual(self.fixed("2.2.1 Electrode-electrolyte interface"), "Electrode–Electrolyte Interface")
        self.assertEqual(run("WILEY_WORD_PAIR_DASH", "2.2.1 Electrode-electrolyte interface"), [])

    def test_punctuation_inside_heading(self):
        self.assertEqual(self.fixed("1.2 WASTE CLASSIFICATION—AN OVERVIEW"), "Waste Classification—An Overview")
        self.assertEqual(self.fixed("1.4 SOURCE/SECTOR-BASED WASTE"), "Source/Sector-based Waste")


class StyledHeadingsAndDocumentSpelling(unittest.TestCase):
    BODY = "The pH was set.\nA NiFe catalyst at this pH.\nThe MnO2 layer and NiFe foam.\nThe effect was small."

    def fixed(self, text, headings=()):
        with heading_context(headings, self.BODY):
            out = run("WILEY_HEADING_TITLE_CASE", text)
        return out[0][1] if out else None

    def test_spelling_comes_from_the_document(self):
        self.assertEqual(self.fixed("2.1 EFFECT OF PH ON NIFE AND MNO2"), "Effect of pH on NiFe and MnO2")

    def test_heading_style_without_a_number(self):
        self.assertIsNone(self.fixed("EFFECT OF PH"))
        self.assertEqual(self.fixed("EFFECT OF PH", ["EFFECT OF PH"]), "Effect of pH")
        self.assertEqual(self.fixed("Why the rate is low", ["Why the rate is low"]), "Why the Rate Is Low")
