"""
tests/test_unisc_rules.py

Unit tests for the UniSC/Risepoint copy-editing rule set.
Validates that each new rule in configs/unisc_risepoint.json fires
correctly and produces the expected corrections.
"""
import os
import sys
import pytest

# Make sure the src package is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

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
    def test_figure_period_removed(self, engine):
        _check(engine, "See Figure 6.2. for the diagram.", "FIGURE_NO_PERIOD")

    def test_table_period_removed(self, engine):
        _check(engine, "Refer to Table 3. below.", "FIGURE_NO_PERIOD")

    def test_no_period_ok(self, engine):
        results = _check(engine, "See Figure 6.2 for the diagram.")
        ids = [r.rule_id for r in results]
        assert "FIGURE_NO_PERIOD" not in ids


class TestDecimalLeadingZero:
    def test_missing_leading_zero(self, engine):
        _check(engine, "The value is .5 of the total.", "DECIMAL_LEADING_ZERO")

    def test_with_leading_zero_ok(self, engine):
        results = _check(engine, "The value is 0.5 of the total.")
        ids = [r.rule_id for r in results]
        assert "DECIMAL_LEADING_ZERO" not in ids


class TestHyphenAdverbLy:
    def test_ly_adverb_hyphen_removed(self, engine):
        _check(engine, "This is a highly-regarded approach.", "HYPHEN_ADVERB_LY")

    def test_widely_accepted(self, engine):
        _check(engine, "This is a widely-accepted standard.", "HYPHEN_ADVERB_LY")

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
        _check(engine, "The data is collected from experiments.", "DATA_PLURAL")

    def test_data_was(self, engine):
        _check(engine, "The data was analysed.", "DATA_PLURAL_PAST")

    def test_data_are_ok(self, engine):
        results = _check(engine, "The data are collected from experiments.")
        ids = [r.rule_id for r in results]
        assert "DATA_PLURAL" not in ids


# ─── Punctuation ─────────────────────────────────────────────────────────────

class TestEgIeComma:
    def test_eg_no_comma(self, engine):
        _check(engine, "Use a tool e.g. a hammer.", "EG_IE_COMMA")

    def test_ie_no_comma(self, engine):
        _check(engine, "The method i.e. the best one.", "EG_IE_COMMA")

    def test_eg_with_comma_ok(self, engine):
        results = _check(engine, "Use a tool e.g., a hammer.")
        ids = [r.rule_id for r in results]
        assert "EG_IE_COMMA" not in ids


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


class TestContractionPeriods:
    def test_dr_period(self, engine):
        _check(engine, "Reviewed by Dr. Smith.", "CONTRACTION_PERIODS")

    def test_mr_period(self, engine):
        _check(engine, "Mr. Jones attended.", "CONTRACTION_PERIODS")

    def test_no_period_ok(self, engine):
        results = _check(engine, "Reviewed by Dr Smith.")
        ids = [r.rule_id for r in results]
        assert "CONTRACTION_PERIODS" not in ids


class TestSerialCommaUniSC:
    def test_oxford_comma_flagged(self, engine):
        """UniSC omits serial comma — three-item list with Oxford comma should be flagged."""
        _check(
            engine,
            "We studied physics, chemistry, and biology.",
            "SERIAL_COMMA_UNISC"
        )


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
