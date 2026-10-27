"""
tests/test_unisc_rules.py

Unit tests for the UniSC/Risepoint copy-editing rule set.
Validates that each new rule in configs/unisc_risepoint.json fires
correctly and produces the expected corrections.
"""
import os
import sys
import pytest

# Make sure core package is importable

from journal_engine.rules.engine import RuleEngine
from journal_engine.dom import Paragraph, Run

CONFIG_PATH = os.path.join(
    os.path.dirname(__file__), "..", "configs", "unisc_risepoint.json"
)


@pytest.fixture(scope="module")
def engine():
    return RuleEngine(CONFIG_PATH)


def _check(engine, text, expected_rule_id=None, expected_correction=None):
    """Helper: run a single-paragraph check and return all results."""
    para = Paragraph(id="p0", text=text, runs=[Run(text=text)], style_name="Normal")
    results = engine.process_paragraph(para, para_index=0, dry_run=True)
    if expected_rule_id:
        rule_ids = [r.rule_id for r in results]
        assert expected_rule_id in rule_ids, (
            f"Expected rule {expected_rule_id} to fire on: '{text}'\n"
            f"Got rules: {rule_ids}"
        )
    if expected_correction:
        corrections = [r.corrected for r in results]
        assert expected_correction in corrections, (
            f"Expected correction '{expected_correction}' in: {corrections}"
        )
    return results


# ─── Typography: Dashes ───────────────────────────────────────────────────────

class TestEmDashToEnDash:
    def test_em_dash_replaced(self, engine):
        r = _check(engine, "The result — as expected — was positive.", "EM_DASH_TO_EN_DASH")
        assert any("–" in res.corrected for res in r if res.rule_id == "EM_DASH_TO_EN_DASH")

    def test_no_em_dash_ok(self, engine):
        results = _check(engine, "The result was positive.")
        ids = [r.rule_id for r in results]
        assert "EM_DASH_TO_EN_DASH" not in ids


class TestHyphenRangeEnDash:
    def test_number_range_hyphen(self, engine):
        _check(engine, "The model was built 1 - 5 years ago.", "HYPHEN_RANGE_EN_DASH")

    def test_year_range_hyphen(self, engine):
        _check(engine, "Students from 2020 - 2023 are included.", "HYPHEN_RANGE_EN_DASH")

    def test_already_en_dash_ok(self, engine):
        results = _check(engine, "Students from 2020–2023 are included.")
        ids = [r.rule_id for r in results]
        assert "HYPHEN_RANGE_EN_DASH" not in ids


class TestSolidusYearSpan:
    def test_year_solidus_fixed(self, engine):
        _check(engine, "The 1997/98 financial year.", "SOLIDUS_YEAR_SPAN")

    def test_fraction_not_flagged(self, engine):
        # e.g. 1/2 should not be caught by year-span rule
        results = _check(engine, "The fraction is 1/2.")
        ids = [r.rule_id for r in results]
        assert "SOLIDUS_YEAR_SPAN" not in ids


# ─── Typography: Figures & Decimals ───────────────────────────────────────────

class TestFigureNoPeriod:
    def test_caption_period_removed(self, engine):
        r1 = _check(engine, "Figure 6.2. Overview of mesh.", "FIGURE_NO_PERIOD")
        assert any(res.corrected == "Figure 6.2 Overview of mesh." or "Figure 6.2" in res.corrected for res in r1 if res.rule_id == "FIGURE_NO_PERIOD")
        r2 = _check(engine, "Table 3. Demographics.", "FIGURE_NO_PERIOD")
        assert any("Table 3" in res.corrected for res in r2 if res.rule_id == "FIGURE_NO_PERIOD")

    def test_running_prose_period_preserved(self, engine):
        # In running prose, the period after figure/table is sentence punctuation and must NOT be removed
        results1 = _check(engine, "See figure 6.2. The next section explains this.")
        assert "FIGURE_NO_PERIOD" not in [r.rule_id for r in results1]
        results2 = _check(engine, "Refer to Table 3. Further details are given.")
        assert "FIGURE_NO_PERIOD" not in [r.rule_id for r in results2]

    def test_no_period_ok(self, engine):
        results = _check(engine, "See Figure 6.2 for the diagram.")
        ids = [r.rule_id for r in results]
        assert "FIGURE_NO_PERIOD" not in ids


