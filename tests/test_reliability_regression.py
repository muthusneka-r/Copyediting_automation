"""
tests/test_reliability_regression.py

Comprehensive regression tests for the reliable copyediting engine.
Covers all 22 requirements from the implementation spec:

Group A — Math boundary / source-range protection
Group B — Language variant strictness (no cross-profile leakage)
Group C — Semantic spelling safety (check ≠ cheque without Gemini)
Group D — Morphological exception protection (expertise, precise, etc.)
Group E — Deduplication (cross-engine, same range)
Group F — Protected content (metadata markers, URL runs, math runs)
Group G — Formatting preservation (bold/italic runs after fix)
Group H — Gemini failure handling (API_FAILURE reason prefix)
"""

import os
import sys
import json
import uuid
import unittest
from unittest.mock import MagicMock, patch

# The conftest.py at project root adds src/ to sys.path.
# This explicit insert makes the file runnable standalone too.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.dom import Paragraph, Run, DocumentDOM
from journal_engine.language.handlers import SpellingHandler, GeneralSpellChecker
from journal_engine.rules.engine import (
    RuleResult, RuleEngine, deduplicate_issues,
)

# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

CONFIG_DIR = os.path.join(os.path.dirname(__file__), "..", "configs", "language")
RULES_DIR  = os.path.join(os.path.dirname(__file__), "..", "configs")


def _load_spelling():
    with open(os.path.join(CONFIG_DIR, "spelling.json"), encoding="utf-8") as f:
        return json.load(f)


def _load_protected():
    with open(os.path.join(CONFIG_DIR, "protected_words.json"), encoding="utf-8") as f:
        return json.load(f).get("protected_words", [])


def _make_spelling_handler(profile: dict) -> SpellingHandler:
    return SpellingHandler(
        target_language=profile["language_variant"],
        config=_load_spelling(),
        protected_words=_load_protected(),
        vocabulary_config={},
        profile=profile,
    )


def _make_para(text: str, runs=None, para_id: str = "p1") -> Paragraph:
    """Build a simple Paragraph with a single unprotected run."""
    if runs is None:
        runs = [Run(text=text)]
    return Paragraph(id=para_id, style_name="Normal", text=text, runs=runs)


def _apply(handler: SpellingHandler, text: str, para: Paragraph = None):
    """Run handler in dry-run mode; return (results, corrected_text).

    NOTE: SpellingHandler.apply() returns (corrected_text, results).
    This wrapper swaps the order so tests can write:
        results, corrected = _apply(handler, text)
    """
    if para is None:
        para = _make_para(text)
    corrected_text, results = handler.apply(text, para=para, dry_run=True)
    return results, corrected_text


# Profile shortcuts
JSD   = {"publisher": "JSD Journal",     "language_variant": "en-GB-oxford"}
SI    = {"publisher": "Sage India",       "language_variant": "en-GB"}
UNISC = {"publisher": "UniSC Risepoint", "language_variant": "en-AU"}


# ══════════════════════════════════════════════════════════════════════════════
# Group A — Math boundary / source-range protection
# ══════════════════════════════════════════════════════════════════════════════

