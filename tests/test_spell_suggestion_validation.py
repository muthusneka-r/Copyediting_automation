"""
tests/test_spell_suggestion_validation.py

Regression tests for profile-authoritative spell suggestion validation.

Architecture under test
-----------------------
Tier 1  SpellingHandler  — Regional variant corrections driven exclusively by
        the explicit source->target mappings in spelling.json that correspond to
        the active profile's language_variant.  No suffix synthesis.

Tier 2  GeneralSpellChecker — Genuine typo detection via pyspellchecker.
        A suggestion is only surfaced when the candidate is a confirmed known
        word in pyspellchecker's frequency dictionary.  No frequency threshold.

Tier 3  protected_words.json — Words that must never be touched by any handler.

Test groups
-----------
1. JSD profile  (British English + Oxford -ize convention)
2. SI  profile  (British English / SI rules, -ise convention)
3. UniSC profile (Australian English / Macquarie, -ise convention)
4. GeneralSpellChecker -- genuine typos / no false suggestions
5. Profile switching -- no mapping leakage between profiles
6. Protected vocabulary -- always untouched
"""

import os
import sys
import json
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.dom import Paragraph, Run
from journal_engine.language.handlers import SpellingHandler, GeneralSpellChecker

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

CONFIG_DIR = os.path.join(os.path.dirname(__file__), "..", "configs", "language")


def _load_spelling_config():
    with open(os.path.join(CONFIG_DIR, "spelling.json"), "r", encoding="utf-8") as f:
        return json.load(f)


def _load_protected_words():
    with open(os.path.join(CONFIG_DIR, "protected_words.json"), "r", encoding="utf-8") as f:
        return json.load(f).get("protected_words", [])


def _make_handler(profile: dict) -> SpellingHandler:
    return SpellingHandler(
        target_language=profile["language_variant"],
        config=_load_spelling_config(),
        protected_words=_load_protected_words(),
        vocabulary_config={},
        profile=profile,
    )


def _apply(handler: SpellingHandler, text: str):
    """Run handler in dry-run mode; return (results, corrected_text)."""
    para = Paragraph(id="p1", style_name="Normal", text=text, runs=[Run(text=text)])
    corrected, results = handler.apply(text, para=para, dry_run=True)
    return results, corrected


# Profile constants
JSD_PROFILE   = {"publisher": "JSD Journal",       "language_variant": "en-GB-oxford"}
SI_PROFILE    = {"publisher": "Sage India",         "language_variant": "en-GB"}
UNISC_PROFILE = {"publisher": "UniSC Risepoint",   "language_variant": "en-AU"}


# ===========================================================================
# 1. JSD Profile: British English + Oxford -ize convention
#    Internally uses the uk_to_us mapping section (which converts -ise -> -ize
#    as required by Oxford convention).
# ===========================================================================

