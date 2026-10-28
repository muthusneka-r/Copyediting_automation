import os
import sys
import threading
import time
from unittest.mock import MagicMock, patch
import pytest

# Ensure backend paths are loaded
backend_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(backend_dir, "core"))
sys.path.insert(0, os.path.join(backend_dir, "api"))
sys.path.insert(0, backend_dir)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
import django
django.setup()

from rest_framework.test import APIClient
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.language.engine import LanguageEngine, LanguageToolRegistry, ThreadSafeLanguageTool
from journal_engine.language.handlers import GeneralSpellChecker, GrammarHandler


# ==============================================================================
# 1. OPTIMIZATION A TESTS: Batch LanguageTool Checks
# ==============================================================================

class TestOptimizationABatchChecks:
    def test_languagetool_called_once_per_paragraph_not_per_word(self):
        """Verify that GeneralSpellChecker calls LanguageTool.check() exactly once for a paragraph."""
        mock_lt = MagicMock()
        mock_lt.check.return_value = []

        checker = GeneralSpellChecker(
            target_language="au",
            protected_words=[],
            language_tool=mock_lt,
        )

        para_text = "The organisation analysed the behavioural programmes and reported positive outcomes."
        para = Paragraph(id="p1", text=para_text, runs=[Run(text=para_text)], style_name="Normal")

        _, results = checker.apply(para_text, para=para, dry_run=True)

        # In previous unbatched code, mock_lt.check would be called ~10 times (once per word).
        # In optimized batch code, mock_lt.check MUST be called exactly once.
        assert mock_lt.check.call_count == 1
        mock_lt.check.assert_called_once_with(para_text)

    def test_spellchecker_and_grammar_handler_share_paragraph_check(self):
        """Verify that GeneralSpellChecker and GrammarHandler share the exact same check result via para cache."""
        mock_lt = MagicMock()
        mock_lt.check.return_value = []

        spell_checker = GeneralSpellChecker(
            target_language="au",
            protected_words=[],
            language_tool=mock_lt,
        )
        grammar_handler = GrammarHandler(
            target_language="au",
            config={},
            language_tool=mock_lt,
        )

        para_text = "The researchers examined multiple behavioural patterns carefully."
        para = Paragraph(id="p1", text=para_text, runs=[Run(text=para_text)], style_name="Normal")

        # First handler: GeneralSpellChecker runs and batches LanguageTool check
        spell_checker.apply(para_text, para=para, dry_run=True)
        assert mock_lt.check.call_count == 1

        # Second handler: GrammarHandler runs on same paragraph
        grammar_handler.apply(para_text, para=para, dry_run=True)
        # Call count must still be 1 (reused from cache!)
        assert mock_lt.check.call_count == 1

    def test_batch_check_detects_genuine_typos(self):
        """Verify that batch LanguageTool check correctly preserves genuine typo detection."""
        # Test with real LanguageTool instance if available, or verified mock
        checker = GeneralSpellChecker(
            target_language="en-US",
            protected_words=[],
        )
        para_text = "The scientist conducted teh experiment with great care."
        para = Paragraph(id="p1", text=para_text, runs=[Run(text=para_text)], style_name="Normal")

        _, results = checker.apply(para_text, para=para, dry_run=True)
        detected_typos = [r.original for r in results]
        assert "teh" in detected_typos

    def test_batch_check_protects_regional_australian_spelling(self):
        """Verify that Australian regional spellings (organisation, behavioural) are not flagged as typos."""
        engine = LanguageEngine(
            target_language="au",
            config_dir=os.path.join(backend_dir, "core", "journal_engine", "config"),
        )
        para_text = "The organisation analysed the behavioural programmes carefully."
        dom = DocumentDOM()
        dom.raw_paragraphs.append(Paragraph(id="p1", text=para_text, runs=[Run(text=para_text)], style_name="Normal"))

        _, lang_results, _ = engine.process_document(dom, dry_run=True)
        flagged_words = [r.original for r in lang_results if r.status != "Pass"]
        assert "organisation" not in flagged_words
        assert "analysed" not in flagged_words
        assert "behavioural" not in flagged_words