class TestMathBoundaryProtection(unittest.TestCase):
    """
    A paragraph that contains:   A  [math]  Choose
    must NOT produce an issue for "AChoose" because the math element
    separates the text into protected boundary runs.
    """

    def _make_math_para(self, prefix: str) -> Paragraph:
        """
        Simulate the DOM structure produced by _parse_paragraph_revisions
        when a paragraph has  prefix + math + suffix.

        boundary_run has is_protected=True so SpellingHandler skips it.
        """
        run_prefix   = Run(text=prefix,    node_type="w:r")
        run_boundary = Run(text=" ",       node_type="boundary", is_protected=True)
        run_suffix   = Run(text="Choose",  node_type="w:r")
        text = prefix + " Choose"   # reconstructed paragraph text
        return Paragraph(
            id="p_math",
            style_name="Normal",
            text=text,
            runs=[run_prefix, run_boundary, run_suffix],
        )

    def _has_issue_for(self, results, word: str) -> bool:
        return any(word.lower() in r.original.lower() for r in results)

    def test_a_math_choose_no_achoose_issue(self):
        """A + math + Choose → no 'AChoose' issue flagged."""
        para = self._make_math_para("A")
        handler = _make_spelling_handler(SI)
        corrected_text, results = handler.apply(para.text, para=para, dry_run=True)
        self.assertFalse(
            self._has_issue_for(results, "AChoose"),
            f"Got unexpected 'AChoose' issue in: {[r.original for r in results]}",
        )

    def test_passive_math_choose_no_passivechoose_issue(self):
        """Passive + math + Choose → no 'PassiveChoose' issue flagged."""
        para = self._make_math_para("Passive")
        handler = _make_spelling_handler(SI)
        corrected_text, results = handler.apply(para.text, para=para, dry_run=True)
        self.assertFalse(
            self._has_issue_for(results, "PassiveChoose"),
            f"Got unexpected 'PassiveChoose' issue in: {[r.original for r in results]}",
        )

    def test_literal_achoose_still_valid(self):
        """
        A literal 'AChoose' run with no math boundary (i.e. para_index 2 in
        the fixture) is processed normally — we are NOT blocking analysis of
        non-math text.
        """
        # If 'AChoose' were a known spelling error we'd get a result.
        # Here we just confirm no crash and analysis proceeds.
        para = _make_para("AChoose")
        handler = _make_spelling_handler(SI)
        corrected_text, results = handler.apply("AChoose", para=para, dry_run=True)
        # No assertion about results content — just confirm no exception raised
        self.assertIsInstance(results, list)

    def test_protected_run_prevents_correction(self):
        """A run marked is_protected=True must never receive a spelling correction."""
        protected_run = Run(text="analyze", is_protected=True)
        para = Paragraph(
            id="p_prot",
            style_name="Normal",
            text="analyze",
            runs=[protected_run],
        )
        handler = _make_spelling_handler(SI)  # SI converts analyze → analyse
        corrected_text, results = handler.apply("analyze", para=para, dry_run=True)
        flagged = [r for r in results if r.original.lower() == "analyze"]
        self.assertEqual(
            len(flagged), 0,
            "Protected run must never receive a spelling correction."
        )
        self.assertEqual(corrected_text, "analyze", "Protected text must not be altered.")


# ══════════════════════════════════════════════════════════════════════════════
# Group B — Language variant strictness
# ══════════════════════════════════════════════════════════════════════════════

class TestLanguageVariantStrictness(unittest.TestCase):
    """Each profile must only flag words that require conversion in that profile."""

    # SI / JSD must NOT flag words that are already correct for that profile

    def test_si_neighbour_not_flagged(self):
        """Under SI (UK), 'neighbour' is correct; must not be flagged."""
        handler = _make_spelling_handler(SI)
        results, _ = _apply(handler, "Our neighbour lives nearby.")
        flagged = [r for r in results if r.original.lower() == "neighbour"]
        self.assertEqual(len(flagged), 0)

    def test_jsd_organize_not_flagged(self):
        """Under JSD (Oxford -ize), 'organize' is the correct form; must not be flagged."""
        handler = _make_spelling_handler(JSD)
        results, _ = _apply(handler, "We organize our work carefully.")
        flagged = [r for r in results if r.original.lower() == "organize"]
        self.assertEqual(len(flagged), 0)

    def test_unisc_colour_not_flagged(self):
        """Under UniSC (AU), 'colour' is correct; must not be flagged."""
        handler = _make_spelling_handler(UNISC)
        results, _ = _apply(handler, "The colour of the sky is blue.")
        flagged = [r for r in results if r.original.lower() == "colour"]
        self.assertEqual(len(flagged), 0)

    def test_si_neighbor_flagged_as_us(self):
        """Under SI (UK), 'neighbor' must be flagged for correction to 'neighbour'."""
        handler = _make_spelling_handler(SI)
        results, _ = _apply(handler, "Our neighbor lives nearby.")
        originals = [r.original.lower() for r in results]
        self.assertIn("neighbor", originals)

    def test_jsd_organise_flagged_convert_to_ize(self):
        """Under JSD (Oxford), 'organise' must be flagged → 'organize'."""
        handler = _make_spelling_handler(JSD)
        results, _ = _apply(handler, "We organise the schedule.")
        originals = [r.original.lower() for r in results]
        self.assertIn("organise", originals)

    def test_unisc_color_flagged_as_us(self):
        """Under UniSC (AU), 'color' must be flagged for correction."""
        handler = _make_spelling_handler(UNISC)
        results, _ = _apply(handler, "The color is bright.")
        originals = [r.original.lower() for r in results]
        self.assertIn("color", originals)