class TestDecimalLeadingZero:
    def test_missing_leading_zero(self, engine):
        r = _check(engine, "The value is .5 of the total.", "DECIMAL_LEADING_ZERO")
        assert any("0.5" in res.corrected for res in r if res.rule_id == "DECIMAL_LEADING_ZERO")

    def test_with_leading_zero_ok(self, engine):
        results = _check(engine, "The value is 0.5 of the total.")
        ids = [r.rule_id for r in results]
        assert "DECIMAL_LEADING_ZERO" not in ids

    def test_statistical_and_calibre_exceptions(self, engine):
        # Statistical values (p < .05, r = .85) and firearm calibres (.303 rifle) must NOT have leading zero
        res1 = _check(engine, "The result was significant, p < .05.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res1]
        res2 = _check(engine, "Correlation was high, r = .85.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res2]
        res3 = _check(engine, "Probability p = .01 was reported.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res3]
        res4 = _check(engine, "They tested a .303 rifle and a .22 calibre weapon.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res4]
        # Adversarial regressions: p-value in prose and negative correlation
        res5 = _check(engine, "The p-value of .05 was used.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res5]
        res6 = _check(engine, "The correlation was r = -.42 in the study.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res6]
        res7 = _check(engine, "Significance reached p = .3 in this cohort.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res7]

        # Alphanumeric section, appendix, and table identifiers must NOT be flagged as decimals
        res_sec1 = _check(engine, "The project V&V log (see Section E.3 of the Module 3 companion workbook) is where checks occur.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res_sec1]
        res_sec2 = _check(engine, "Refer to Appendix A.1 for detailed proofs.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res_sec2]
        res_sec3 = _check(engine, "Data are summarized in Table B.2.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res_sec3]
        res_sec4 = _check(engine, "As explained in Section .3, procedures were validated.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res_sec4]
        res_sec5 = _check(engine, "Shown in Figure C.4 is the updated diagram.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res_sec5]
        res_sec6 = _check(engine, "Procedures are outlined in Module 3.2.")
        assert "DECIMAL_LEADING_ZERO" not in [r.rule_id for r in res_sec6]

        # Live run check: ensure text is unchanged
        for text in [
            "The p-value of .05 was used.",
            "A correlation of r = -.42 was noted.",
            "They fired a .303 rifle.",
            "Please see Section E.3 of the workbook."
        ]:
            p = Paragraph(id="p_stat", text=text, runs=[Run(text=text)], style_name="Normal")
            engine.process_paragraph(p, dry_run=False)
            assert p.text == text

    def test_valid_ordinary_corrections(self, engine):
        cases = [
            ("The length was .5 metres.", "The length was 0.5 metres."),
            ("Increased by .75 seconds.", "Increased by 0.75 seconds."),
            ("A dose of .25 mg.", "A dose of 0.25 mg."),
            ("We observed .12 grams.", "We observed 0.12 grams."),
            ("The value is .5 of the total.", "The value is 0.5 of the total."),
            ("The value was .3 across trials.", "The value was 0.3 across trials."),
            ("Grade A scored .5 on the index.", "Grade A scored 0.5 on the index."),
            ("Sample X1 weighed .25 kg.", "Sample X1 weighed 0.25 kg."),
            ("Cohort B showed .75 completion rate.", "Cohort B showed 0.75 completion rate."),
            ("Participant P3 achieved .85 accuracy.", "Participant P3 achieved 0.85 accuracy."),
        ]
        for original, expected in cases:
            r = _check(engine, original, "DECIMAL_LEADING_ZERO")
            assert any(res.status == "Auto-fixed" and res.corrected.startswith("0.") for res in r)
            p = Paragraph(id="p_ord", text=original, runs=[Run(text=original)], style_name="Normal")
            engine.process_paragraph(p, dry_run=False)
            assert p.text == expected


class TestHyphenAdverbLy:
    def test_ly_adverb_hyphen_removed(self, engine):
        r = _check(engine, "This is a highly-regarded approach.", "HYPHEN_ADVERB_LY")
        assert any("highly regarded" in res.corrected for res in r if res.rule_id == "HYPHEN_ADVERB_LY")

    def test_widely_accepted(self, engine):
        r = _check(engine, "This is a widely-accepted standard.", "HYPHEN_ADVERB_LY")
        assert any("widely accepted" in res.corrected for res in r if res.rule_id == "HYPHEN_ADVERB_LY")

    def test_valid_compounds_preserved(self, engine):
        # Compounds where the -ly word is not an adverb (e.g., family, early, friendly) must be preserved
        res1 = _check(engine, "This is a family-owned business.")
        assert "HYPHEN_ADVERB_LY" not in [r.rule_id for r in res1]
        res2 = _check(engine, "An early-stage study was conducted.")
        assert "HYPHEN_ADVERB_LY" not in [r.rule_id for r in res2]
        res3 = _check(engine, "A user-friendly system was developed.")
        assert "HYPHEN_ADVERB_LY" not in [r.rule_id for r in res3]
        # Sentence-initial and capitalized cases
        res4 = _check(engine, "Early-stage startups require sufficient investment.")
        assert "HYPHEN_ADVERB_LY" not in [r.rule_id for r in res4]
        res5 = _check(engine, "Family-owned businesses represent a large sector.")
        assert "HYPHEN_ADVERB_LY" not in [r.rule_id for r in res5]

        # Live run check: ensure text is unchanged
        for text in [
            "Early-stage startups need funding.",
            "Family-owned businesses are common.",
            "This is an early-stage project.",
            "We visited a family-owned shop."
        ]:
            para = Paragraph(id="p_ly", text=text, runs=[Run(text=text)], style_name="Normal")
            engine.process_paragraph(para, dry_run=False)
            assert para.text == text

    def test_no_hyphen_ok(self, engine):
        results = _check(engine, "This is a highly regarded approach.")
        ids = [r.rule_id for r in results]
        assert "HYPHEN_ADVERB_LY" not in ids


# ─── UniSC Naming Conventions ─────────────────────────────────────────────────

class TestWeekCaps:
    def test_lowercase_week(self, engine):
        _check(engine, "This was covered in week 4.", "WEEK_CAPS")

    def test_already_capped_ok(self, engine):
        results = _check(engine, "This was covered in Week 4.")
        ids = [r.rule_id for r in results]
        assert "WEEK_CAPS" not in ids


class TestModuleCaps:
    def test_lowercase_module(self, engine):
        _check(engine, "In module 6, students will learn CFD.", "MODULE_CAPS")

    def test_already_capped_ok(self, engine):
        results = _check(engine, "In Module 6, students will learn CFD.")
        ids = [r.rule_id for r in results]
        assert "MODULE_CAPS" not in ids


class TestLiveSessionCaps:
    def test_online_classes_flagged(self, engine):
        _check(engine, "He attended online classes last semester.", "LIVE_SESSION_CAPS")

    def test_webinars_flagged(self, engine):
        _check(engine, "The webinars will be recorded.", "LIVE_SESSION_CAPS")


# ─── Numbers & Dates ──────────────────────────────────────────────────────────

class TestDecadesApostrophe:
    def test_apostrophe_in_decade(self, engine):
        _check(engine, "This happened in the 1980's.", "DECADES_APOSTROPHE")

    def test_no_apostrophe_ok(self, engine):
        results = _check(engine, "This happened in the 1980s.")
        ids = [r.rule_id for r in results]
        assert "DECADES_APOSTROPHE" not in ids


class TestCircaAbbrev:
    def test_ca_replaced(self, engine):
        _check(engine, "The source was ca 1850.", "CIRCA_ABBREV")

    def test_c_dot_ok(self, engine):
        results = _check(engine, "The source was c. 1850.")
        ids = [r.rule_id for r in results]
        assert "CIRCA_ABBREV" not in ids


class TestDegreeSymbolSpace:
    def test_degree_no_space(self, engine):
        _check(engine, "The temperature was 32°C.", "DEGREE_SYMBOL_SPACE")

    def test_degree_with_space_ok(self, engine):
        results = _check(engine, "The temperature was 32 °C.")
        ids = [r.rule_id for r in results]
        assert "DEGREE_SYMBOL_SPACE" not in ids


# ─── Grammar ──────────────────────────────────────────────────────────────────

class TestDataPlural:
    def test_data_is(self, engine):
        results = _check(engine, "The data is collected from experiments.", "DATA_PLURAL")
        data_res = [r for r in results if r.rule_id == "DATA_PLURAL"][0]
        assert data_res.severity == "Suggestion"
        # Must not auto-fix collective data
        para = Paragraph(id="p1", text="The data is collected from experiments.", runs=[Run(text="The data is collected from experiments.")], style_name="Normal")
        engine.process_paragraph(para, dry_run=False)
        assert para.text == "The data is collected from experiments."

    def test_data_was(self, engine):
        results = _check(engine, "The data was analysed.", "DATA_PLURAL_PAST")
        data_res = [r for r in results if r.rule_id == "DATA_PLURAL_PAST"][0]
        assert data_res.severity == "Suggestion"
        para = Paragraph(id="p2", text="The data was analysed.", runs=[Run(text="The data was analysed.")], style_name="Normal")
        engine.process_paragraph(para, dry_run=False)
        assert para.text == "The data was analysed."

    def test_sentence_initial_data_is(self, engine):
        # Sentence-initial 'Data is' should be flagged as suggestion, auto_fix: false
        results = _check(engine, "Data is collected from participants.", "DATA_PLURAL")
        data_res = [r for r in results if r.rule_id == "DATA_PLURAL"][0]
        assert data_res.severity == "Suggestion"
        para = Paragraph(id="p_init", text="Data is collected from participants.", runs=[Run(text="Data is collected from participants.")], style_name="Normal")
        engine.process_paragraph(para, dry_run=False)
        assert para.text == "Data is collected from participants."

    def test_data_are_ok(self, engine):
        results = _check(engine, "The data are collected from experiments.")
        ids = [r.rule_id for r in results]
        assert "DATA_PLURAL" not in ids


# ─── Punctuation ─────────────────────────────────────────────────────────────

class TestEgIeEtc:
    def test_eg_comma_removed(self, engine):
        r = _check(engine, "Use a tool e.g., a hammer.", "NO_COMMA_AFTER_EG_IE")
        assert any("e.g." in res.corrected for res in r if res.rule_id == "NO_COMMA_AFTER_EG_IE")

    def test_ie_comma_removed(self, engine):
        r = _check(engine, "The method i.e., the best one.", "NO_COMMA_AFTER_EG_IE")
        assert any("i.e." in res.corrected for res in r if res.rule_id == "NO_COMMA_AFTER_EG_IE")

    def test_eg_no_comma_ok(self, engine):
        results = _check(engine, "Use a tool e.g. a hammer.")
        ids = [r.rule_id for r in results]
        assert "NO_COMMA_AFTER_EG_IE" not in ids

    def test_etc_comma_removed(self, engine):
        r = _check(engine, "We studied physics, chemistry, etc.", "NO_COMMA_BEFORE_ETC")
        assert any("etc" in res.corrected for res in r if res.rule_id == "NO_COMMA_BEFORE_ETC")

    def test_etc_no_comma_ok(self, engine):
        results = _check(engine, "We studied physics, chemistry etc.")
        ids = [r.rule_id for r in results]
        assert "NO_COMMA_BEFORE_ETC" not in ids


class TestCompoundAdjectives:
    def test_compound_adjective_hyphenation_context_aware(self, engine):
        """Rule COMPOUND_ADJ_HYPHEN must ignore grammatical phrases but flag adjectives."""
        # True positives (should flag)
        _check(engine, "A well known author wrote this.", "COMPOUND_ADJ_HYPHEN")
        _check(engine, "The high quality data is here.", "COMPOUND_ADJ_HYPHEN")
        _check(engine, "A long term study was conducted.", "COMPOUND_ADJ_HYPHEN")
        
        # True negatives (grammatical phrases, must NOT flag)
        def assert_rule_passes(engine, text, rule_id):
            results = _check(engine, text)
            ids = [r.rule_id for r in results]
            assert rule_id not in ids

        assert_rule_passes(engine, "The cat as well as their dog.", "COMPOUND_ADJ_HYPHEN")
        assert_rule_passes(engine, "They performed well as their leader.", "COMPOUND_ADJ_HYPHEN")
        assert_rule_passes(engine, "Full of life, he ran.", "COMPOUND_ADJ_HYPHEN")
        assert_rule_passes(engine, "Cross the road quickly.", "COMPOUND_ADJ_HYPHEN")
        assert_rule_passes(engine, "Short of time, we hurried.", "COMPOUND_ADJ_HYPHEN")
        # Real-document false positive regression checks: verbs, modals, and prepositions
        assert_rule_passes(engine, "short checks help build confidence.", "COMPOUND_ADJ_HYPHEN")
        assert_rule_passes(engine, "A small budget can make a difference.", "COMPOUND_ADJ_HYPHEN")
        assert_rule_passes(engine, "The large circle represents total population.", "COMPOUND_ADJ_HYPHEN")
        assert_rule_passes(engine, "Cultivating compassion from self towards others.", "COMPOUND_ADJ_HYPHEN")

        # Confirm legitimate compound adjectives are still detected
        _check(engine, "This is a high quality product.", "COMPOUND_ADJ_HYPHEN")
        _check(engine, "She is a well known author.", "COMPOUND_ADJ_HYPHEN")


class TestContractionPeriods:
    def test_dr_period(self, engine):
        _check(engine, "Reviewed by Dr. Smith.", "CONTRACTION_PERIODS")

    def test_mr_period(self, engine):
        _check(engine, "Mr. Jones attended.", "CONTRACTION_PERIODS")

    def test_st_and_ltd_mid_sentence(self, engine):
        r1 = _check(engine, "He visited St. Patrick Cathedral.", "CONTRACTION_PERIODS")
        assert any(res.corrected.strip() == "St" for res in r1 if res.rule_id == "CONTRACTION_PERIODS")
        r2 = _check(engine, "Global Corp Ltd. has expanded.", "CONTRACTION_PERIODS")
        assert any(res.corrected.strip() == "Ltd" for res in r2 if res.rule_id == "CONTRACTION_PERIODS")

    def test_st_and_ltd_sentence_end_preserved(self, engine):
        # Sentence-ending full stop after St. or Ltd. must be preserved
        res1 = _check(engine, "Global Corp Ltd. They started in 2020.")
        assert "CONTRACTION_PERIODS" not in [r.rule_id for r in res1]
        res2 = _check(engine, "They live on Main St. They moved in 2020.")
        assert "CONTRACTION_PERIODS" not in [r.rule_id for r in res2]

    def test_ambiguous_st_preserved(self, engine):
        # Prevent ambiguous St. from being automatically changed when it may mean either Street or Saint
        res1 = _check(engine, "He lives on High St. Peter works there.")
        assert "CONTRACTION_PERIODS" not in [r.rule_id for r in res1]

        res2 = _check(engine, "Walk down 5th St. quietly.")
        assert "CONTRACTION_PERIODS" not in [r.rule_id for r in res2]

        # Live run check: ensure text is unchanged
        for text in [
            "He lives on High St. Peter works there.",
            "Walk down 5th St. quietly.",
            "Global Corp Ltd. They started in 2020."
        ]:
            p = Paragraph(id="p_st", text=text, runs=[Run(text=text)], style_name="Normal")
            engine.process_paragraph(p, dry_run=False)
            assert p.text == text

    def test_no_period_ok(self, engine):
        results = _check(engine, "Reviewed by Dr Smith.")
        ids = [r.rule_id for r in results]
        assert "CONTRACTION_PERIODS" not in ids


class TestPercent001:
    def test_numeral_with_percent_converted(self, engine):
        r1 = _check(engine, "Found in over 20 percent of students.", "PERCENT_001")
        assert any(res.corrected == "%" for res in r1 if res.rule_id == "PERCENT_001")
        r2 = _check(engine, "Found in 5 per cent of cases.", "PERCENT_001")
        assert any(res.corrected == "%" for res in r2 if res.rule_id == "PERCENT_001")

    def test_prose_percent_preserved(self, engine):
        # Standalone prose without numerals must NOT be replaced with '%'
        res1 = _check(engine, "A large percent of respondents agreed.")
        assert "PERCENT_001" not in [r.rule_id for r in res1]
        res2 = _check(engine, "What percent of the budget was used?")
        assert "PERCENT_001" not in [r.rule_id for r in res2]
        res3 = _check(engine, "Results are expressed in per cent.")
        assert "PERCENT_001" not in [r.rule_id for r in res3]

    def test_live_correction_percent(self, engine):
        para = Paragraph(id="p1", text="Nearly 15 percent of cases were observed.", runs=[Run(text="Nearly 15 percent of cases were observed.")], style_name="Normal")
        engine.process_paragraph(para, dry_run=False)
        assert para.text == "Nearly 15% of cases were observed."


class TestFigAndTableCitationFormat:
    def test_sentence_start_capitalized(self, engine):
        # Sentence start must be capitalized: Figure N, Table N
        r1 = _check(engine, "Fig. 1 shows the result.", "FIG_CITATION_FORMAT")
        assert any(res.corrected == "Figure 1" for res in r1 if res.rule_id == "FIG_CITATION_FORMAT")
        r2 = _check(engine, "Tab. 2 provides the summary.", "TABLE_CITATION_FORMAT")
        assert any(res.corrected == "Table 2" for res in r2 if res.rule_id == "TABLE_CITATION_FORMAT")

    def test_mid_sentence_lowercase(self, engine):
        # Mid-sentence callouts must be lowercase: figure N, table N
        r1 = _check(engine, "As shown in Fig. 1, results are consistent.", "FIG_CITATION_FORMAT")
        assert any(res.corrected == "figure 1" for res in r1 if res.rule_id == "FIG_CITATION_FORMAT")
        r2 = _check(engine, "As shown in Figure 1, results are consistent.", "FIG_CITATION_FORMAT")
        assert any(res.corrected == "figure 1" for res in r2 if res.rule_id == "FIG_CITATION_FORMAT")
        r3 = _check(engine, "See Tab. 2 for parameters.", "TABLE_CITATION_FORMAT")
        assert any(res.corrected == "table 2" for res in r3 if res.rule_id == "TABLE_CITATION_FORMAT")
        r4 = _check(engine, "See Table 2 for parameters.", "TABLE_CITATION_FORMAT")
        assert any(res.corrected == "table 2" for res in r4 if res.rule_id == "TABLE_CITATION_FORMAT")

    def test_already_correct_ok(self, engine):
        res1 = _check(engine, "Figure 1 shows the result.")
        assert "FIG_CITATION_FORMAT" not in [r.rule_id for r in res1]
        res2 = _check(engine, "As shown in figure 1 and table 2.")
        assert "FIG_CITATION_FORMAT" not in [r.rule_id for r in res2]
        assert "TABLE_CITATION_FORMAT" not in [r.rule_id for r in res2]

    def test_live_correction_citations(self, engine):
        para1 = Paragraph(id="p1", text="Fig. 1 shows the trend. As shown in Figure 1, values rise.", runs=[Run(text="Fig. 1 shows the trend. As shown in Figure 1, values rise.")], style_name="Normal")
        engine.process_paragraph(para1, dry_run=False)
        assert para1.text == "Figure 1 shows the trend. As shown in figure 1, values rise."


class TestSerialCommaUniSC:
    def test_oxford_comma_flagged(self, engine):
        """UniSC omits serial comma — three-item list with Oxford comma should be flagged as an editorial suggestion (not auto-fixed)."""
        r = _check(
            engine,
            "We studied physics, chemistry, and biology.",
            "SERIAL_COMMA_UNISC"
        )
        serial_res = [res for res in r if res.rule_id == "SERIAL_COMMA_UNISC"]
        assert len(serial_res) > 0
        assert serial_res[0].status != "Auto-fixed"
        assert serial_res[0].severity == "Suggestion"

    def test_serial_comma_never_auto_altered_by_apply_confirmed_fixes(self, engine):
        """Never alter technical-list punctuation automatically without an approved rule."""
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.rules.engine import RuleResult

        dom = DocumentDOM()
        para = Paragraph(
            id="p1",
            text="We studied physics, chemistry, and biology in this lab.",
            runs=[Run(text="We studied physics, chemistry, and biology in this lab.")],
            style_name="Normal"
        )
        dom.raw_paragraphs = [para]
        fake_fix = RuleResult(
            rule_id="SERIAL_COMMA_UNISC",
            status="Fail",
            message="Editorial suggestion",
            original="physics, chemistry, and biology",
            corrected="physics, chemistry and biology",
            para_index=0,
            accepted=True
        )
        engine.apply_confirmed_fixes(dom, [fake_fix])
        # Text must remain untouched: technical-list punctuation is never altered automatically
        assert dom.raw_paragraphs[0].text == "We studied physics, chemistry, and biology in this lab."

    def test_internal_conjunction_not_flagged(self, engine):
        """Elements with internal conjunctions must preserve the serial comma (UniSC §6.1)."""
        results = _check(engine, "Funds were allocated for equipment, salaries, and research and development.")
        ids = [r.rule_id for r in results]
        assert "SERIAL_COMMA_UNISC" not in ids

    def test_wiley_internal_conjunction_not_flagged(self, engine):
        """Wiley example with internal conjunction from stylesheet must not be flagged."""
        results = _check(engine, "The three Wiley divisions are School, Higher Education, and Professional and Trade.")
        ids = [r.rule_id for r in results]
        assert "SERIAL_COMMA_UNISC" not in ids

    def test_compound_sentence_not_flagged(self, engine):
        """Independent clauses joined by ', and' must not be flagged as serial comma errors."""
        results = _check(engine, "Many computers will recognise the hard drive when turned on, and this makes computer setup much easier.")
        ids = [r.rule_id for r in results]
        assert "SERIAL_COMMA_UNISC" not in ids

    def test_no_serial_comma_ok(self, engine):
        """Valid list without serial comma is not flagged."""
        results = _check(engine, "We studied physics, chemistry and biology.")
        ids = [r.rule_id for r in results]
        assert "SERIAL_COMMA_UNISC" not in ids


# ─── Source Lines ─────────────────────────────────────────────────────────────

class TestSourceLineUSCCopyright:
    def test_usc_source_no_copyright(self, engine):
        _check(
            engine,
            "Source: University of the Sunshine Coast (2026). This material was developed in-house.",
            "SOURCE_LINE_USC_COPYRIGHT"
        )

    def test_usc_source_with_copyright_ok(self, engine):
        results = _check(
            engine,
            "Source: © University of the Sunshine Coast (2026)."
        )
        ids = [r.rule_id for r in results]
        assert "SOURCE_LINE_USC_COPYRIGHT" not in ids


# ─── Config Integrity ─────────────────────────────────────────────────────────

class TestConfigIntegrity:
    def test_config_loads(self, engine):
        assert len(engine.rules) >= 34, f"Expected at least 34 rules, got {len(engine.rules)}"

    def test_all_rules_have_pattern_or_no_fix(self, engine):
        for rule in engine.rules:
            if rule.auto_fix:
                assert rule.pattern, f"Rule {rule.rule_id} is auto_fix=True but has no pattern"

    def test_no_duplicate_rule_ids(self, engine):
        ids = [r.rule_id for r in engine.rules]
        assert len(ids) == len(set(ids)), f"Duplicate rule IDs found: {[x for x in ids if ids.count(x) > 1]}"


class TestTitleFormatClassification:
    def test_title_format_exceptions(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.classifier.structure import StructureClassifier
        from journal_engine.checkers.front_matter import FrontMatterChecker
        
        # 1. "Storyboard" in Title case should NOT produce TITLE_FORMAT warning
        dom1 = DocumentDOM()
        dom1.raw_paragraphs.append(Paragraph(
            id="p0",
            text="Storyboard",
            style_name="Title",
            source="body",
            docx_para_index=0,
            runs=[Run(text="Storyboard")]
        ))
        
        classifier = StructureClassifier()
        dom1 = classifier.classify(dom1)
        
        # Verify it is classified as a title
        assert dom1.front_matter.title == "Storyboard"
        
        checker = FrontMatterChecker()
        issues1 = checker.check(dom1, {})
        title_issues1 = [i for i in issues1 if i.rule_id == "TITLE_FORMAT"]
        assert len(title_issues1) == 0
        
        # 2. A normal body paragraph should NOT be classified as title or produce TITLE_FORMAT warning
        dom2 = DocumentDOM()
        # Normal body text paragraph
        body_text = "The details of momentum and energy modelling will become more important later in the CFD sequence. For this module, the important point is that the same control-volume balance logic applies across the governing equations."
        dom2.raw_paragraphs.append(Paragraph(
            id="p0",
            text=body_text,
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text=body_text)]
        ))
        
        dom2 = classifier.classify(dom2)
        # It should not be classified as title since it doesn't match the title structure/heuristics
        assert dom2.front_matter.title is None or dom2.front_matter.title != body_text
        
        issues2 = checker.check(dom2, {})
        title_issues2 = [i for i in issues2 if i.rule_id == "TITLE_FORMAT"]
        assert len(title_issues2) == 0
        
        # 3. Location mapping: verify the issue's para_index matches the paragraph containing the title
        dom3 = DocumentDOM()
        dom3.raw_paragraphs.append(Paragraph(
            id="p0",
            text="invalid title ending with period.",
            style_name="Title",
            source="body",
            docx_para_index=0,
            runs=[Run(text="invalid title ending with period.")]
        ))
        
        dom3 = classifier.classify(dom3)
        issues3 = checker.check(dom3, {})
        title_issues3 = [i for i in issues3 if i.rule_id == "TITLE_FORMAT"]
        
        assert len(title_issues3) > 0
        for issue in title_issues3:
            assert issue.para_index == 0
            assert dom3.raw_paragraphs[issue.para_index].text == dom3.front_matter.title


# ─── UniSC Copy-Editing Rules (Rules 1 - 28) ──────────────────────────────────

class TestSpacedHyphenParenthetical:
    def test_spaced_hyphen_flagged(self, engine):
        r = _check(engine, "The method - as described - was effective.", "SPACED_HYPHEN_PARENTHETICAL")
        assert any("–" in res.corrected for res in r if res.rule_id == "SPACED_HYPHEN_PARENTHETICAL")

    def test_spaced_en_dash_ok(self, engine):
        results = _check(engine, "The method – as described – was effective.")
        ids = [r.rule_id for r in results]
        assert "SPACED_HYPHEN_PARENTHETICAL" not in ids

    def test_hyphenated_compound_ok(self, engine):
        results = _check(engine, "This is a high-speed system.")
        ids = [r.rule_id for r in results]
        assert "SPACED_HYPHEN_PARENTHETICAL" not in ids


class TestPercentSpacing:
    def test_percent_space_flagged(self, engine):
        r = _check(engine, "Over 25 % of participants agreed.", "PERCENT_SPACING")
        assert any("25%" in res.corrected for res in r if res.rule_id == "PERCENT_SPACING")

    def test_percent_no_space_ok(self, engine):
        results = _check(engine, "Over 25% of participants agreed.")
        ids = [r.rule_id for r in results]
        assert "PERCENT_SPACING" not in ids


class TestThousandsSeparator:
    def test_thousands_comma_flagged_above_9999(self, engine):
        r = _check(engine, "The sample contained 15,000 observations.", "THOUSANDS_SEPARATOR_THIN_SPACE")
        assert any("\u2009" in res.corrected or "15" in res.corrected for res in r if res.rule_id == "THOUSANDS_SEPARATOR_THIN_SPACE")

    def test_thousands_thin_space_ok(self, engine):
        results = _check(engine, "The sample contained 15\u2009000 observations.")
        ids = [r.rule_id for r in results]
        assert "THOUSANDS_SEPARATOR_THIN_SPACE" not in ids

    def test_number_under_10000_ok(self, engine):
        # 1000 to 9999 does not require thin space per rule (\b\d{2,3},\d{3}\b)
        results = _check(engine, "The sample contained 5000 observations.")
        ids = [r.rule_id for r in results]
        assert "THOUSANDS_SEPARATOR_THIN_SPACE" not in ids


class TestTimeFormat:
    def test_colon_time_flagged(self, engine):
        r = _check(engine, "The seminar begins at 9:30am.", "TIME_FORMAT_UNISC")
        assert any("9.30 am" in res.corrected for res in r if res.rule_id == "TIME_FORMAT_UNISC")

    def test_time_unspaced_am_flagged(self, engine):
        r = _check(engine, "The lecture is at 4pm.", "TIME_FORMAT_NO_MINUTES")
        assert any("4 pm" in res.corrected for res in r if res.rule_id == "TIME_FORMAT_NO_MINUTES")

    def test_valid_unisc_time_ok(self, engine):
        results = _check(engine, "The seminar begins at 9.30 am and ends at 4 pm.")
        ids = [r.rule_id for r in results]
        assert "TIME_FORMAT_UNISC" not in ids
        assert "TIME_FORMAT_NO_MINUTES" not in ids


class TestDatesDmy:
    def test_mdy_date_flagged(self, engine):
        r = _check(engine, "The submission deadline is March 3, 2023.", "DATE_FORMAT_DMY")
        assert any("3 March 2023" in res.corrected for res in r if res.rule_id == "DATE_FORMAT_DMY")

    def test_date_ordinal_flagged(self, engine):
        r = _check(engine, "The term begins on 3rd March 2023.", "DATE_ORDINAL_REMOVAL")
        assert any("3 March 2023" in res.corrected for res in r if res.rule_id == "DATE_ORDINAL_REMOVAL")

    def test_valid_dmy_date_ok(self, engine):
        results = _check(engine, "The term begins on 3 March 2023.")
        ids = [r.rule_id for r in results]
        assert "DATE_FORMAT_DMY" not in ids
        assert "DATE_ORDINAL_REMOVAL" not in ids


class TestCenturySpellingRule:
    def test_numeric_century_flagged(self, engine):
        _check(engine, "Developments in the 21st century were rapid.", "CENTURY_SPELLING")

    def test_hyphenated_numeric_century_flagged(self, engine):
        _check(engine, "A 19th-century novel was analysed.", "CENTURY_SPELLING")

    def test_spelled_out_century_ok(self, engine):
        results = _check(engine, "Developments in the twenty-first century were rapid.")
        ids = [r.rule_id for r in results]
        assert "CENTURY_SPELLING" not in ids


class TestVsUsage:
    def test_running_text_vs_flagged(self, engine):
        r = _check(engine, "The experiment compares group A vs group B.", "VS_RUNNING_TEXT")
        assert any("versus" in res.corrected for res in r if res.rule_id == "VS_RUNNING_TEXT")

    def test_parenthetical_vs_dot_flagged(self, engine):
        r = _check(engine, "Consider the comparison (group A vs. group B).", "VS_PARENTHETICAL")
        assert any("vs " in res.corrected for res in r if res.rule_id == "VS_PARENTHETICAL")

    def test_parenthetical_vs_no_dot_ok(self, engine):
        results = _check(engine, "Consider the comparison (group A vs group B).")
        ids = [r.rule_id for r in results]
        assert "VS_PARENTHETICAL" not in ids

    def test_table_heading_vs_suppresses_autofix(self, engine):
        # In compact table header cells, vs must NOT be auto-fixed into versus
        para = Paragraph(
            id="p_tbl_head",
            text="Error vs exact (%)",
            runs=[Run(text="Error vs exact (%)")],
            style_name="Table Header",
            source="table:0:r0c3",
            is_heading=True
        )
        results = engine.process_paragraph(para, para_index=0, dry_run=True)
        vs_res = [r for r in results if r.rule_id == "VS_RUNNING_TEXT"]
        assert len(vs_res) == 1
        assert vs_res[0].status == "Fail"
        assert vs_res[0].severity == "Suggestion"
        assert vs_res[0].corrected == ""

        # Confirm non-destructive behavior in live mode
        engine.process_paragraph(para, para_index=0, dry_run=False)
        assert para.text == "Error vs exact (%)"

    def test_actual_docx_table_header_vs_integration(self, engine):
        import tempfile
        import docx
        from docx.oxml import OxmlElement
        from journal_engine.parser.docx_parser import DocxParser

        doc = docx.Document()
        doc.add_paragraph("We compare Group A vs Group B in standard text.")

        # Table 1: with designated header row (<w:tblHeader/>)
        tbl1 = doc.add_table(rows=2, cols=2)
        trPr1 = tbl1.rows[0]._tr.get_or_add_trPr()
        trPr1.append(OxmlElement("w:tblHeader"))
        tbl1.rows[0].cells[0].paragraphs[0].text = "Variable"
        tbl1.rows[0].cells[1].paragraphs[0].text = "Error vs exact (%)"
        tbl1.rows[1].cells[0].paragraphs[0].text = "Model A"
        tbl1.rows[1].cells[1].paragraphs[0].text = "Evaluated under training vs test conditions"

        # Table 2: WITHOUT designated header row (plain data table)
        tbl2 = doc.add_table(rows=1, cols=2)
        tbl2.rows[0].cells[0].paragraphs[0].text = "Param 1"
        tbl2.rows[0].cells[1].paragraphs[0].text = "Design vs benchmark specification"

        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f:
            temp_in = f.name
        doc.save(temp_in)

        try:
            parser = DocxParser(temp_in)
            dom = parser.parse()

            # Verify Dry-run: Header cell produces Suggestion (Fail); body cells produce Auto-fixed
            dry_results = []
            for idx, p in enumerate(dom.raw_paragraphs):
                res = engine.process_paragraph(p, para_index=idx, dry_run=True)
                dry_results.extend([(p.text, r) for r in res if r.rule_id == "VS_RUNNING_TEXT"])

            # 1. Header cell with 'vs': Suggestion only, not auto-fixed
            hdr_vs = [r for t, r in dry_results if "Error vs exact" in t]
            assert len(hdr_vs) == 1
            assert hdr_vs[0].status == "Fail"
            assert hdr_vs[0].severity == "Suggestion"
            assert hdr_vs[0].corrected == ""

            # 2. Table 1 body cell with 'vs': Auto-fixed to versus
            body_cell_vs = [r for t, r in dry_results if "training vs test" in t]
            assert len(body_cell_vs) == 1
            assert body_cell_vs[0].status == "Auto-fixed"
            assert body_cell_vs[0].corrected == "versus"

            # 3. Document body paragraph: Auto-fixed to versus
            doc_body_vs = [r for t, r in dry_results if "Group A vs Group B" in t]
            assert len(doc_body_vs) == 1
            assert doc_body_vs[0].status == "Auto-fixed"

            # 4. Table 2 (no designated header): Row 0 cell is Auto-fixed to versus
            tbl2_vs = [r for t, r in dry_results if "Design vs benchmark" in t]
            assert len(tbl2_vs) == 1
            assert tbl2_vs[0].status == "Auto-fixed"

            # Live run and save: confirm header remains untouched while body prose is updated
            for idx, p in enumerate(dom.raw_paragraphs):
                engine.process_paragraph(p, para_index=idx, dry_run=False)

            with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f_out:
                temp_out = f_out.name

            try:
                parser.save_corrected_document(dom, temp_out)
                doc_saved = docx.Document(temp_out)

                # Body prose updated to versus
                assert doc_saved.paragraphs[0].text == "We compare Group A versus Group B in standard text."
                # Table 1 Header text UNCHANGED (preserved for compact display)
                assert doc_saved.tables[0].rows[0].cells[1].paragraphs[0].text == "Error vs exact (%)"
                # Table 1 Body cell updated to versus
                assert doc_saved.tables[0].rows[1].cells[1].paragraphs[0].text == "Evaluated under training versus test conditions"
                # Table 2 (no designated header) updated to versus
                assert doc_saved.tables[1].rows[0].cells[1].paragraphs[0].text == "Design versus benchmark specification"
            finally:
                if os.path.exists(temp_out):
                    os.unlink(temp_out)
        finally:
            if os.path.exists(temp_in):
                os.unlink(temp_in)


class TestFigureAndTableCallouts:
    def test_capitalized_figure_callout_flagged(self, engine):
        r = _check(engine, "As illustrated in Figure 2.1, trends are consistent.", "FIG_CITATION_FORMAT")
        assert any(res.corrected == "figure 2.1" for res in r if res.rule_id == "FIG_CITATION_FORMAT")
        # Ensure redundant LOWERCASE_FIG_CALLOUT is eliminated and no duplicate finding exists
        fig_findings = [res for res in r if res.rule_id in ("FIG_CITATION_FORMAT", "LOWERCASE_FIG_CALLOUT")]
        assert len(fig_findings) == 1

    def test_capitalized_table_callout_flagged(self, engine):
        r = _check(engine, "Refer to Table 4 for the summary.", "LOWERCASE_TABLE_CALLOUT")
        assert any("table 4" in res.corrected for res in r if res.rule_id == "LOWERCASE_TABLE_CALLOUT")

    def test_sentence_initial_figure_not_flagged(self, engine):
        results = _check(engine, "Figure 2.1 illustrates the main findings.")
        ids = [r.rule_id for r in results]
        assert "FIG_CITATION_FORMAT" not in ids
        assert "LOWERCASE_FIG_CALLOUT" not in ids


class TestCaptionsNoTrailingPeriod:
    def test_caption_with_period_flagged(self, engine):
        _check(engine, "Figure 1: Overview of the architecture.", "CAPTION_NO_TRAILING_PERIOD")
        _check(engine, "Table 2: Summary of participants.", "CAPTION_NO_TRAILING_PERIOD")

    def test_caption_without_period_ok(self, engine):
        results = _check(engine, "Figure 1: Overview of the architecture")
        ids = [r.rule_id for r in results]
        assert "CAPTION_NO_TRAILING_PERIOD" not in ids


class TestSectionCrossReferences:
    def test_capitalized_section_cross_ref_flagged(self, engine):
        r = _check(engine, "Details are presented in Section 2.1 of the report.", "SECTION_CROSS_REFERENCE_FORMAT")
        assert any("section 2.1" in res.corrected for res in r if res.rule_id == "SECTION_CROSS_REFERENCE_FORMAT")

    def test_sentence_initial_section_not_flagged(self, engine):
        results = _check(engine, "Section 2.1 outlines the experimental setup.")
        ids = [r.rule_id for r in results]
        assert "SECTION_CROSS_REFERENCE_FORMAT" not in ids


class TestEquationFormatting:
    def test_capitalized_equation_callout_flagged(self, engine):
        r = _check(engine, "The balance is computed using Equation (1).", "EQUATION_CITATION_FORMAT")
        assert any("equation" in res.corrected for res in r if res.rule_id == "EQUATION_CITATION_FORMAT")

    def test_equation_without_parentheses_flagged(self, engine):
        r = _check(engine, "Refer to equation 3 for derivation.", "EQUATION_PARENS_FORMAT")
        assert any("equation (3)" in res.corrected for res in r if res.rule_id == "EQUATION_PARENS_FORMAT")

    def test_valid_equation_reference_ok(self, engine):
        results = _check(engine, "Refer to equation (3) for derivation.")
        ids = [r.rule_id for r in results]
        assert "EQUATION_CITATION_FORMAT" not in ids
        assert "EQUATION_PARENS_FORMAT" not in ids


class TestWatchSectionStyle:
    def test_invalid_watch_format_flagged(self, engine):
        _check(engine, "Watch: intro video", "WATCH_SECTION_FORMAT")

    def test_valid_watch_format_ok(self, engine):
        results = _check(engine, "Watch: Fluid mechanics fundamentals [10.30 mins]")
        ids = [r.rule_id for r in results]
        assert "WATCH_SECTION_FORMAT" not in ids


class TestActivitySectionStyle:
    def test_invalid_activity_format_flagged(self, engine):
        _check(engine, "activity: lowercase activity header", "ACTIVITY_SECTION_FORMAT")

    def test_valid_activity_format_ok(self, engine):
        results = _check(engine, "Activity: Discussion on research methods")
        ids = [r.rule_id for r in results]
        assert "ACTIVITY_SECTION_FORMAT" not in ids


class TestHotspotInstructions:
    def test_arabic_numeral_hotspot_flagged(self, engine):
        _check(engine, "Hotspot instructions: step 1 select the node", "HOTSPOT_INSTRUCTIONS_ROMAN")

    def test_roman_hotspot_ok(self, engine):
        results = _check(engine, "Hotspot instructions: (i) select the node, (ii) inspect values.")
        ids = [r.rule_id for r in results]
        assert "HOTSPOT_INSTRUCTIONS_ROMAN" not in ids


class TestReadSectionStyle:
    def test_quoted_read_title_flagged(self, engine):
        _check(engine, 'Read: "The Future of Clean Energy"', "READ_SECTION_FORMAT")

    def test_unquoted_read_title_ok(self, engine):
        results = _check(engine, "Read: The Future of Clean Energy")
        ids = [r.rule_id for r in results]
        assert "READ_SECTION_FORMAT" not in ids

    def test_read_section_quotes_flagged_by_checker(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text='Read: "The Architecture of Open Systems"',
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text='Read: "The Architecture of Open Systems"')]
        ))
        checker = StyleConventionsChecker()
        issues = checker.check(dom, {})
        rule_ids = [i.rule_id for i in issues]
        assert "READ_TITLE_QUOTES" in rule_ids

    def test_read_section_italics_flagged_by_checker(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text="Read: The Architecture of Open Systems",
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[
                Run(text="Read: "),
                Run(text="The Architecture of Open Systems", is_italic=True)
            ]
        ))
        checker = StyleConventionsChecker()
        issues = checker.check(dom, {})
        rule_ids = [i.rule_id for i in issues]
        assert "READ_TITLE_ITALICS" in rule_ids

    def test_read_section_missing_hyperlink_flagged_when_document_has_hyperlinks(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        # Paragraph 0 has a valid hyperlink, demonstrating the document format exposes hyperlinks
        dom.raw_paragraphs.append(Paragraph(
            id="p0",
            text="See our website for details.",
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text="See our website for details.", is_url=True)]
        ))
        # Paragraph 1 is a Read: section whose title is not hyperlinked
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text="Read: The Architecture of Open Systems",
            style_name="Normal",
            source="body",
            docx_para_index=1,
            runs=[Run(text="Read: The Architecture of Open Systems", is_url=False)]
        ))
        checker = StyleConventionsChecker()
        issues = checker.check(dom, {})
        rule_ids = [i.rule_id for i in issues]
        assert "READ_TITLE_NOT_HYPERLINKED" in rule_ids

    def test_read_section_plain_text_no_hyperlink_not_flagged(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        # Plain text without any exposed hyperlink metadata in the document
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text="Read: The Architecture of Open Systems",
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text="Read: The Architecture of Open Systems")]
        ))
        checker = StyleConventionsChecker()
        issues = checker.check(dom, {})
        rule_ids = [i.rule_id for i in issues]
        assert "READ_TITLE_NOT_HYPERLINKED" not in rule_ids


class TestUniSCHeadingsChecker:
    def test_heading_sentence_case(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.headings import HeadingsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="h1",
            text="Advanced Computational Fluid Dynamics",
            style_name="Heading 1",
            source="body",
            docx_para_index=0,
            runs=[Run(text="Advanced Computational Fluid Dynamics")]
        ))

        checker = HeadingsChecker()
        profile = {"heading_case": "sentence_case"}
        issues = checker.check(dom, profile)
        rule_ids = [i.rule_id for i in issues]
        assert "HEADING_SENTENCE_CASE" in rule_ids

    def test_heading_sentence_case_valid(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.headings import HeadingsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="h1",
            text="Advanced computational fluid dynamics",
            style_name="Heading 1",
            source="body",
            docx_para_index=0,
            runs=[Run(text="Advanced computational fluid dynamics")]
        ))

        checker = HeadingsChecker()
        profile = {"heading_case": "sentence_case"}
        issues = checker.check(dom, profile)
        sentence_case_issues = [i for i in issues if i.rule_id == "HEADING_SENTENCE_CASE"]
        assert len(sentence_case_issues) == 0

    def test_heading_colon_lowercase(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.headings import HeadingsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="h1",
            text="Module Overview: Getting Started",
            style_name="Heading 1",
            source="body",
            docx_para_index=0,
            runs=[Run(text="Module Overview: Getting Started")]
        ))

        checker = HeadingsChecker()
        profile = {"heading_case": "sentence_case"}
        issues = checker.check(dom, profile)
        rule_ids = [i.rule_id for i in issues]
        assert "HEADING_COLON_LOWERCASE" in rule_ids

    def test_heading_colon_exception_caps(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.headings import HeadingsChecker

        # Activity requires capital letter after colon
        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="h1",
            text="Activity: group simulation task",
            style_name="Heading 2",
            source="body",
            docx_para_index=0,
            runs=[Run(text="Activity: group simulation task")]
        ))

        checker = HeadingsChecker()
        profile = {"heading_case": "sentence_case"}
        issues = checker.check(dom, profile)
        rule_ids = [i.rule_id for i in issues]
        assert "HEADING_COLON_EXCEPTION_CAPS" in rule_ids

    def test_heading_colon_exception_caps_valid(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.headings import HeadingsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="h1",
            text="Activity: Group simulation task",
            style_name="Heading 2",
            source="body",
            docx_para_index=0,
            runs=[Run(text="Activity: Group simulation task")]
        ))

        checker = HeadingsChecker()
        profile = {"heading_case": "sentence_case"}
        issues = checker.check(dom, profile)
        colon_issues = [i for i in issues if i.rule_id in ("HEADING_COLON_LOWERCASE", "HEADING_COLON_EXCEPTION_CAPS")]
        assert len(colon_issues) == 0