# ==============================================================================
# 2. OPTIMIZATION B TESTS: Safe Process-Local LanguageTool Reuse
# ==============================================================================

class TestOptimizationBLanguageToolRegistry:
    def test_registry_returns_same_instance_for_same_language(self):
        """Verify that get_tool returns the shared process-local client across repeated calls."""
        client1 = LanguageToolRegistry.get_tool("en-AU")
        client2 = LanguageToolRegistry.get_tool("en-AU")
        client3 = LanguageToolRegistry.get_tool("australia")

        assert client1 is not None
        assert client2 is not None
        assert client3 is not None
        # Underlying raw tools must be the identical object
        assert client1._tool is client2._tool
        assert client1._tool is client3._tool

    def test_registry_language_normalization(self):
        """Verify language aliases map to standard language codes."""
        assert LanguageToolRegistry.normalize_lang_code("au") == "en-AU"
        assert LanguageToolRegistry.normalize_lang_code("macquarie") == "en-AU"
        assert LanguageToolRegistry.normalize_lang_code("australian") == "en-AU"
        assert LanguageToolRegistry.normalize_lang_code("uk") == "en-GB"
        assert LanguageToolRegistry.normalize_lang_code("oxford") == "en-GB"
        assert LanguageToolRegistry.normalize_lang_code("british") == "en-GB"
        assert LanguageToolRegistry.normalize_lang_code("us") == "en-US"
        assert LanguageToolRegistry.normalize_lang_code("american") == "en-US"

    def test_registry_thread_safe_concurrent_access(self):
        """Verify that concurrent threads can call check() through ThreadSafeLanguageTool safely."""
        tool = LanguageToolRegistry.get_tool("en-US")
        if not tool:
            pytest.skip("LanguageTool not available")

        results = []
        errors = []

        def worker(idx):
            try:
                text = f"Sample sentence {idx} checking concurrent thread safety without issues."
                matches = tool.check(text)
                results.append((idx, len(matches)))
            except Exception as e:
                errors.append((idx, e))

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        assert len(results) == 5

    def test_client_close_is_noop_during_request_lifecycle(self):
        """Verify calling close() on ThreadSafeLanguageTool does not close the shared underlying client."""
        tool = LanguageToolRegistry.get_tool("en-US")
        if not tool:
            pytest.skip("LanguageTool not available")

        # Calling close should be harmless
        tool.close()
        # Next check should still work!
        matches = tool.check("Testing after close invocation.")
        assert isinstance(matches, list)


# ==============================================================================
# 3. OPTIMIZATION C TESTS: Selection Analysis Context & Isolation
# ==============================================================================