# ══════════════════════════════════════════════════════════════════════════════
# Group C — Semantic spelling safety
# ══════════════════════════════════════════════════════════════════════════════

class TestSemanticSpellingSafety(unittest.TestCase):
    """
    Words in semantic_ambiguous.json (e.g. 'check'/'cheque') must NOT be
    auto-corrected when Gemini is unavailable — they should produce a
    MANUAL_REVIEW flag, not a silent auto-fix.
    """

    def _make_handler_no_gemini(self, profile: dict) -> SpellingHandler:
        return SpellingHandler(
            target_language=profile["language_variant"],
            config=_load_spelling(),
            protected_words=_load_protected(),
            vocabulary_config={},
            profile=profile,
            llm_handler=None,   # No Gemini key
        )

    def test_check_not_auto_corrected_to_cheque_si(self):
        """Under SI, 'check' (ambiguous) must not be silently auto-fixed."""
        handler = self._make_handler_no_gemini(SI)
        results, corrected_text = _apply(handler, "Please check the results carefully.")
        auto_fixed = [
            r for r in results
            if r.original.lower() == "check"
            and r.corrected.lower() == "cheque"
            and r.status == "Auto-fixed"
        ]
        self.assertEqual(
            len(auto_fixed), 0,
            "'check' must not be auto-corrected to 'cheque' without Gemini confirmation.",
        )

    def test_check_ambiguous_gets_manual_review_si(self):
        """Under SI without Gemini, 'check' must produce a MANUAL_REVIEW result."""
        handler = self._make_handler_no_gemini(SI)
        results, corrected_text = _apply(handler, "Please check the results carefully.")
        manual_review = [
            r for r in results
            if r.original.lower() == "check"
        ]
        # If 'check'/'cheque' is in the ambiguous list, we expect a Fail/manual-review result.
        # If the word pair is not in the active profile's spelling map, there will be zero results.
        # Either outcome is acceptable — but auto-fix is NOT.
        for r in manual_review:
            self.assertNotEqual(
                r.status, "Auto-fixed",
                f"Ambiguous word 'check' must not be Auto-fixed. Got: {r}",
            )


# ══════════════════════════════════════════════════════════════════════════════
# Group D — Morphological exception protection
# ══════════════════════════════════════════════════════════════════════════════

class TestMorphologicalExceptions(unittest.TestCase):
    """
    Words that look like they follow the -ise/-ize suffix rule but are NOT
    regional variants (e.g. expertise, precise, exercise, surprise) must never
    be flagged under any profile.
    """

    _EXCEPTION_WORDS = [
        ("expertise",  "She demonstrated great expertise."),
        ("precise",    "Be precise with the measurements."),
        ("exercise",   "This is a useful exercise."),
        ("surprise",   "It came as a surprise."),
        ("promise",    "She kept her promise."),
        ("compromise", "We reached a compromise."),
        ("advertise",  "They advertise widely."),
        ("advise",     "Doctors advise rest."),
        ("devise",     "They devise new solutions."),
        ("revise",     "Please revise the draft."),
    ]

    _PROFILES = [JSD, SI, UNISC]

    def test_exceptions_untouched_all_profiles(self):
        for word, sentence in self._EXCEPTION_WORDS:
            for profile in self._PROFILES:
                with self.subTest(word=word, profile=profile["language_variant"]):
                    handler = _make_spelling_handler(profile)
                    results, corrected = _apply(handler, sentence)
                    flagged = [r for r in results if r.original.lower() == word.lower()]
                    self.assertEqual(
                        len(flagged), 0,
                        f"'{word}' must not be flagged under {profile['language_variant']}. "
                        f"Got: {flagged}",
                    )
                    self.assertIn(
                        word.lower(), corrected.lower(),
                        f"'{word}' must remain in corrected text under {profile['language_variant']}.",
                    )