class TestUniSCStyleConventionsChecker:
    def test_double_quotes_enforced(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text="The participant stated, 'the results were unexpected' during the interview.",
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text="The participant stated, 'the results were unexpected' during the interview.")]
        ))

        checker = StyleConventionsChecker()
        profile = {"quotation_style": "double"}
        issues = checker.check(dom, profile)
        rule_ids = [i.rule_id for i in issues]
        assert "DOUBLE_QUOTES" in rule_ids

    def test_double_quotes_valid(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text='The participant stated, "the results were unexpected" during the interview.',
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text='The participant stated, "the results were unexpected" during the interview.')]
        ))

        checker = StyleConventionsChecker()
        profile = {"quotation_style": "double"}
        issues = checker.check(dom, profile)
        double_quote_issues = [i for i in issues if i.rule_id == "DOUBLE_QUOTES"]
        assert len(double_quote_issues) == 0

    def test_punctuation_outside_quotes(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text='He defined it as "a singular event."',
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text='He defined it as "a singular event."')]
        ))

        checker = StyleConventionsChecker()
        profile = {"quotation_style": "double"}
        issues = checker.check(dom, profile)
        rule_ids = [i.rule_id for i in issues]
        assert "PUNCTUATION_OUTSIDE_QUOTES" in rule_ids

    def test_punctuation_outside_quotes_valid(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text='He defined it as "a singular event".',
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text='He defined it as "a singular event".')]
        ))

        checker = StyleConventionsChecker()
        profile = {"quotation_style": "double"}
        issues = checker.check(dom, profile)
        punc_issues = [i for i in issues if i.rule_id == "PUNCTUATION_OUTSIDE_QUOTES"]
        assert len(punc_issues) == 0

    def test_numbers_1_9_spelled_out(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(
            id="p1",
            text="There were 5 participants in the test session.",
            style_name="Normal",
            source="body",
            docx_para_index=0,
            runs=[Run(text="There were 5 participants in the test session.")]
        ))

        checker = StyleConventionsChecker()
        profile = {"numbers_1_9_spelled_out": True}
        issues = checker.check(dom, profile)
        rule_ids = [i.rule_id for i in issues]
        assert "NUMBER_SPELLING_1_9" in rule_ids

    def test_numbers_1_9_exceptions_not_flagged(self):
        from journal_engine.dom import DocumentDOM, Paragraph, Run
        from journal_engine.checkers.style_conventions import StyleConventionsChecker

        dom = DocumentDOM()
        exception_texts = [
            "About 5% of participants completed the survey.",
            "The sample weighed 5 kg.",
            "Complete Task 2 before Module 3.",
            "Refer to Table 4 and Figure 1.",
        ]
        for idx, t in enumerate(exception_texts):
            dom.raw_paragraphs.append(Paragraph(
                id=f"p{idx}",
                text=t,
                style_name="Normal",
                source="body",
                docx_para_index=idx,
                runs=[Run(text=t)]
            ))

        checker = StyleConventionsChecker()
        profile = {"numbers_1_9_spelled_out": True}
        issues = checker.check(dom, profile)
        number_issues = [i for i in issues if i.rule_id == "NUMBER_SPELLING_1_9"]
        assert len(number_issues) == 0