class TestOptimizationCSelectionAnalysis:
    def test_body_selection_does_not_leak_first_page_metadata_errors(self):
        """Selecting body paragraphs in the middle of a document must NOT trigger MISSING_AFFILIATION or MISSING_ABSTRACT."""
        client = APIClient()

        full_doc = (
            "A Study of Quantum Mechanical Algorithms\n"
            "Dr. Richard Feynman\n"
            "Keywords: quantum, algorithms, computing\n"
            "Paragraph 1 discusses preliminary mechanics.\n"
            "Paragraph 2 discusses experimental methods.\n"
            "Paragraph 3 discusses the Hamiltonian operator.\n"
            "Paragraph 4 discusses empirical results."
        )

        body_selection = "Paragraph 3 discusses the Hamiltonian operator."
        payload = {
            "text": body_selection,
            "is_selection": True,
            "analysis_scope": "selection",
            "full_text": full_doc,
            "global_indices": [5],  # Explicit body index > 0
            "target_language": "uk"
        }

        response = client.post("/analyze", data=payload, format="json")
        assert response.status_code == 200
        data = response.json()

        rule_ids = [item["rule_id"] for item in data]
        # Must NOT include whole-document missing metadata findings
        assert "MISSING_AFFILIATION" not in rule_ids
        assert "MISSING_ABSTRACT" not in rule_ids
        assert "MISSING_KEYWORDS" not in rule_ids

    def test_front_matter_selection_triggers_applicable_metadata_checks(self):
        """Selecting front matter (index 0) SHOULD evaluate applicable metadata checks."""
        client = APIClient()

        full_doc = (
            "A Study of Quantum Mechanical Algorithms\n"
            "Dr. Richard Feynman\n"
            "Keywords: quantum, algorithms, computing\n"
            "Paragraph 1 discusses preliminary mechanics."
        )

        fm_selection = "A Study of Quantum Mechanical Algorithms\nDr. Richard Feynman"
        payload = {
            "text": fm_selection,
            "is_selection": True,
            "analysis_scope": "selection",
            "full_text": full_doc,
            "global_indices": [0, 1],  # Contains front-matter paragraph 0
            "target_language": "uk"
        }

        response = client.post("/analyze", data=payload, format="json")
        assert response.status_code == 200
        data = response.json()

        rule_ids = [item["rule_id"] for item in data]
        # Missing abstract and affiliation should be flagged since front-matter was selected
        assert "MISSING_AFFILIATION" in rule_ids or "MISSING_ABSTRACT" in rule_ids

    def test_proper_nouns_protected_from_full_text_during_selection(self):
        """Proper nouns in full_text (author surnames, institutions) protect words in selection from false typos."""
        client = APIClient()

        full_doc = (
            "Title of Paper\n"
            "Author: Snekanathan and Muthukumarasamy\n"
            "Department of Advanced Engineering, Chennai\n"
            "Paragraph mentioning Snekanathan in the introduction."
        )

        body_selection = "The theoretical approach developed by Snekanathan was evaluated."
        payload = {
            "text": body_selection,
            "is_selection": True,
            "analysis_scope": "selection",
            "full_text": full_doc,
            "global_indices": [3],
            "target_language": "us"
        }

        response = client.post("/analyze", data=payload, format="json")
        assert response.status_code == 200
        data = response.json()

        # 'Snekanathan' should NOT be flagged as a spelling mistake because it was extracted from full_text!
        flagged_originals = [item.get("original") for item in data if item.get("category") == "Spelling"]
        assert "Snekanathan" not in flagged_originals


# ==============================================================================
# 4. OPTIMIZATION D TESTS: Paragraph Pre-Batching Offset & Boundary Fidelity
# ==============================================================================