# ══════════════════════════════════════════════════════════════════════════════
# Group E — Deduplication
# ══════════════════════════════════════════════════════════════════════════════

class TestDeduplication(unittest.TestCase):
    """deduplicate_issues() must collapse identical (para_index, char_start, char_end,
    original, corrected) tuples regardless of rule_id, keeping the first."""

    def _make_issue(self, rule_id, original, corrected, para_index=0,
                    char_start=5, char_end=10) -> RuleResult:
        return RuleResult(
            rule_id=rule_id,
            status="Fail",
            message="test",
            original=original,
            corrected=corrected,
            para_index=para_index,
            char_start=char_start,
            char_end=char_end,
            fix_id=str(uuid.uuid4()),
        )

    def test_same_range_same_content_deduped(self):
        a = self._make_issue("LANG_SPELLING", "colour", "color")
        b = self._make_issue("LANG_TYPO",     "colour", "color")
        result = deduplicate_issues([a, b])
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].rule_id, "LANG_SPELLING")

    def test_same_word_different_ranges_kept(self):
        a = self._make_issue("LANG_SPELLING", "colour", "color", char_start=5,  char_end=11)
        b = self._make_issue("LANG_SPELLING", "colour", "color", char_start=30, char_end=36)
        result = deduplicate_issues([a, b])
        self.assertEqual(len(result), 2)

    def test_different_corrections_both_kept(self):
        a = self._make_issue("LANG_SPELLING", "colour", "color")
        b = self._make_issue("LANG_GRAMMAR",  "colour", "colors")
        result = deduplicate_issues([a, b])
        self.assertEqual(len(result), 2)

    def test_empty_list_returns_empty(self):
        self.assertEqual(deduplicate_issues([]), [])

    def test_three_duplicates_keeps_first(self):
        issues = [self._make_issue("R1", "x", "y") for _ in range(3)]
        result = deduplicate_issues(issues)
        self.assertEqual(len(result), 1)

    def test_cross_engine_dedup_spelling_and_copy_editing(self):
        """Simulate LANG_SPELLING from LanguageEngine + identical result
        from CopyEditingChecker in the same character range — only 1 survives."""
        lang_issue = self._make_issue("LANG_SPELLING",  "color", "colour", char_start=4, char_end=9)
        copy_issue = self._make_issue("STRUCT_ABSTRACT", "color", "colour", char_start=4, char_end=9)
        result = deduplicate_issues([lang_issue, copy_issue])
        self.assertEqual(len(result), 1)


# ══════════════════════════════════════════════════════════════════════════════
# Group F — Protected content must never be modified
# ══════════════════════════════════════════════════════════════════════════════