class TestUniSCProductionAnalyze:
    @pytest.fixture
    def client(self):
        from rest_framework.test import APIClient
        return APIClient()

    def test_century_spelling_in_production_analyze(self, client):
        """
        Regression test: Verify that century-spelling rule executes through
        the real /analyze production endpoint exactly once with prescribed correction.
        """
        payload = {
            "text": "Developments in the 21st century transformed education.",
            "config": "unisc_risepoint.json",
            "target_language": "uk"
        }
        resp = client.post("/analyze", payload, format="json")
        assert resp.status_code == 200
        data = resp.json()
        century_issues = [i for i in data if i["rule_id"] == "CENTURY_SPELLING"]
        assert len(century_issues) == 1, f"Expected exactly 1 CENTURY_SPELLING issue, got: {century_issues}"
        assert century_issues[0]["original"] == "21st century"
        assert century_issues[0]["corrected"] == "twenty-first century"

    def test_century_spelling_hyphenated(self, client):
        """Hyphenated century such as '19th-century' is flagged with prescribed correction."""
        payload = {
            "text": "The 19th-century literature was discussed.",
            "config": "unisc_risepoint.json",
            "target_language": "uk"
        }
        resp = client.post("/analyze", payload, format="json")
        assert resp.status_code == 200
        data = resp.json()
        century_issues = [i for i in data if i["rule_id"] == "CENTURY_SPELLING"]
        assert len(century_issues) == 1
        assert century_issues[0]["original"] == "19th-century"
        assert century_issues[0]["corrected"] == "nineteenth-century"

    def test_legitimate_numerical_contexts_not_flagged(self, client):
        """Dates and item rankings must not be flagged by century spelling."""
        payload = {
            "text": "The meeting is on 21 March 2024. Table 21 shows the 21st item in the inventory.",
            "config": "unisc_risepoint.json",
            "target_language": "uk"
        }
        resp = client.post("/analyze", payload, format="json")
        assert resp.status_code == 200
        data = resp.json()
        century_issues = [i for i in data if i["rule_id"] == "CENTURY_SPELLING"]
        assert len(century_issues) == 0

    def test_plain_text_storyboard_headings_in_production(self, client):
        """
        Plain-text storyboard headings from Word Add-in (Normal style, unformatted)
        must be recognized and trigger heading capitalisation checks.
        """
        text = "Activity: group task instructions\nListen: podcast overview\nNote: wear protective gloves before starting."
        payload = {
            "text": text,
            "config": "unisc_risepoint.json",
            "target_language": "uk"
        }
        resp = client.post("/analyze", payload, format="json")
        assert resp.status_code == 200
        data = resp.json()
        
        # Activity: group task -> should flag HEADING_COLON_EXCEPTION_CAPS
        act_issues = [i for i in data if i["rule_id"] == "HEADING_COLON_EXCEPTION_CAPS" and "Activity:" in i.get("original", "")]
        assert len(act_issues) == 1
        assert act_issues[0]["corrected"] == "Activity: Group task instructions"
        
        # Listen: podcast overview -> should flag HEADING_COLON_EXCEPTION_CAPS
        listen_issues = [i for i in data if i["rule_id"] == "HEADING_COLON_EXCEPTION_CAPS" and "Listen:" in i.get("original", "")]
        assert len(listen_issues) == 1
        assert listen_issues[0]["corrected"] == "Listen: Podcast overview"
        
        # Note: wear protective gloves... -> Ordinary body paragraph with colon, must NOT be flagged as a heading issue
        note_issues = [i for i in data if "Note:" in i.get("original", "") and "HEADING" in i.get("rule_id", "")]
        assert len(note_issues) == 0