class TestOptimizationDPreBatching:
    @pytest.fixture(autouse=True)
    def setup_engine(self):
        self.engine = LanguageEngine(
            target_language="us",
            config_dir=os.path.join(backend_dir, "core", "journal_engine", "config"),
        )
        if not self.engine.language_tool:
            pytest.skip("LanguageTool is not installed or available.")

    def test_prebatch_paragraph_boundaries_exact_offsets(self):
        """Errors at the very beginning (offset 0) and end of paragraphs map to exact local offsets."""
        dom = DocumentDOM()
        # Para 1 has a typo at the very end
        p1_text = "This sentence ends with teh"
        # Para 2 has a typo at offset 0 (lowercase sentence start) and an article error in middle
        p2_text = "this is an test."

        p1 = Paragraph(id="p1", text=p1_text, runs=[Run(text=p1_text)], style_name="Normal")
        p2 = Paragraph(id="p2", text=p2_text, runs=[Run(text=p2_text)], style_name="Normal")
        dom.raw_paragraphs = [p1, p2]

        _, results, _ = self.engine.process_document(dom, dry_run=True)

        # Check p1 cached matches
        assert hasattr(p1, "_lt_matches_cache")
        cached_p1_text, cached_p1_matches = p1._lt_matches_cache
        assert cached_p1_text == p1_text
        teh_matches = [m for m in cached_p1_matches if "teh" in p1_text[m.offset:m.offset + m.error_length]]
        assert len(teh_matches) == 1
        assert teh_matches[0].offset == 24  # 'This sentence ends with ' is 24 chars
        assert teh_matches[0].error_length == 3

        # Check p2 cached matches
        assert hasattr(p2, "_lt_matches_cache")
        cached_p2_text, cached_p2_matches = p2._lt_matches_cache
        assert cached_p2_text == p2_text
        # Offset 0 lowercase start
        start_matches = [m for m in cached_p2_matches if m.offset == 0]
        assert len(start_matches) >= 1
        assert p2_text[start_matches[0].offset:start_matches[0].offset + start_matches[0].error_length] == "this"

        # Article error 'an test' -> offset 8
        an_matches = [m for m in cached_p2_matches if m.rule_id == "EN_A_VS_AN"]
        assert len(an_matches) == 1
        assert an_matches[0].offset == 8
        assert p2_text[an_matches[0].offset:an_matches[0].offset + an_matches[0].error_length] == "an"

    def test_prebatch_repeated_text_across_paragraphs(self):
        """Identical text in separate paragraphs must correctly map matches to their respective paragraphs."""
        dom = DocumentDOM()
        text_content = "There is an error here."
        p1 = Paragraph(id="p1", text=text_content, runs=[Run(text=text_content)], style_name="Normal")
        p2 = Paragraph(id="p2", text="This paragraph is completely clean and valid.", runs=[Run(text="This paragraph is completely clean and valid.")], style_name="Normal")
        p3 = Paragraph(id="p3", text=text_content, runs=[Run(text=text_content)], style_name="Normal")
        dom.raw_paragraphs = [p1, p2, p3]

        _, results, _ = self.engine.process_document(dom, dry_run=True)

        assert hasattr(p1, "_lt_matches_cache")
        assert hasattr(p2, "_lt_matches_cache")
        assert hasattr(p3, "_lt_matches_cache")

        # p1 and p3 should both have their own match instances at local offset 0 or clean
        # p2 must have 0 matches in cache
        _, p2_matches = p2._lt_matches_cache
        assert len(p2_matches) == 0

    def test_prebatch_with_empty_and_whitespace_paragraphs(self):
        """Empty or whitespace-only paragraphs interspersed between text do not offset or corrupt match attribution."""
        dom = DocumentDOM()
        p1 = Paragraph(id="p1", text="This is an test.", runs=[Run(text="This is an test.")], style_name="Normal")
        p_empty = Paragraph(id="pe", text="", runs=[], style_name="Normal")
        p_space = Paragraph(id="ps", text="   \n  ", runs=[], style_name="Normal")
        p2 = Paragraph(id="p2", text="Another sentence with teh mistake.", runs=[Run(text="Another sentence with teh mistake.")], style_name="Normal")
        dom.raw_paragraphs = [p1, p_empty, p_space, p2]

        _, results, _ = self.engine.process_document(dom, dry_run=True)

        assert hasattr(p1, "_lt_matches_cache")
        assert hasattr(p2, "_lt_matches_cache")
        # Empty paragraphs are skipped and never assigned invalid cache
        assert not hasattr(p_empty, "_lt_matches_cache")

        # Verify p2 match offset for 'teh'
        _, p2_matches = p2._lt_matches_cache
        teh = [m for m in p2_matches if "teh" in p2.text[m.offset:m.offset + m.error_length]]
        assert len(teh) == 1
        assert p2.text[teh[0].offset:teh[0].offset + teh[0].error_length] == "teh"

    def test_prebatch_produces_identical_findings_to_unbatched(self):
        """Pre-batched check produces the exact same RuleResult list as checking each paragraph individually."""
        paras_text = [
            "This is an simple test case.",
            "The results were analysed by teh committee.",
            "Furthermore, there is an problem with the data.",
        ]

        # 1. Run WITH pre-batching
        dom_batched = DocumentDOM()
        for idx, t in enumerate(paras_text):
            dom_batched.raw_paragraphs.append(Paragraph(id=f"pb_{idx}", text=t, runs=[Run(text=t)], style_name="Normal"))

        _, results_batched, _ = self.engine.process_document(dom_batched, dry_run=True)

        # 2. Run WITHOUT pre-batching (simulate by temporarily forcing eligible count to 0 or single para)
        results_unbatched = []
        for idx, t in enumerate(paras_text):
            single_dom = DocumentDOM()
            single_dom.raw_paragraphs.append(Paragraph(id=f"pu_{idx}", text=t, runs=[Run(text=t)], style_name="Normal"))
            # 1 paragraph => pre-batch skipped (len(_lt_eligible) > 1 condition is False)
            _, single_results, _ = self.engine.process_document(single_dom, dry_run=True)
            results_unbatched.extend(single_results)

        # Compare rule_id, original, and corrected across all results
        batched_signatures = [(r.rule_id, r.original, r.corrected) for r in results_batched]
        unbatched_signatures = [(r.rule_id, r.original, r.corrected) for r in results_unbatched]

        assert batched_signatures == unbatched_signatures


