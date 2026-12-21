"""Rules taken from the Corrected Style Rules workbook (job 26-2499): before -> after for each row."""
import unittest

from journal_engine.wiley.formatting import find_formatting
from journal_engine.wiley.headings import heading_context
from test_wiley_rules import run

T = "\u2009"

CASES = [
    ("WILEY_HEADING_NUMBER_PERIOD", "16.2. Electrochemical Upgrading of Sugars", "16.2"),
    ("WILEY_AFTER_COLON", "Two methods: Oxidation and reduction.", "oxidation"),
    ("WILEY_TRADE_NAME", "The xerox machine was used.", "Xerox"),
    ("WILEY_GENUS_CAPITAL", "We used clostridium acetobutylicum here.", "Clostridium"),
    ("WILEY_SOLIDUS_UNIT", "The speed was 5 m/s here.", f"5{T}m{T}s\u207b\u00b9"),
    ("WILEY_OPERATOR_SPACE", "At pH=7 the film formed.", f"H{T}={T}7"),
    ("WILEY_MOLECULE_COUNT", "We added 3KCl to the cell.", f"3{T}KCl"),
    ("WILEY_REF_INITIALS", "L.T. Mika, Chem. Rev., 2018, 118, 505–613.", "L. T."),
    ("WILEY_INORGANIC_HYPHEN", "A sodium-hydroxide solution.", "sodium hydroxide"),
    ("WILEY_SPACED_HYPHEN_DASH", "The metals - instead of oxides - were found.", "—"),
    ("WILEY_HYDRATE_DOT", "KAl(SO4)2.12H2O was used.", "·"),
    ("WILEY_OXIDATION_STATE", "The iron (II) salt was used.", "iron(II)"),
    ("WILEY_ISOTOPE", "The C14 label was used.", "¹⁴C"),
    ("WILEY_POLYMER", "We used poly styrene here.", "polystyrene"),
    ("WILEY_METHYL", "We used MeCl here.", "CH3Cl"),
    ("WILEY_ABSTRACT_COLON", "Abstract:", "Abstract"),
    ("WILEY_ORCID_LABEL", "Orcid ID: Ying Zhou 0000-0001-9995-0652", "ORCID: "),
    ("WILEY_EMAIL_LABEL", "Email: wangyafei@bipt.edu.cn", "*Corresponding author: "),
    ("WILEY_DATE_ORDER", "It was done on October 2, 2007 here.", "2 October 2007"),
    ("WILEY_WEEKDAY_COMMA", "On Tuesday 2 October 2007 it ended.", "Tuesday, "),
    ("WILEY_REF_PARTS", "A. Author, Chem. Rev. 2018; 118: 505-613", ", 2018, 118, 505–613."),
    ("WILEY_REF_PAGES", "P. Agamuthu, S. Babel, Waste Manag. Res., 2023, 41, 1699-1716.", "1699–1716"),
    ("WILEY_ET_AL", "Sun et al reported this [4].", "et al."),
    ("WILEY_LABEL_PERIOD", "Table 15.1.", "Table 15.1"),
    ("WILEY_TIME_TEXT", "It ran for 8 h in total here.", "8 hours"),
    ("WILEY_TABLE_TIME", "5h", f"5{T}h"),
    ("WILEY_MILLION", "About 2,010,000 were used.", "2.01 million"),
    ("WILEY_FOLD_WORDS", "This was two-fold higher.", "twofold"),
    ("WILEY_UNIT_VERB", "Then 12 kg are used.", f"12{T}kg is"),
    ("WILEY_SENTENCE_START_NUMBER", "5 catalysts were tested.", "Five"),
    ("WILEY_EQ_CALLOUT", "As in Eq. 16.1 here.", "Eq. (16.1)"),
    ("WILEY_EQ_PUNCTUATION", "2H2O + 2e\u207b \u2192 H2 + 2OH\u207b,", "\u207b"),
    ("WILEY_EDITED_BY", "Editors", "Edited by"),
]

LEFT_ALONE = [
    ("WILEY_AFTER_COLON", "Note: This is a label."),
    ("WILEY_AFTER_COLON", "Two questions: Is it? Yes."),
    ("WILEY_OPERATOR_SPACE", "See https://x.org/?a=b for details."),
    ("WILEY_MOLECULE_COUNT", "2H2O + O2 → 2H2O2"),
    ("WILEY_SOLIDUS_UNIT", "He wrote and/or w/v here."),
    ("WILEY_DATE_ORDER", "Pages (accessed October 2, 2007)."),
    ("WILEY_EQ_CALLOUT", "As in (Eq. 16.1) here."),
    ("WILEY_EQ_PUNCTUATION", "The reaction proceeds in water, and the anode dissolves."),
    ("WILEY_SENTENCE_START_NUMBER", "3.1 Introduction"),
    ("WILEY_TIME_TEXT", "5 h"),
    ("WILEY_INORGANIC_HYPHEN", "Sodium-ion batteries were used."),
]