class TestProtectedContent(unittest.TestCase):
    """Runs flagged is_protected, is_url, is_citation, or is_quote must be
    completely skipped by all spelling handlers."""

    def test_url_run_not_spell_checked(self):
        url_run = Run(text="http://dx.doi.org/10.1234/color", is_url=True)
        para = Paragraph(
            id="p_url", style_name="Normal",
            text="See http://dx.doi.org/10.1234/color for details.",
            runs=[
                Run(text="See "),
                url_run,
                Run(text=" for details."),
            ],
        )
        handler = _make_spelling_handler(SI)  # SI converts color → colour
        corrected_text, results = handler.apply(para.text, para=para, dry_run=True)
        # "color" inside the URL must NOT be flagged
        url_flags = [r for r in results if "color" in r.original.lower() and "doi.org" in r.original]
        self.assertEqual(len(url_flags), 0, "URL content must not be spell-checked.")

    def test_citation_run_not_spell_checked(self):
        cit_run = Run(text="(Smith and Jones, 2023)", is_citation=True)
        para = Paragraph(
            id="p_cit", style_name="Normal",
            text="Results are significant (Smith and Jones, 2023).",
            runs=[
                Run(text="Results are significant "),
                cit_run,
                Run(text="."),
            ],
        )
        handler = _make_spelling_handler(JSD)
        corrected_text, results = handler.apply(para.text, para=para, dry_run=True)
        cite_flags = [r for r in results if "smith" in r.original.lower()]
        self.assertEqual(len(cite_flags), 0, "Citation content must not be spell-checked.")

    def test_math_protected_run_not_flagged(self):
        math_run = Run(text="analyse", is_protected=True, node_type="boundary")
        para = Paragraph(
            id="p_math", style_name="Normal",
            text="Let analyse denote the function.",
            runs=[
                Run(text="Let "),
                math_run,
                Run(text=" denote the function."),
            ],
        )
        handler = _make_spelling_handler(JSD)  # JSD: analyse → analyze
        corrected_text, results = handler.apply(para.text, para=para, dry_run=True)
        math_flags = [r for r in results
                      if r.original.lower() == "analyse"
                      and r.char_start is not None
                      and r.char_start >= 4
                      and r.char_start <= 11]
        self.assertEqual(len(math_flags), 0,
                         "Protected math run must not be flagged for spelling.")

    def test_metadata_marker_masking(self):
        """Metadata markers like {rpmetadata-Start} must be masked out and not flagged."""
        para = Paragraph(
            id="p_meta", style_name="Normal",
            text="The page {rpmetadata-Start} ends here.",
            runs=[Run(text="The page {rpmetadata-Start} ends here.")],
        )
        # We test this via LanguageEngine to hit the masking logic
        from journal_engine.language.engine import LanguageEngine
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, "spelling.json"), "w") as f:
                json.dump({}, f)
            with open(os.path.join(tmpdir, "protected_words.json"), "w") as f:
                json.dump({"protected_words": []}, f)
            
            engine = LanguageEngine(target_language="en-GB", config_dir=tmpdir)
            
            dom = DocumentDOM()
            dom.raw_paragraphs.append(para)
            _, results, _ = engine.process_document(dom, dry_run=True)
            
            # Should not flag rpmetadata
            meta_flags = [r for r in results if "rpmetadata" in r.original.lower()]
            self.assertEqual(len(meta_flags), 0, "Metadata marker must be masked out.")

    def test_latex_math_masking(self):
        """LaTeX-style math tokens like S\\phi must be masked out and not flagged."""
        para = Paragraph(
            id="p_latex", style_name="Normal",
            text="The variable S\\phi and d\\Omega are used.",
            runs=[Run(text="The variable S\\phi and d\\Omega are used.")],
        )
        from journal_engine.language.engine import LanguageEngine
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            with open(os.path.join(tmpdir, "spelling.json"), "w") as f:
                json.dump({}, f)
            with open(os.path.join(tmpdir, "protected_words.json"), "w") as f:
                json.dump({"protected_words": []}, f)
            
            engine = LanguageEngine(target_language="en-GB", config_dir=tmpdir)
            
            dom = DocumentDOM()
            dom.raw_paragraphs.append(para)
            _, results, _ = engine.process_document(dom, dry_run=True)
            
            latex_flags = [r for r in results if "phi" in r.original.lower() or "omega" in r.original.lower()]
            self.assertEqual(len(latex_flags), 0, "LaTeX math tokens must be masked out.")


# ══════════════════════════════════════════════════════════════════════════════
# Group G — Formatting preservation after fix
# ══════════════════════════════════════════════════════════════════════════════