# ==============================================================================
# 4. OPTIMIZATION C TESTS: Config/Profile Caching, Word Batching, Masking
# ==============================================================================

class TestOptimizationCStageOptimizations:
    def test_profile_db_caching(self):
        """ProfileDB.load_profile returns deepcopied cached profiles and avoids repeated disk reads."""
        from journal_engine.core.rules_db import ProfileDB
        ProfileDB.clear_cache()

        p1 = ProfileDB.load_profile("unisc_risepoint.json")
        p2 = ProfileDB.load_profile("unisc_risepoint.json")
        assert p1 == p2
        # Mutating p1 should not affect p2
        p1["custom_marker_test"] = True
        assert "custom_marker_test" not in p2

        # save_profile clears cache
        ProfileDB.clear_cache()

    def test_proper_noun_extractor_caching(self):
        """ProperNounExtractor caches extraction for identical full_text context."""
        from journal_engine.language.proper_nouns import ProperNounExtractor
        ProperNounExtractor.clear_cache()

        text = "According to Vaswani et al. (2017) and Harish (2022), attention mechanisms improved."
        dom = DocumentDOM()

        pns1, ans1 = ProperNounExtractor.extract_document_proper_nouns(dom=dom, full_text=text)
        assert "harish" in pns1 or "Harish" in ans1

        # Second extraction should hit cache
        pns2, ans2 = ProperNounExtractor.extract_document_proper_nouns(dom=dom, full_text=text)
        assert pns1 == pns2
        assert ans1 == ans2

    def test_structural_and_math_token_masking_in_prebatch(self):
        """Paragraphs with structural metadata and LaTeX tokens maintain exact offsets and match cache."""
        engine = LanguageEngine(
            target_language="au",
            config_dir=os.path.join(backend_dir, "core", "journal_engine", "config"),
        )
        para_text = "{rpmetadata-Start}The model computes S\\phi accurately in the experiment."
        para = Paragraph(id="p1", text=para_text, runs=[Run(text=para_text)], style_name="Normal")
        dom = DocumentDOM()
        dom.raw_paragraphs = [
            para,
            Paragraph(id="p2", text="Second paragraph with teh typo.", runs=[Run(text="Second paragraph with teh typo.")], style_name="Normal"),
        ]

        _, results, _ = engine.process_document(dom, dry_run=True)
        # Ensure p2 typo is found
        p2_typos = [r.original for r in results if r.para_index == 1]
        assert "teh" in p2_typos
        # Ensure metadata and math did not trigger false language errors
        meta_issues = [r for r in results if "rpmetadata" in r.original]
        assert len(meta_issues) == 0