class TestJSDProfile(unittest.TestCase):

    def setUp(self):
        self.handler = _make_handler(JSD_PROFILE)

    # -- Mapped words: must be corrected -------------------------------------

    def test_organise_corrected_to_organize(self):
        results, _ = _apply(self.handler, "We should organise the meeting.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("organise", originals)
        self.assertIn("organize", corrected_vals)

    def test_analyse_corrected_to_analyze(self):
        results, _ = _apply(self.handler, "Please analyse the data carefully.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("analyse", originals)
        self.assertIn("analyze", corrected_vals)

    def test_recognise_corrected_to_recognize(self):
        results, _ = _apply(self.handler, "We recognise the importance.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("recognise", originals)
        self.assertIn("recognize", corrected_vals)

    def test_standardise_corrected_to_standardize(self):
        results, _ = _apply(self.handler, "We need to standardise the process.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("standardise", originals)
        self.assertIn("standardize", corrected_vals)

    # -- Unmapped words: no explicit mapping -> no regional suggestion --------
    # No protected_words entry is needed to protect these words.
    # They are safe because they simply do not appear in the mapping.

    def test_expertise_untouched(self):
        """'expertise' has no entry in uk_to_us -- must not produce any suggestion."""
        results, corrected_text = _apply(self.handler, "She has the expertise required.")
        regional = [r for r in results if r.rule_id == "LANG_SPELLING"]
        self.assertEqual(len(regional), 0,
                         f"Unexpected regional suggestion for 'expertise': {regional}")
        self.assertIn("expertise", corrected_text)

    def test_precise_untouched(self):
        """'precise' has no mapping -- must not be corrected."""
        results, corrected_text = _apply(self.handler, "Be precise with your measurements.")
        regional = [r for r in results if r.rule_id == "LANG_SPELLING"]
        self.assertEqual(len(regional), 0,
                         f"Unexpected regional suggestion for 'precise': {regional}")
        self.assertIn("precise", corrected_text)

    def test_exercise_untouched(self):
        """'exercise' is in protected_words -- must not be corrected."""
        results, corrected_text = _apply(self.handler, "This is a mental exercise.")
        flagged = [r for r in results if r.original.lower() == "exercise"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("exercise", corrected_text)

    def test_surprise_untouched(self):
        """'surprise' is in protected_words -- must not be corrected."""
        results, corrected_text = _apply(self.handler, "What a surprise it was.")
        flagged = [r for r in results if r.original.lower() == "surprise"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("surprise", corrected_text)


# ===========================================================================
# 2. SI Profile: British English / SI rules (-ise convention)
#    Mapping direction: us_to_uk (US -ize -> UK -ise, US spellings -> UK).
# ===========================================================================

class TestSIProfile(unittest.TestCase):

    def setUp(self):
        self.handler = _make_handler(SI_PROFILE)

    # -- Mapped words: must be corrected -------------------------------------

    def test_color_corrected_to_colour(self):
        results, _ = _apply(self.handler, "The color of the sky is blue.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("color", originals)
        self.assertIn("colour", corrected_vals)

    def test_center_corrected_to_centre(self):
        results, _ = _apply(self.handler, "The center of the city.")
        originals = [r.original.lower() for r in results]
        self.assertIn("center", originals)

    def test_organize_corrected_to_organise(self):
        results, _ = _apply(self.handler, "We will organize the event.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("organize", originals)
        self.assertIn("organise", corrected_vals)

    def test_analyze_corrected_to_analyse(self):
        results, _ = _apply(self.handler, "We need to analyze the results.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("analyze", originals)
        self.assertIn("analyse", corrected_vals)

    def test_recognize_corrected_to_recognise(self):
        results, _ = _apply(self.handler, "We recognize the issue.")
        originals = [r.original.lower() for r in results]
        self.assertIn("recognize", originals)

    def test_standardize_corrected_to_standardise(self):
        results, _ = _apply(self.handler, "We standardize the approach.")
        originals = [r.original.lower() for r in results]
        self.assertIn("standardize", originals)

    # -- Unmapped words: must not be corrected --------------------------------

    def test_expertise_untouched_si(self):
        results, corrected_text = _apply(self.handler, "Her expertise is unmatched.")
        regional = [r for r in results if r.rule_id == "LANG_SPELLING"]
        self.assertEqual(len(regional), 0)
        self.assertIn("expertise", corrected_text)

    def test_precise_untouched_si(self):
        results, corrected_text = _apply(self.handler, "A precise measurement.")
        regional = [r for r in results if r.rule_id == "LANG_SPELLING"]
        self.assertEqual(len(regional), 0)
        self.assertIn("precise", corrected_text)

    def test_exercise_untouched_si(self):
        results, corrected_text = _apply(self.handler, "A useful exercise.")
        flagged = [r for r in results if r.original.lower() == "exercise"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("exercise", corrected_text)

    def test_surprise_untouched_si(self):
        results, corrected_text = _apply(self.handler, "It was a surprise.")
        flagged = [r for r in results if r.original.lower() == "surprise"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("surprise", corrected_text)


# ===========================================================================
# 3. UniSC Profile: Australian English / Macquarie (-ise convention)
#    Mapping direction: us_to_uk (same as SI for this group of words).
# ===========================================================================

class TestUniSCProfile(unittest.TestCase):

    def setUp(self):
        self.handler = _make_handler(UNISC_PROFILE)

    # -- Mapped words: US -> AU -----------------------------------------------

    def test_color_corrected_to_colour_au(self):
        results, _ = _apply(self.handler, "The color fades in sunlight.")
        originals = [r.original.lower() for r in results]
        self.assertIn("color", originals)

    def test_center_corrected_to_centre_au(self):
        results, _ = _apply(self.handler, "The center holds.")
        originals = [r.original.lower() for r in results]
        self.assertIn("center", originals)

    def test_organize_corrected_to_organise_au(self):
        results, _ = _apply(self.handler, "We will organize the session.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("organize", originals)
        self.assertIn("organise", corrected_vals)

    def test_analyze_corrected_to_analyse_au(self):
        results, _ = _apply(self.handler, "We analyze the patterns.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("analyze", originals)
        self.assertIn("analyse", corrected_vals)

    # -- Unmapped words: untouched -------------------------------------------

    def test_expertise_untouched_au(self):
        results, corrected_text = _apply(self.handler, "Her expertise is valued.")
        regional = [r for r in results if r.rule_id == "LANG_SPELLING"]
        self.assertEqual(len(regional), 0)
        self.assertIn("expertise", corrected_text)

    def test_precise_untouched_au(self):
        results, corrected_text = _apply(self.handler, "A precise result.")
        regional = [r for r in results if r.rule_id == "LANG_SPELLING"]
        self.assertEqual(len(regional), 0)
        self.assertIn("precise", corrected_text)


# ===========================================================================
# 4. GeneralSpellChecker: genuine typos / no false suggestions
# ===========================================================================

class TestGeneralSpellChecker(unittest.TestCase):

    def setUp(self):
        protected = _load_protected_words()
        spelling_config = _load_spelling_config()
        # Pass spelling_config so the checker pre-loads all UK/AU/US variants.
        self.checker = GeneralSpellChecker("en", protected, spelling_config=spelling_config)

    def _apply_checker(self, text: str):
        para = Paragraph(id="p1", style_name="Normal", text=text, runs=[Run(text=text)])
        _, results = self.checker.apply(text, para=para, dry_run=True)
        return results

    def _skip_if_unavailable(self):
        if not self.checker.checker:
            self.skipTest("pyspellchecker not installed")

    def test_recieve_corrected_to_receive(self):
        self._skip_if_unavailable()
        results = self._apply_checker("I recieve the package daily.")
        rule_ids = [r.rule_id for r in results]
        self.assertIn("LANG_TYPO", rule_ids)
        corrected_vals = [r.corrected.lower() for r in results if r.rule_id == "LANG_TYPO"]
        self.assertIn("receive", corrected_vals)

    def test_accomodate_corrected_to_accommodate(self):
        self._skip_if_unavailable()
        results = self._apply_checker("We must accomodate all students.")
        rule_ids = [r.rule_id for r in results]
        self.assertIn("LANG_TYPO", rule_ids)
        corrected_vals = [r.corrected.lower() for r in results if r.rule_id == "LANG_TYPO"]
        self.assertIn("accommodate", corrected_vals)

    def test_all_suggestions_are_known_words(self):
        """Every correction surfaced by GeneralSpellChecker must itself be
        a confirmed word in pyspellchecker's frequency dictionary.
        This catches cases where correction() returns an edit-distance
        candidate not in the frequency dict."""
        self._skip_if_unavailable()
        test_sentences = [
            "This was an exercize in logic.",
            "She has great expertize in the field.",
            "The result was precize and clear.",
            "We recieve many requests.",
            "The accomodation was excellent.",
        ]
        for sentence in test_sentences:
            results = self._apply_checker(sentence)
            for r in results:
                if r.rule_id == "LANG_TYPO":
                    correction_lower = r.corrected.lower()
                    self.assertIn(
                        correction_lower,
                        self.checker.checker.word_frequency,
                        f"Suggestion '{correction_lower}' for input in '{sentence}' "
                        f"is not a known word in pyspellchecker.",
                    )

    def test_colour_not_flagged_as_typo(self):
        """Valid regional variants pre-loaded into the checker must not be
        flagged as typos by GeneralSpellChecker."""
        self._skip_if_unavailable()
        results = self._apply_checker("The colour of the sky.")
        typo_flags = [r for r in results
                      if r.rule_id == "LANG_TYPO" and r.original.lower() == "colour"]
        self.assertEqual(len(typo_flags), 0,
                         "GeneralSpellChecker must not flag 'colour' as a typo.")

    def test_organize_not_flagged_as_typo(self):
        """'organize' is a valid word and must not be flagged as a typo."""
        self._skip_if_unavailable()
        results = self._apply_checker("We organize events.")
        typo_flags = [r for r in results
                      if r.rule_id == "LANG_TYPO" and r.original.lower() == "organize"]
        self.assertEqual(len(typo_flags), 0)

    # -- False positive regression tests (issue-reported) --------------------

    def test_UNESCO_not_flagged(self):
        """UNESCO is an all-uppercase acronym and must never be corrected.
        Root cause: pyspellchecker lowercases 'UNESCO' to 'unesco', which is
        not in its corpus, then suggests 'enesco' at edit-distance 1.  Fix:
        all-uppercase tokens are skipped before pyspellchecker is called."""
        self._skip_if_unavailable()
        results = self._apply_checker("UNESCO was founded in 1945.")
        flagged = [r for r in results if r.original.upper() == "UNESCO"]
        self.assertEqual(len(flagged), 0,
                         "UNESCO must never be suggested for correction.")

    def test_WHO_not_flagged(self):
        """Other common acronyms must also be skipped."""
        self._skip_if_unavailable()
        results = self._apply_checker("WHO published its guidelines.")
        flagged = [r for r in results if r.original.upper() == "WHO"]
        self.assertEqual(len(flagged), 0)

    def test_organisational_not_flagged(self):
        """'organisational' is the valid UK/AU form.  It must not be flagged
        as a typo under any profile.  Root cause: 'organisational' was absent
        from pyspellchecker's corpus, causing it to suggest 'organizational'.
        Fix: all words from spelling.json (both directions) are pre-loaded into
        the checker's frequency dictionary at startup."""
        self._skip_if_unavailable()
        results = self._apply_checker("The organisational structure is clear.")
        flagged = [r for r in results if r.original.lower() == "organisational"]
        self.assertEqual(len(flagged), 0,
                         "'organisational' is a valid UK/AU word and must not be flagged.")

    def test_specialised_not_flagged(self):
        """'specialised' (UK form) must not be flagged as a typo."""
        self._skip_if_unavailable()
        results = self._apply_checker("A highly specialised technique.")
        flagged = [r for r in results if r.original.lower() == "specialised"]
        self.assertEqual(len(flagged), 0)

    def test_hypothesised_not_flagged(self):
        """'hypothesised' (UK form) must not be flagged as a typo."""
        self._skip_if_unavailable()
        results = self._apply_checker("The authors hypothesised that...")
        flagged = [r for r in results if r.original.lower() == "hypothesised"]
        self.assertEqual(len(flagged), 0)

    def test_idealised_corrected_under_jsd_via_spelling_handler(self):
        """'idealised' -> 'idealized' under JSD is a SpellingHandler concern
        (explicit mapping), NOT a GeneralSpellChecker concern.  Confirm the
        GeneralSpellChecker itself does NOT flag it as a typo."""
        self._skip_if_unavailable()
        results = self._apply_checker("She idealised the outcome.")
        flagged = [r for r in results if r.original.lower() == "idealised"]
        self.assertEqual(len(flagged), 0,
                         "'idealised' must not be flagged as a typo by GeneralSpellChecker.")


# ===========================================================================
# 5. Profile switching: no mapping leakage between profiles
# ===========================================================================

class TestProfileSwitchingIsolation(unittest.TestCase):

    def test_jsd_does_not_flag_oxford_target_as_source(self):
        """JSD converts organise->organize.  'organize' is already the target
        form for JSD and must NOT be flagged for correction under JSD."""
        handler = _make_handler(JSD_PROFILE)
        results, _ = _apply(handler, "We organize the event.")
        flagged = [r for r in results if r.original.lower() == "organize"]
        self.assertEqual(len(flagged), 0,
                         "JSD must not flag 'organize' (already Oxford form).")

    def test_si_does_not_flag_ise_form_as_wrong(self):
        """SI converts organize->organise.  'organise' is already the target
        form for SI and must NOT be flagged under SI."""
        handler = _make_handler(SI_PROFILE)
        results, _ = _apply(handler, "We organise the event.")
        flagged = [r for r in results if r.original.lower() == "organise"]
        self.assertEqual(len(flagged), 0,
                         "SI must not flag 'organise' (already British form).")

    def test_unisc_does_not_flag_ise_form_as_wrong(self):
        """UniSC: 'organise' is already correct -- must not be flagged."""
        handler = _make_handler(UNISC_PROFILE)
        results, _ = _apply(handler, "We organise the event.")
        flagged = [r for r in results if r.original.lower() == "organise"]
        self.assertEqual(len(flagged), 0,
                         "UniSC must not flag 'organise' (already AU/Macquarie form).")

    def test_sequential_profile_creation_correct_directions(self):
        """Create JSD, SI, UniSC handlers in sequence.
        Each must independently produce the correct mapping direction
        with no state bleed."""
        jsd   = _make_handler(JSD_PROFILE)
        si    = _make_handler(SI_PROFILE)
        unisc = _make_handler(UNISC_PROFILE)

        # JSD: organise -> organize
        jsd_results, _ = _apply(jsd, "We organise the meeting.")
        self.assertIn("organise", [r.original.lower() for r in jsd_results],
                      "JSD must flag 'organise'")

        # SI: organize -> organise
        si_results, _ = _apply(si, "We organize the meeting.")
        self.assertIn("organize", [r.original.lower() for r in si_results],
                      "SI must flag 'organize'")

        # UniSC: organize -> organise
        unisc_results, _ = _apply(unisc, "We organize the meeting.")
        self.assertIn("organize", [r.original.lower() for r in unisc_results],
                      "UniSC must flag 'organize'")

        # After creating SI and UniSC, JSD must still NOT flag 'organize'
        jsd_check, _ = _apply(jsd, "We organize the meeting.")
        jsd_flagged = [r.original.lower() for r in jsd_check]
        self.assertNotIn("organize", jsd_flagged,
                         "No mapping leakage: JSD must not flag 'organize' "
                         "even after SI/UniSC handlers were created.")


# ===========================================================================
# 6. Protected vocabulary: always untouched by SpellingHandler
# ===========================================================================

class TestProtectedVocabulary(unittest.TestCase):

    def _assert_untouched(self, profile: dict, word: str, sentence: str):
        handler = _make_handler(profile)
        results, corrected_text = _apply(handler, sentence)
        flagged = [r for r in results if r.original.lower() == word.lower()]
        self.assertEqual(
            len(flagged), 0,
            f"Protected word '{word}' was incorrectly flagged under "
            f"{profile['language_variant']}: {flagged}",
        )
        self.assertIn(word.lower(), corrected_text.lower())

    def test_exercise_protected_jsd(self):
        self._assert_untouched(JSD_PROFILE, "exercise", "This is an exercise in logic.")

    def test_surprise_protected_jsd(self):
        self._assert_untouched(JSD_PROFILE, "surprise", "It was a big surprise.")

    def test_advertise_protected_si(self):
        self._assert_untouched(SI_PROFILE, "advertise", "They advertise widely.")

    def test_advise_protected_unisc(self):
        self._assert_untouched(UNISC_PROFILE, "advise", "Doctors advise caution.")

    def test_comprise_protected_jsd(self):
        self._assert_untouched(JSD_PROFILE, "comprise", "The set comprises five items.")

    def test_devise_protected_si(self):
        self._assert_untouched(SI_PROFILE, "devise", "They devise a plan.")

    def test_promise_protected_unisc(self):
        self._assert_untouched(UNISC_PROFILE, "promise", "A promise was made.")


# ===========================================================================
# 7. JSD false-positive regression tests (issue-reported)
#    These tests capture the specific cases raised in the issue report and
#    must all pass without requiring any word to be added to protected_words.
# ===========================================================================

class TestJSDFalsePositives(unittest.TestCase):
    """
    Regression tests for false positives specifically reported for the JSD
    spelling engine.  Each test documents the root cause of the original bug
    and asserts the corrected behaviour.
    """

    def setUp(self):
        self.sh = _make_handler(JSD_PROFILE)
        protected = _load_protected_words()
        spelling_config = _load_spelling_config()
        self.gc = GeneralSpellChecker("en", protected, spelling_config=spelling_config)

    def _apply_sh(self, text: str):
        return _apply(self.sh, text)

    def _apply_gc(self, text: str):
        para = Paragraph(id="p1", style_name="Normal", text=text, runs=[Run(text=text)])
        _, results = self.gc.apply(text, para=para, dry_run=True)
        return results

    def _skip_gc_if_unavailable(self):
        if not self.gc.checker:
            self.skipTest("pyspellchecker not installed")

    # -- UNESCO: must produce no issue from either handler -------------------

    def test_UNESCO_no_issue_from_spelling_handler(self):
        """UNESCO has no entry in the JSD spelling mappings; SpellingHandler
        must not produce any result for it."""
        results, corrected = self._apply_sh(
            "UNESCO published its annual report."
        )
        flagged = [r for r in results if "UNESCO" in r.original]
        self.assertEqual(len(flagged), 0,
                         "SpellingHandler must not flag UNESCO.")
        self.assertIn("UNESCO", corrected)

    def test_UNESCO_no_issue_from_general_checker(self):
        """UNESCO is all-uppercase; GeneralSpellChecker must skip it entirely.
        Without the fix, pyspellchecker would suggest 'enesco'."""
        self._skip_gc_if_unavailable()
        results = self._apply_gc("UNESCO was founded in 1945.")
        flagged = [r for r in results if r.original.upper() == "UNESCO"]
        self.assertEqual(len(flagged), 0,
                         "GeneralSpellChecker must not suggest a correction for UNESCO.")

    # -- organisational: must produce no issue from either handler -----------

    def test_organisational_corrected_to_organizational_under_jsd(self):
        """'organisational' was explicitly added to spelling.json and must be
        converted to 'organizational' under JSD (Oxford -ize)."""
        results, corrected = self._apply_sh(
            "The organisational structure was reviewed."
        )
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("organisational", originals)
        self.assertIn("organizational", corrected_vals)

    def test_organisational_no_issue_from_general_checker(self):
        """'organisational' is a valid UK/AU word.  GeneralSpellChecker must
        not flag it as a typo.  Root cause was missing from pyspellchecker
        corpus; fix is pre-loading all spelling.json words at startup."""
        self._skip_gc_if_unavailable()
        results = self._apply_gc("The organisational structure was reviewed.")
        flagged = [r for r in results if r.original.lower() == "organisational"]
        self.assertEqual(len(flagged), 0,
                         "'organisational' must not be flagged as a typo.")

    # -- idealised -> idealized: explicit JSD mapping (SpellingHandler only) --

    def test_idealised_corrected_to_idealized_under_jsd(self):
        """'idealised' has an explicit uk_to_us mapping to 'idealized'.
        Under JSD (Oxford -ize), SpellingHandler must convert it."""
        results, corrected = self._apply_sh("She idealised the outcome.")
        originals = [r.original.lower() for r in results]
        corrected_vals = [r.corrected.lower() for r in results]
        self.assertIn("idealised", originals,
                      "JSD SpellingHandler must flag 'idealised'.")
        self.assertIn("idealized", corrected_vals,
                      "JSD SpellingHandler must suggest 'idealized'.")

    # -- Core JSD mappings: must all fire correctly --------------------------

    def test_organise_corrected_to_organize_jsd(self):
        results, _ = self._apply_sh("We organise the conference annually.")
        self.assertIn("organise", [r.original.lower() for r in results])
        self.assertIn("organize", [r.corrected.lower() for r in results])

    def test_analyse_corrected_to_analyze_jsd(self):
        results, _ = self._apply_sh("We analyse the results carefully.")
        self.assertIn("analyse", [r.original.lower() for r in results])
        self.assertIn("analyze", [r.corrected.lower() for r in results])

    def test_recognise_corrected_to_recognize_jsd(self):
        results, _ = self._apply_sh("We recognise the contribution.")
        self.assertIn("recognise", [r.original.lower() for r in results])
        self.assertIn("recognize", [r.corrected.lower() for r in results])

    # -- Words with no mapping: must produce zero suggestions ----------------

    def test_professional_untouched_jsd(self):
        """'professional' has no mapping and must not be flagged."""
        results, corrected = self._apply_sh("A professional approach is needed.")
        flagged = [r for r in results if r.original.lower() == "professional"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("professional", corrected)

    def test_educational_untouched_jsd(self):
        """'educational' has no mapping and must not be flagged."""
        results, corrected = self._apply_sh("The educational system was reviewed.")
        flagged = [r for r in results if r.original.lower() == "educational"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("educational", corrected)

    # -- British non-ize words must be retained under JSD --------------------

    def test_behaviour_untouched_jsd(self):
        """JSD uses British English; 'behaviour' must not be converted to 'behavior'."""
        results, corrected = self._apply_sh("The behaviour of the system.")
        flagged = [r for r in results if r.original.lower() == "behaviour"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("behaviour", corrected)

    def test_grey_untouched_jsd(self):
        """'grey' is British English; it must not be converted to 'gray'."""
        results, corrected = self._apply_sh("The grey cat.")
        flagged = [r for r in results if r.original.lower() == "grey"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("grey", corrected)

    def test_colour_untouched_jsd(self):
        """'colour' is British English; it must not be converted to 'color'."""
        results, corrected = self._apply_sh("The colour red.")
        flagged = [r for r in results if r.original.lower() == "colour"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("colour", corrected)

    def test_centre_untouched_jsd(self):
        """'centre' is British English; it must not be converted to 'center'."""
        results, corrected = self._apply_sh("In the centre of town.")
        flagged = [r for r in results if r.original.lower() == "centre"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("centre", corrected)

    def test_favour_untouched_jsd(self):
        """'favour' is British English; it must not be converted to 'favor'."""
        results, corrected = self._apply_sh("Do me a favour.")
        flagged = [r for r in results if r.original.lower() == "favour"]
        self.assertEqual(len(flagged), 0)
        self.assertIn("favour", corrected)


if __name__ == "__main__":
    unittest.main()