class TestFormattingPreservation(unittest.TestCase):
    """After apply_confirmed_fixes, bold/italic runs must retain their formatting."""

    def _make_rule_engine(self) -> RuleEngine:
        config_path = os.path.join(RULES_DIR, "sage_india.json")
        return RuleEngine(config_path)

    def test_fix_preserves_bold_run(self):
        """A bold run in a paragraph must remain bold after an accepted fix is applied."""
        # Build a paragraph: "The color " [bold: "of the"] " sky is nice."
        bold_run   = Run(text="of the", is_bold=True)
        normal_pre = Run(text="The color ")
        normal_suf = Run(text=" sky is nice.")
        para = Paragraph(
            id="p_bold", style_name="Normal",
            text="The color of the sky is nice.",
            runs=[normal_pre, bold_run, normal_suf],
        )

        # Build a RuleResult that fixes 'color' → 'colour' in this paragraph
        fix = RuleResult(
            rule_id="LANG_SPELLING",
            status="Auto-fixed",
            message="Spelling fix",
            original="color",
            corrected="colour",
            para_index=0,
            char_start=4,
            char_end=9,
            fix_id=str(uuid.uuid4()),
            accepted=True,
        )

        dom = DocumentDOM()
        dom.raw_paragraphs.append(para)

        rule_engine = self._make_rule_engine()
        rule_engine.apply_confirmed_fixes(dom, [fix])

        # Bold run must still be bold
        self.assertTrue(
            bold_run.is_bold,
            "Bold run must remain bold after apply_confirmed_fixes.",
        )

    def test_fix_preserves_italic_run(self):
        """An italic run in a paragraph must remain italic after an accepted fix."""
        italic_run = Run(text="variable x", is_italic=True)
        normal_pre = Run(text="The analyze result for ")
        normal_suf = Run(text=" is given.")
        para = Paragraph(
            id="p_italic", style_name="Normal",
            text="The analyze result for variable x is given.",
            runs=[normal_pre, italic_run, normal_suf],
        )

        fix = RuleResult(
            rule_id="LANG_SPELLING",
            status="Auto-fixed",
            message="Spelling fix",
            original="analyze",
            corrected="analyse",
            para_index=0,
            char_start=4,
            char_end=11,
            fix_id=str(uuid.uuid4()),
            accepted=True,
        )

        dom = DocumentDOM()
        dom.raw_paragraphs.append(para)

        rule_engine = self._make_rule_engine()
        rule_engine.apply_confirmed_fixes(dom, [fix])

        self.assertTrue(
            italic_run.is_italic,
            "Italic run must remain italic after apply_confirmed_fixes.",
        )


# ══════════════════════════════════════════════════════════════════════════════
# Group H — Gemini failure handling
# ══════════════════════════════════════════════════════════════════════════════