class WorkbookRules(unittest.TestCase):
    def test_each_row_changes_what_the_workbook_says(self):
        for rule, text, expected in CASES:
            with self.subTest(rule=rule):
                changed = [c for _, c in run(rule, text)]
                self.assertTrue(any(expected in c for c in changed), (rule, changed))

    def test_ambiguous_text_is_left_alone(self):
        for rule, text in LEFT_ALONE:
            with self.subTest(rule=rule, text=text):
                self.assertEqual(run(rule, text), [])

    def test_affiliation_address(self):
        cases = {
            "Nankai University, No. 38, Tongyan Road, Jinnan District, Tianjin, 300350, China":
                "Nankai University, Tianjin, China",
            "Hirosaki University, Hirosaki 036-8561, Japan": "Hirosaki University, Hirosaki, Japan",
            "Beijing Institute of Petrochemical Technology, Beijing, No.19 Qingyuan Beilu, Huangcun, Daxing District, "
            "Beijing, 102617, China": "Beijing Institute of Petrochemical Technology, Beijing, China",
        }
        for before, after in cases.items():
            self.assertEqual(run("WILEY_AFFIL_ADDRESS", before), [(before, after)])
        keep = "Materials Chemistry Laboratory for Energy, Environment and Catalysis, Electrochemical Process " \
               "Engineering (EPE) Division, CSIR-Central Electrochemical Research Institute (CECRI), Karaikudi, India"
        self.assertEqual(run("WILEY_AFFIL_ADDRESS", keep), [])
        self.assertEqual(run("WILEY_AFFIL_ADDRESS", "Boston University, Boston, MA, USA"), [])

    def test_symbol_name_only_on_first_use(self):
        text = "We used KCl as the salt."
        with heading_context((), text):
            self.assertEqual(run("WILEY_SYMBOL_NAME", text), [("KCl", "KCl (potassium chloride)")])
        later = "First KCl (potassium chloride) was used. Then KCl again."
        with heading_context((), later):
            self.assertEqual(run("WILEY_SYMBOL_NAME", "Then KCl again."), [])

    def test_spelling_from_the_chapter(self):
        full = "Ectrochemical methods. Electrochemical cells, electrochemical tests, electrochemical steps, electrochemical data, electrochemical runs and electrochemical sets."
        with heading_context((), full):
            self.assertEqual(run("WILEY_DOC_SPELLING", "Ectrochemical methods."),
                             [("Ectrochemical", "Electrochemical")])

    def test_captions_in_sentence_case(self):
        self.assertEqual(run("WILEY_CAPTION_PERIOD", "Table 1.1 Recent Studies on Electrocatalytic Reduction of Sugars"),
                         [("Sugars", "sugars.")])

    def test_formatting_actions(self):
        found = find_formatting([
            "Plastics are wastes3 here.", "The S2- ion and Ca++ and 5 mA cm-2.", "At E = 1.2 V and α = 0.5, ΔH.",
            "As in Figure 3.2a here.", "L. T. Mika, Chem. Rev., 2018, 118, 505–613."])
        by = {(a["index"], a["find"]): a for a in found}
        self.assertEqual(by[(0, "3")]["replace"], "[3]")
        self.assertTrue(by[(0, "3")]["only_superscript"] and by[(0, "3")]["clear_superscript"])
        self.assertEqual(by[(1, "S2-")]["replace"], "2−")
        self.assertEqual(by[(1, "Ca++")]["replace"], "2+")
        self.assertEqual(by[(1, "cm-2")]["replace"], "−2")
        self.assertEqual(by[(2, "E")]["format"], {"italic": True})
        self.assertEqual(by[(2, "α")]["format"], {"italic": True})
        self.assertEqual(by[(2, "Δ")]["format"], {"italic": False})
        self.assertEqual(by[(3, "Figure 3.2a")]["format"], {"bold": False})
        self.assertEqual(by[(4, "Chem. Rev.")]["format"], {"italic": True})
        self.assertNotIn((1, "2"), by)  # no citation candidate inside 1.2 or 5 mA


if __name__ == "__main__":
    unittest.main()