class TestInstructionalProseReferenceFalsePositive:
    """
    Unit regression tests for UniSC false-positive reference detection prevention.
    Verifies that:
    1. The exact single-cell table sentence does not trigger reference findings.
    2. Instructional prose with parentheses/quotes does not trigger reference findings.
    3. Structure classifier correctly distinguishes reference metadata/headings and exits back matter.
    4. ReferencesChecker accurately extracts Harvard unparenthesized years and rejects non-reference candidates.
    """
    def test_exact_sentence_via_rule_engine(self, engine):
        text = "Put in-page component content into a single-cell table (as shown in the templates below) to make it clear which content relates to the component."
        para = Paragraph(id="p0", text=text, runs=[Run(text=text)], style_name="Normal")
        results = engine.process_paragraph(para, para_index=0, dry_run=True)
        rule_ids = [r.rule_id for r in results]
        assert "MISSING_REFERENCE_INFORMATION" not in rule_ids
        assert "CE_REFERENCE_INTEGRITY_001" not in rule_ids

    def test_structure_classifier_reference_headings(self):
        from journal_engine.classifier.structure import is_reference_heading, StructureClassifier
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        # Must reject metadata instructions containing "reference"
        assert not is_reference_heading("Reference style: < Harvard unless otherwise advised >", "Normal")
        assert not is_reference_heading("Reference: see chapter 4 for details.", "Normal")
        assert not is_reference_heading("Please include references according to the style guide.", "Normal")

        # Must accept genuine reference headings
        assert is_reference_heading("References", "Heading 1")
        assert is_reference_heading("Module 6 references", "Heading 2")
        assert is_reference_heading("Chapter 3 Reference List", "Heading 2")
        assert is_reference_heading("Works Cited", "Normal")

        # Document classification flow
        dom = DocumentDOM()
        paras = [
            ("Learning Material Template", "Title"),
            ("Reference style: < Harvard unless otherwise advised >", "Normal"),
            ("Module 6: Advanced Structural Methods", "Heading 1"),
            ("Put in-page component content into a single-cell table (as shown in the templates below) to make it clear which content relates to the component.", "Normal"),
            ("Module 6 references", "Heading 2"),
            ("Blazek, J 2015, Computational Fluid Dynamics: Principles and Applications, 3rd edn, Butterworth-Heinemann, Oxford.", "Normal"),
        ]
        for idx, (t, s) in enumerate(paras):
            dom.raw_paragraphs.append(Paragraph(
                id=f"p{idx}",
                text=t,
                style_name=s,
                docx_para_index=idx,
                runs=[Run(text=t)]
            ))
        StructureClassifier().classify(dom)

        # Paragraph 1 ('Reference style:...') must NOT be back matter
        ref_style_para = dom.raw_paragraphs[1]
        assert ref_style_para.source != "back"

        # Paragraph 3 (single-cell table...) must be body matter, NOT back matter references
        single_cell_para = dom.raw_paragraphs[3]
        assert single_cell_para.source == "body"
        assert single_cell_para.text not in [(p.text if hasattr(p, 'text') else str(p)) for p in dom.back_matter.references]

        # Paragraph 5 (Blazek...) must be in back matter references
        assert any("Blazek" in (p.text if hasattr(p, 'text') else str(p)) for p in dom.back_matter.references)

    def test_references_checker_harvard_unparenthesized_year(self):
        from journal_engine.checkers.references import ReferencesChecker
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        dom = DocumentDOM()
        # Genuine Harvard reference with unparenthesized year
        dom.back_matter.references = [
            Paragraph(
                id="p_ref1",
                text="Blazek, J 2015, Computational Fluid Dynamics: Principles and Applications, 3rd edn, Butterworth-Heinemann, Oxford.",
                runs=[Run(text="Blazek, J 2015, Computational Fluid Dynamics: Principles and Applications, 3rd edn, Butterworth-Heinemann, Oxford.")],
                style_name="Normal"
            )
        ]
        checker = ReferencesChecker()
        issues = checker.check(dom, {"referencing_style": "harvard"})
        # Should NOT be flagged as missing publication year
        missing_year_issues = [i for i in issues if i.rule_id == "MISSING_REFERENCE_INFORMATION"]
        assert len(missing_year_issues) == 0

    def test_references_checker_rejects_instructional_prose(self):
        from journal_engine.checkers.references import ReferencesChecker, is_plausible_reference_candidate
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        # Even if accidentally placed in references, instructional prose must not be flagged as missing reference info
        text = "Put in-page component content into a single-cell table (as shown in the templates below) to make it clear which content relates to the component."
        assert not is_plausible_reference_candidate(text)

        dom = DocumentDOM()
        dom.back_matter.references = [
            Paragraph(id="p_bad", text=text, runs=[Run(text=text)], style_name="Normal")
        ]
        checker = ReferencesChecker()
        issues = checker.check(dom, {"referencing_style": "harvard"})
        assert len([i for i in issues if i.rule_id == "MISSING_REFERENCE_INFORMATION"]) == 0