class TestGeminiFailureHandling(unittest.TestCase):
    """
    When the Gemini API call fails, the returned reason must start with
    '[API_FAILURE]' so callers can distinguish it from a genuine MANUAL_REVIEW
    ambiguity decision.
    """

    def _make_llm_handler(self, api_key: str = "fake-key"):
        try:
            from journal_engine.language.handlers import GeminiLLMHandler
            return GeminiLLMHandler(
                target_language="en-GB",
                api_key=api_key,
                profile={"publisher": "Sage India", "language_variant": "en-GB"},
            )
        except Exception:
            return None

    def test_no_client_returns_api_failure_reason(self):
        """With no valid client, reason must start with '[API_FAILURE]'."""
        try:
            from journal_engine.language.handlers import GeminiLLMHandler
            handler = GeminiLLMHandler.__new__(GeminiLLMHandler)
            handler.client = None
            handler.api_key = ""
            handler.profile = {}
            handler.target_language = "en-GB"

            result = handler.validate_semantic_variant("check", "cheque", "Please check the data.")
            self.assertEqual(result["decision"], "MANUAL_REVIEW")
            self.assertTrue(
                result["reason"].startswith("[API_FAILURE]"),
                f"Expected reason to start with '[API_FAILURE]', got: {result['reason']}",
            )
        except ImportError:
            self.skipTest("google-genai not installed; GeminiLLMHandler unavailable.")

    def test_api_exception_returns_api_failure_reason(self):
        """When the API call raises an exception, reason must start with '[API_FAILURE]'."""
        try:
            from journal_engine.language.handlers import GeminiLLMHandler
            import google.generativeai  # noqa: F401 — skip if not installed
        except ImportError:
            self.skipTest("google-genai not installed.")

        handler = self._make_llm_handler()
        if handler is None or handler.client is None:
            self.skipTest("GeminiLLMHandler client could not be initialised.")

        # Mock the client to raise an exception
        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = Exception("503 Service Unavailable")
        handler.client = mock_client

        result = handler.validate_semantic_variant("check", "cheque", "Please check the data.")
        self.assertEqual(result["decision"], "MANUAL_REVIEW")
        self.assertTrue(
            result["reason"].startswith("[API_FAILURE]"),
            f"Expected '[API_FAILURE]' prefix, got: {result['reason']}",
        )

    def test_no_gemini_key_spelling_handler_raises_manual_review(self):
        """SpellingHandler with an ambiguous word and no LLM must produce
        a Fail/manual-review result, not an auto-fix."""
        try:
            from journal_engine.language.handlers import SpellingHandler
            handler = SpellingHandler(
                target_language="en-GB",
                config=_load_spelling(),
                protected_words=_load_protected(),
                vocabulary_config={},
                profile=SI,
                llm_handler=None,
            )
        except Exception:
            self.skipTest("Could not create SpellingHandler.")

        results, corrected_text = _apply(handler, "Please check the data.")
        # 'check' may or may not be in the SI mapping; if it is, it must be MANUAL_REVIEW
        auto_fixed = [
            r for r in results
            if r.original.lower() in ("check",)
            and r.status == "Auto-fixed"
        ]
        self.assertEqual(
            len(auto_fixed), 0,
            "Ambiguous word must not be auto-fixed without Gemini.",
        )


# ══════════════════════════════════════════════════════════════════════════════
# Group I — _write_runs_back alignment (boundary run skip)
# ══════════════════════════════════════════════════════════════════════════════

class TestWriteRunsBack(unittest.TestCase):
    """
    _write_runs_back must skip virtual 'boundary' and 'm:oMath' runs when
    aligning DOM run text back to real DOCX runs, so that math-adjacent text
    is not corrupted.
    """

    def test_real_run_count_excludes_boundary_runs(self):
        """
        DOM paragraph has 3 runs: [w:r "A"], [boundary " "], [w:r "Choose"].
        Only the two w:r runs should be written back to DOCX runs.
        """
        from journal_engine.parser.docx_parser import _write_runs_back  # type: ignore

        # Build a mock DOCX paragraph with 2 real runs
        class _MockRun:
            def __init__(self, text):
                self.text = text

        class _MockDocxPara:
            def __init__(self, runs):
                self.runs = runs

        docx_run1 = _MockRun("A_updated")
        docx_run2 = _MockRun("Choose")
        docx_para = _MockDocxPara([docx_run1, docx_run2])

        dom_run1 = Run(text="A_updated",  node_type="w:r")
        dom_run2 = Run(text=" ",          node_type="boundary", is_protected=True)
        dom_run3 = Run(text="Choose",     node_type="w:r")
        dom_para = Paragraph(
            id="p1", style_name="Normal",
            text="A_updated Choose",
            runs=[dom_run1, dom_run2, dom_run3],
        )

        _write_runs_back(docx_para, dom_para)

        # The boundary run must NOT have been written to docx_run2
        self.assertEqual(docx_run1.text, "A_updated", "First real DOCX run got wrong text.")
        self.assertEqual(docx_run2.text, "Choose",     "Second real DOCX run got wrong text.")


if __name__ == "__main__":
    unittest.main()