class TestUniSCPhase2SafetyAndQuality:
    """
    Phase 2 Regression Tests: Safety, Stability, Courseware False Positives, and Copy-Editing Rules.
    """

    def test_number_spelling_mlo_clo_part_step_level_exemptions(self):
        from journal_engine.checkers.style_conventions import StyleConventionsChecker
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        dom = DocumentDOM()
        dom.raw_paragraphs = [
            Paragraph(
                id="p1",
                text="Students must satisfy MLO 1 and MLO 2 before proceeding.",
                runs=[Run(text="Students must satisfy MLO 1 and MLO 2 before proceeding.")],
                style_name="Normal"
            ),
            Paragraph(
                id="p2",
                text="This task assesses CLO 3 and maps to Part 1 of the assessment brief.",
                runs=[Run(text="This task assesses CLO 3 and maps to Part 1 of the assessment brief.")],
                style_name="Normal"
            ),
            Paragraph(
                id="p3",
                text="Follow Step 3 to reach Level 4 and complete Stage 2.",
                runs=[Run(text="Follow Step 3 to reach Level 4 and complete Stage 2.")],
                style_name="Normal"
            ),
            Paragraph(
                id="p4",
                text="Refer to worked example WE-1 and Ch 4 for guidance.",
                runs=[Run(text="Refer to worked example WE-1 and Ch 4 for guidance.")],
                style_name="Normal"
            ),
            Paragraph(
                id="p5",
                text="Correct: 1 (B): each interior face carries one flux.",
                runs=[Run(text="Correct: 1 (B): each interior face carries one flux.")],
                style_name="Normal"
            ),
            Paragraph(
                id="p6",
                text="When the cell Peclet number exceeds 2, oscillations occur.",
                runs=[Run(text="When the cell Peclet number exceeds 2, oscillations occur.")],
                style_name="Normal"
            ),
            Paragraph(
                id="p7",
                text="There are 3 main principles in this topic.",
                runs=[Run(text="There are 3 main principles in this topic.")],
                style_name="Normal"
            )
        ]

        checker = StyleConventionsChecker()
        issues = checker.check(dom, {"numbers_1_9_spelled_out": True})
        number_issues = [i for i in issues if i.rule_id == "NUMBER_SPELLING_1_9"]

        # Only the generic number '3' in p7 should be flagged
        flagged_paras = [i.para_index for i in number_issues]
        assert len(number_issues) == 1
        assert number_issues[0].original == "3"
        assert number_issues[0].corrected == "three"

    def test_headings_checker_none_level_does_not_crash(self):
        from journal_engine.checkers.headings import HeadingsChecker
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        dom = DocumentDOM()
        p1 = Paragraph(id="h1", text="Section overview", runs=[Run(text="Section overview")], is_heading=True, heading_level=None, style_name="Normal")
        p2 = Paragraph(id="h2", text="Detailed analysis", runs=[Run(text="Detailed analysis")], is_heading=True, heading_level=None, style_name="Normal")
        dom.raw_paragraphs = [p1, p2]

        checker = HeadingsChecker()
        # Must not raise TypeError: '>' not supported between instances of 'NoneType' and 'int'
        issues = checker.check(dom, {"heading_case": "sentence_case"})
        assert isinstance(issues, list)

    def test_tables_figures_module_dotted_and_gap_detection(self):
        from journal_engine.checkers.tables_figures import TablesFiguresChecker
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        # 1. Valid sequential dotted numbering
        dom_valid = DocumentDOM()
        dom_valid.raw_paragraphs = [
            Paragraph(id="t1", text="Table 6.1: Transport equation parameters.", runs=[Run(text="Table 6.1: Transport equation parameters.")], style_name="Normal"),
            Paragraph(id="p_cite1", text="As detailed in Table 6.1 and Table 6.2.", runs=[Run(text="As detailed in Table 6.1 and Table 6.2.")], style_name="Normal"),
            Paragraph(id="t2", text="Table 6.2: Grid resolution results.", runs=[Run(text="Table 6.2: Grid resolution results.")], style_name="Normal"),
            Paragraph(id="f1", text="Figure 6.1: Control volume geometry.", runs=[Run(text="Figure 6.1: Control volume geometry.")], style_name="Normal"),
            Paragraph(id="p_cite2", text="Refer to Figure 6.1 for the mesh.", runs=[Run(text="Refer to Figure 6.1 for the mesh.")], style_name="Normal"),
            Paragraph(id="f2", text="Figure 6.2: Temperature profile.", runs=[Run(text="Figure 6.2: Temperature profile.")], style_name="Normal"),
            Paragraph(id="p_cite3", text="Figure 6.2 shows the converged field.", runs=[Run(text="Figure 6.2 shows the converged field.")], style_name="Normal"),
        ]
        checker = TablesFiguresChecker()
        issues_valid = checker.check(dom_valid, {})
        seq_issues_valid = [i for i in issues_valid if "_SEQUENCE" in i.rule_id]
        assert len(seq_issues_valid) == 0

        # 2. Sequence gap detection: Table 6.1 followed by Table 6.3
        dom_gap = DocumentDOM()
        dom_gap.raw_paragraphs = [
            Paragraph(id="t1", text="Table 6.1: Parameters.", runs=[Run(text="Table 6.1: Parameters.")], style_name="Normal"),
            Paragraph(id="t3", text="Table 6.3: Results.", runs=[Run(text="Table 6.3: Results.")], style_name="Normal"),
        ]
        issues_gap = checker.check(dom_gap, {})
        gap_issues = [i for i in issues_gap if i.rule_id == "TABLE_SEQUENCE"]
        assert len(gap_issues) == 1
        assert "expected 'Table 6.2'" in gap_issues[0].message

    def test_math_array_not_flagged_as_numeric_citation(self):
        from journal_engine.checkers.references import ReferencesChecker, parse_numeric_citations
        
        # Engineering array with assignment and units
        formula_text = "The calculated nodal temperature vector is T = [112, 96, 80, 64, 48] °C across the slab."
        cits = parse_numeric_citations(formula_text)
        assert len(cits) == 0, f"Engineering array falsely parsed as citation: {cits}"

        # Legitimate numeric citation must still be extracted
        prose_text = "Recent experimental investigations [1, 2, 3] demonstrate numerical stability."
        cits_legit = parse_numeric_citations(prose_text)
        assert len(cits_legit) == 1
        assert cits_legit[0]["keys"] == ["1", "2", "3"]

    def test_unisc_courseware_metadata_suppression(self):
        from journal_engine.metadata.validator import MetadataValidator
        from journal_engine.dom import FrontMatter

        fm = FrontMatter()
        meta_val = MetadataValidator()
        unisc_profile = {
            "publisher": "UniSC Risepoint",
            "document_type": "courseware",
            "require_abstract": False,
            "require_keywords": False,
            "require_affiliations": False
        }
        _, errors = meta_val.validate(fm, profile=unisc_profile)
        # MISSING_ABSTRACT and MISSING_KEYWORDS must NOT be present
        assert "MISSING_ABSTRACT" not in errors
        assert "MISSING_KEYWORDS" not in errors
        assert "MISSING_AFFILIATION" not in errors

    def test_unisc_week_to_module_rule(self, engine):
        # 1. Course structure should be flagged and converted
        res1 = _check(engine, "Three ideas from earlier weeks carry into this one.", "UNISC_EARLIER_WEEKS_TO_MODULES")
        assert any(r.corrected == "earlier modules" for r in res1)

        res2 = _check(engine, "The finite-element machinery of Weeks 1–3 already solves this.", "UNISC_WEEK_TO_MODULE_PLURAL")
        assert any(r.corrected == "Modules 1–3" for r in res2)

        res3 = _check(engine, "In Week 4, we examine convergence.", "UNISC_WEEK_TO_MODULE_SINGULAR")
        assert any(r.corrected == "Module 4" for r in res3)

        res4 = _check(engine, "See Week-3 weak form.", "UNISC_WEEK_TO_MODULE_SINGULAR")
        assert any("Module 3" in r.corrected for r in res4)

        # 2. Duration of time should NOT be converted
        results_time = _check(engine, "The simulation runs for 2 weeks at 10 hours a week.")
        ids_time = [r.rule_id for r in results_time]
        assert "UNISC_WEEK_TO_MODULE_SINGULAR" not in ids_time
        assert "UNISC_WEEK_TO_MODULE_PLURAL" not in ids_time
        assert "UNISC_EARLIER_WEEKS_TO_MODULES" not in ids_time

        # 3. Timetable references must NOT be converted to Module N
        res_tt1 = _check(engine, "You will submit Task 1 in Week 2.")
        assert "UNISC_WEEK_TO_MODULE_SINGULAR" not in [r.rule_id for r in res_tt1]

        res_tt2 = _check(engine, "Task 2 is due in Week 4.")
        assert "UNISC_WEEK_TO_MODULE_SINGULAR" not in [r.rule_id for r in res_tt2]

        res_tt3 = _check(engine, "Please attend the Week 2 live session.")
        assert "UNISC_WEEK_TO_MODULE_SINGULAR" not in [r.rule_id for r in res_tt3]

        res_tt4 = _check(engine, "Complete the quiz by Week 3.")
        assert "UNISC_WEEK_TO_MODULE_SINGULAR" not in [r.rule_id for r in res_tt4]

        res_tt5 = _check(engine, "Assignment 1 closes Week 3.")
        assert "UNISC_WEEK_TO_MODULE_SINGULAR" not in [r.rule_id for r in res_tt5]

        res_tt6 = _check(engine, "You should finish Task 1 during Week 2.")
        assert "UNISC_WEEK_TO_MODULE_SINGULAR" not in [r.rule_id for r in res_tt6]

        # 4. Curriculum headings should be auto-fixed
        res_hd1 = _check(engine, "Week 1: Introduction to Biology", "UNISC_WEEK_TO_MODULE_SINGULAR")
        assert any(r.corrected == "Module 1" for r in res_hd1)

        res_hd2 = _check(engine, "Week 2 – Research Methods", "UNISC_WEEK_TO_MODULE_SINGULAR")
        assert any(r.corrected == "Module 2" for r in res_hd2)

        # 5. Ambiguous running prose should be suggestion-only (not auto-fixed)
        res_amb = _check(engine, "He discussed Week 3 with the cohort.", "UNISC_WEEK_TO_MODULE_SINGULAR")
        assert all(r.status != "Auto-fixed" and r.corrected == "" for r in res_amb if r.rule_id == "UNISC_WEEK_TO_MODULE_SINGULAR")

        # Live run check for timetable and ambiguous preservation
        for tt_text in [
            "Submit Task 1 in Week 2.",
            "Assignment 1 closes Week 3.",
            "You should finish Task 1 during Week 2.",
            "He discussed Week 3 with the cohort."
        ]:
            para_tt = Paragraph(id="p_tt", text=tt_text, runs=[Run(text=tt_text)], style_name="Normal")
            engine.process_paragraph(para_tt, dry_run=False)
            assert para_tt.text == tt_text

    def test_bullet_list_terminal_period(self):
        from journal_engine.checkers.style_conventions import StyleConventionsChecker
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        dom = DocumentDOM()
        dom.raw_paragraphs = [
            # Complete sentence list item without period
            Paragraph(
                id="p1",
                text="Ensure you have completed all module learning materials before attempting the quiz",
                style_name="Normal",
                runs=[Run(text="Ensure you have completed all module learning materials before attempting the quiz")],
                is_list_item=True
            ),
            # Incomplete nominal phrase / fragment
            Paragraph(
                id="p2",
                text="Swimming with crocodiles",
                style_name="Normal",
                runs=[Run(text="Swimming with crocodiles")],
                is_list_item=True
            ),
            # Multiple-choice option
            Paragraph(
                id="p3",
                text="Option A: central differencing",
                style_name="Normal",
                runs=[Run(text="Option A: central differencing")],
                is_list_item=True
            ),
            # Already has full stop
            Paragraph(
                id="p4",
                text="Verify mesh convergence using the grid convergence index.",
                style_name="Normal",
                runs=[Run(text="Verify mesh convergence using the grid convergence index.")],
                is_list_item=True
            )
        ]

        checker = StyleConventionsChecker()
        issues = checker.check(dom, {"publisher": "UniSC Risepoint", "document_type": "courseware"})
        list_issues = [i for i in issues if i.rule_id == "LIST_ITEM_TERMINAL_PERIOD"]

        assert len(list_issues) == 1
        assert "Ensure you have completed" in list_issues[0].original
        assert list_issues[0].corrected.endswith(".")

    def test_acronym_first_use_author_query(self):
        from journal_engine.checkers.style_conventions import StyleConventionsChecker
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        dom = DocumentDOM()
        dom.raw_paragraphs = [
            Paragraph(
                id="p1",
                text="In this section, we compare FEM and FVM formulations.",
                style_name="Normal",
                runs=[Run(text="In this section, we compare FEM and FVM formulations.")],
            ),
            Paragraph(
                id="p2",
                text="Later, higher-order schemes like QUICK are discussed.",
                style_name="Normal",
                runs=[Run(text="Later, higher-order schemes like QUICK are discussed.")],
            ),
            Paragraph(
                id="p3",
                text="This is governed by Total Variation Diminishing (TVD) limiters.",
                style_name="Normal",
                runs=[Run(text="This is governed by Total Variation Diminishing (TVD) limiters.")],
            )
        ]

        checker = StyleConventionsChecker()
        issues = checker.check(dom, {"publisher": "UniSC Risepoint", "document_type": "courseware"})
        acronym_issues = [i for i in issues if i.rule_id == "ACRONYM_FIRST_USE"]
        flagged_acronyms = [i.original for i in acronym_issues]

        assert "FEM" in flagged_acronyms
        assert "FVM" in flagged_acronyms
        assert "QUICK" in flagged_acronyms
        # TVD was explicitly defined with 'Total Variation Diminishing (TVD)' so must NOT be flagged
        assert "TVD" not in flagged_acronyms

    def test_directional_reference_warning(self, engine):
        res = _check(engine, "The parameters are summarised in the table below.", "UNISC_DIRECTIONAL_REFERENCE")
        dir_issues = [r for r in res if r.rule_id == "UNISC_DIRECTIONAL_REFERENCE"]
        assert len(dir_issues) == 1

    def test_introductory_adverbial_comma_suggestion(self, engine):
        res = _check(engine, "In this module you will explore fluid dynamics.", "INTRODUCTORY_ADVERBIAL_COMMA_SUGGESTION")
        adv_issues = [r for r in res if r.rule_id == "INTRODUCTORY_ADVERBIAL_COMMA_SUGGESTION"]
        assert len(adv_issues) == 1
        assert adv_issues[0].severity == "Info"

    def test_acronym_scope_document_vs_module(self):
        from journal_engine.checkers.style_conventions import StyleConventionsChecker
        from journal_engine.dom import DocumentDOM, Paragraph, Run

        dom = DocumentDOM()
        dom.raw_paragraphs = [
            Paragraph(id="h1", text="Module 1: Introduction", runs=[Run(text="Module 1: Introduction")], is_heading=True, style_name="Heading 1"),
            Paragraph(id="p1", text="In this section we apply FEM methods.", runs=[Run(text="In this section we apply FEM methods.")], style_name="Normal"),
            Paragraph(id="h2", text="Module 2: Advanced Topics", runs=[Run(text="Module 2: Advanced Topics")], is_heading=True, style_name="Heading 1"),
            Paragraph(id="p2", text="In this module we apply FEM methods again.", runs=[Run(text="In this module we apply FEM methods again.")], style_name="Normal"),
        ]

        checker = StyleConventionsChecker()

        # 1. Document scope (conservative default): FEM flagged only once across whole document (no silent assumption of course-wide scope)
        issues_doc = checker.check(dom, {"publisher": "UniSC Risepoint", "document_type": "courseware", "acronym_scope": "document"})
        fem_doc = [i for i in issues_doc if i.rule_id == "ACRONYM_FIRST_USE" and i.original == "FEM"]
        assert len(fem_doc) == 1
        assert fem_doc[0].para_index == 1

        # 2. Module scope (configurable): FEM definition resets per module heading
        issues_mod = checker.check(dom, {"publisher": "UniSC Risepoint", "document_type": "courseware", "acronym_scope": "module"})
        fem_mod = [i for i in issues_mod if i.rule_id == "ACRONYM_FIRST_USE" and i.original == "FEM"]
        assert len(fem_mod) == 2
        assert fem_mod[0].para_index == 1
        assert fem_mod[1].para_index == 3

    def test_directional_reference_storyboard_table_configurable_exemption(self, engine):
        from journal_engine.dom import Paragraph, Run

        # 1. Default behavior: storyboard table cell IS flagged (exemption disabled until confirmed by UniSC)
        para_tbl = Paragraph(
            id="tbl1",
            text="Put in-page component content into a single-cell table (as shown in the table below).",
            runs=[Run(text="Put in-page component content into a single-cell table (as shown in the table below).")],
            source="table:0:r0c0",
            style_name="Normal"
        )
        engine.config_meta["exempt_storyboard_tables"] = False
        res_default = engine.process_paragraph(para_tbl, para_index=0, dry_run=True)
        assert any(r.rule_id == "UNISC_DIRECTIONAL_REFERENCE" for r in res_default)

        # 2. Configurable behavior: when exempt_storyboard_tables is True, storyboard table is exempted
        engine.config_meta["exempt_storyboard_tables"] = True
        try:
            res_exempt = engine.process_paragraph(para_tbl, para_index=0, dry_run=True)
            assert not any(r.rule_id == "UNISC_DIRECTIONAL_REFERENCE" for r in res_exempt)

            # Body paragraph remains warned even when exempt_storyboard_tables is True
            para_body = Paragraph(
                id="b1",
                text="The parameters are summarised in the table below.",
                runs=[Run(text="The parameters are summarised in the table below.")],
                source="body",
                style_name="Normal"
            )
            res_body = engine.process_paragraph(para_body, para_index=1, dry_run=True)
            assert any(r.rule_id == "UNISC_DIRECTIONAL_REFERENCE" for r in res_body)
        finally:
            engine.config_meta["exempt_storyboard_tables"] = False


class TestPointsNotMarks:
    def test_points_not_marks_verb_ignored(self, engine):
        """Verb usages like 'Module 6 marks a shift' or 'Week 3 marks the start' must not be flagged."""
        res1 = _check(engine, "Module 6 marks a deliberate shift in the course.")
        assert "POINTS_NOT_MARKS" not in [r.rule_id for r in res1]

        res2 = _check(engine, "Week 3 marks the beginning of the assignment.")
        assert "POINTS_NOT_MARKS" not in [r.rule_id for r in res2]

    def test_points_not_marks_assessment_score(self, engine):
        """Legitimate assessment/task brief marks must be flagged (UniSC §1)."""
        r1 = _check(engine, "This task is worth 10 marks.", "POINTS_NOT_MARKS")
        assert any(res.original == "10 marks" for res in r1 if res.rule_id == "POINTS_NOT_MARKS")

        r2 = _check(engine, "The final quiz is worth 25 marks.", "POINTS_NOT_MARKS")
        assert any(res.original == "25 marks" for res in r2 if res.rule_id == "POINTS_NOT_MARKS")





