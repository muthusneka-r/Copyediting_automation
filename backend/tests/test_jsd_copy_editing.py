import sys
import os
import json
import unittest
from unittest.mock import MagicMock, patch

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.language.handlers import GeminiLLMHandler, SpellingHandler, _ISE_EXCEPTION_STEMS
from journal_engine.queries.generator import QueryGenerator
from journal_engine.core.orchestrator import EditorialOrchestrator
from journal_engine.core.models import Issue, RuleExplanation
from journal_engine.checkers.style_conventions import StyleConventionsChecker
from journal_engine.checkers.copy_editing import CopyEditingChecker
from journal_engine.core.rules_db import ProfileDB


class TestJSDStrictCopyEditing(unittest.TestCase):
    """
    Tests enforcing strict copy-editing boundaries:
    - No paraphrasing, sentence rewriting, transition smoothing, or sentence reordering.
    - Result validation for LLM suggestions.
    - SAGE Author Query generation for ambiguous/unclear passages.
    """

    def setUp(self):
        self.handler = GeminiLLMHandler(
            target_language="en-gb-oxford",
            api_key="mock_key",
            profile={"publisher": "JSD Journal", "language_variant": "en-GB-oxford"}
        )

    def test_permitted_minimal_grammar_fix(self):
        """Minimal grammar/typo correction must be permitted."""
        orig = "The results shows that temperature affect enzyme activity."
        rev = "The results show that temperature affects enzyme activity."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertTrue(is_permitted)
        self.assertIsNone(query)

    def test_permitted_spelling_fix(self):
        """Minimal spelling/variant correction must be permitted."""
        orig = "We must analyse the data to standardise the protocol."
        rev = "We must analyze the data to standardize the protocol."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertTrue(is_permitted)
        self.assertIsNone(query)

    def test_permitted_bidirectional_yze_yse_spelling_variants(self):
        """Bidirectional conversions between US -yze and UK -yse (analyze/analyse, catalyze/catalyse) must be permitted."""
        pairs = [
            ("We must analyze the data.", "We must analyse the data."),
            ("We must analyse the data.", "We must analyze the data."),
            ("The enzyme can catalyze the reaction.", "The enzyme can catalyse the reaction."),
            ("The enzyme can catalyse the reaction.", "The enzyme can catalyze the reaction."),
            ("The disease may paralyze the nerve.", "The disease may paralyse the nerve."),
        ]
        for orig, rev in pairs:
            is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
            self.assertTrue(is_permitted, f"Expected {orig} -> {rev} to be permitted, got reason: {reason}")
            self.assertIsNone(query)

    def test_rejected_paraphrasing_and_rewriting(self):
        """Rewriting or rephrasing a sentence for 'better flow' must be rejected without bothering the author."""
        orig = "We conducted this experiment to see if the drug works well."
        rev = "This empirical investigation was carried out to ascertain the therapeutic efficacy of the pharmaceutical compound."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("violates", reason)
        # The original sentence was clear; stylistic overreach must be dropped without an unnecessary author query
        self.assertIsNone(query)

    def test_rejected_sentence_reordering(self):
        """Rearranging sentences to smooth transitions must be strictly rejected."""
        orig = "First, the sample was heated. Second, the mass was measured. Finally, the rate was calculated."
        rev = "Finally, the rate was calculated. First, the sample was heated. Second, the mass was measured."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Sentence order", reason)

    def test_rejected_sentence_merging_or_splitting(self):
        """Drastically changing sentence count by merging multiple sentences must be rejected."""
        orig = "The test started. The temperature rose quickly. The sensor failed. We stopped."
        rev = "When the test commenced and temperature rapidly ascended, the sensor succumbed to failure, necessitating immediate cessation."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Sentence count", reason)

    def test_short_sentence_minimal_correction_permitted(self):
        """Minimal single-token grammar fix in short sentence must be permitted."""
        orig = "They was ready."
        rev = "They were ready."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertTrue(is_permitted, f"Expected short sentence fix to be permitted, got reason: {reason}")
        self.assertIsNone(query)

    def test_rejected_negation_polarity_inversion(self):
        """Inverting a claim by removing or adding negation ('no'/'not') must be rejected as meaning alteration."""
        orig = "The treatment had no significant effect on tumor growth."
        rev = "The treatment had a significant effect on tumor growth."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Meaning alteration", reason)
        self.assertIn("polarity", reason)
        self.assertIsNotNone(query)
        self.assertIn("positive or negative", query)

    def test_rejected_directional_antonym_swap(self):
        """Swapping statistical/directional antonyms (e.g. increased -> decreased) must be rejected."""
        orig = "Under high pressure, we observed significantly increased reaction rates."
        rev = "Under high pressure, we observed significantly decreased reaction rates."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Meaning alteration", reason)
        self.assertIn("antonym", reason)
        self.assertIsNotNone(query)

    def test_rejected_stylistic_polish_does_not_generate_unnecessary_query(self):
        """When an edit is rejected purely for stylistic rephrasing on a clear sentence, do NOT query the author."""
        orig = "We conducted this experiment to see if the drug works well."
        rev = "This empirical investigation was carried out to ascertain the pharmaceutical efficacy."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(
            orig, rev, explanation="Polished for elevated academic style and smoother phrasing."
        )
        self.assertFalse(is_permitted)
        self.assertIsNone(query, "No author query should be raised for purely stylistic rephrasing")

    def test_rejected_unclear_sentence_generates_targeted_query(self):
        """When an edit is rejected on an unclear/ambiguous sentence, raise a targeted SAGE author query."""
        orig = "Because the finite-volume formulation when applied to this boundary without parameters."
        rev = "Because the finite-volume formulation was applied to this boundary without parameters."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(
            orig, rev, explanation="The sentence is an incomplete fragment with unclear meaning."
        )
        self.assertFalse(is_permitted)
        self.assertIsNotNone(query)
        self.assertIn("Author:", query)
        self.assertIn("incomplete", query)

    @patch("google.genai.Client")
    def test_apply_batch_rejects_llm_paraphrase_and_raises_query_on_unclear(self, mock_client_cls):
        """When Gemini returns an unpermitted rewrite on an unclear sentence, raise an Author Query."""
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        self.handler.client = mock_client

        p = Paragraph(
            id="p_rewrite",
            style_name="Normal",
            text="The team wanted to find out why the motor stopped working yesterday.",
            runs=[Run(text="The team wanted to find out why the motor stopped working yesterday.")]
        )

        mock_response = MagicMock()
        mock_response.text = json.dumps([{
            "id": "p_rewrite",
            "revised_text": "The investigative cohort sought to elucidate the etiology behind the mechanical cessation observed previously.",
            "explanation": "The original phrasing was unclear and lacked precision.",
            "author_query_type": None
        }])
        mock_client.models.generate_content.return_value = mock_response

        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]

        # The paraphrase MUST NOT be accepted as LANG_GEMINI_AI
        ai_fixes = [r for r in results if r.rule_id == "LANG_GEMINI_AI"]
        self.assertEqual(len(ai_fixes), 0)

        # It MUST be converted into an Author Query
        aq_fixes = [r for r in results if r.rule_id == "AUTHOR_QUERY"]
        self.assertEqual(len(aq_fixes), 1)
        self.assertTrue(aq_fixes[0].message.startswith("[UNCLEAR_MEANING] Author:"))

    @patch("google.genai.Client")
    def test_apply_batch_rejects_stylistic_polish_without_query(self, mock_client_cls):
        """When Gemini returns a purely stylistic polish on a clear sentence, reject without querying author."""
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        self.handler.client = mock_client

        p = Paragraph(
            id="p_style",
            style_name="Normal",
            text="We measured the temperature every hour.",
            runs=[Run(text="We measured the temperature every hour.")]
        )

        mock_response = MagicMock()
        mock_response.text = json.dumps([{
            "id": "p_style",
            "revised_text": "Hourly thermal quantifications were systematically executed by the investigators.",
            "explanation": "Polished for academic tone and elevated flow.",
            "author_query_type": None
        }])
        mock_client.models.generate_content.return_value = mock_response

        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]

        # Rejected: neither an AI fix nor an unnecessary author query
        self.assertEqual(len(results), 0)


class TestSAGEAuthorQueryTemplates(unittest.TestCase):
    """
    Tests verifying that SAGE author query templates match the actual style guide
    and reference article VIS1454743_editedQC.
    """

    def setUp(self):
        self.q_gen = QueryGenerator()

    def test_general_opening_query(self):
        q = self.q_gen.generate_query("general_check")
        self.assertIn("Please read your article carefully to check that our changes have not altered your intended meaning", q)

    def test_author_name_update_citation(self):
        q = self.q_gen.generate_query("author_name_update_citation", details="Decharms, 1968 to Decharms & Carpenter, 1968")
        self.assertIn("As per the reference list, we have updated authors' names", q)
        self.assertIn("Decharms & Carpenter, 1968", q)

    def test_citation_not_in_reference_list(self):
        q = self.q_gen.generate_query("citation_not_in_reference_list", citations="Liu et al., 2021; Wang et al., 2017")
        self.assertIn("The following citations are not present in the reference list", q)
        self.assertIn("complete bibliographic details", q)

    def test_year_update_citation(self):
        q = self.q_gen.generate_query("year_update_citation", details="Freud, 1933; Golgeci et al., 2022")
        self.assertIn("updated the year of publication", q)

    def test_heading_hierarchy_check(self):
        q = self.q_gen.generate_query("heading_hierarchy_check")
        self.assertEqual(q, "Author: Please check whether the hierarchy of section headings (Level A, Level B and Level C) is correct as set.")

    def test_display_text_cue(self):
        q = self.q_gen.generate_query("display_text_cue", element_type="Figures", element_id="3")
        self.assertIn("Please provide text cue for Figures 3", q)
        self.assertIn("Every display figure or table needs to have a corresponding citation in the text", q)

    def test_sensitive_terminology_world_bank(self):
        q = self.q_gen.generate_query("sensitive_terminology_world_bank")
        self.assertIn("developing countries", q)
        self.assertIn("lower-middle income countries", q)
        self.assertIn("World Bank", q)

    def test_duplicate_author_year_disambiguation(self):
        q = self.q_gen.generate_query("duplicate_author_year_disambiguation", author="James, W.", year="1890")
        self.assertIn("marked them as \"1890a\" and \"1890b\"", q)
        self.assertIn("James, W.", q)

    def test_missing_volume_and_publisher(self):
        q_vol = self.q_gen.generate_query("missing_volume", references="Levenson et al. (2001)")
        self.assertIn("Please provide the volume number in the following references: Levenson et al. (2001)", q_vol)
        q_pub = self.q_gen.generate_query("missing_publisher", reference="Freud (1933)")
        self.assertIn("Please provide the publisher in reference 'Freud (1933)'", q_pub)

    def test_safe_formatting_missing_kwargs(self):
        """Omitting optional parameters must never raise KeyError."""
        q = self.q_gen.generate_query("unclear_sentence")
        self.assertTrue(q.startswith("Author: The sense of the sentence"))


def make_dom(text_list):
    dom = DocumentDOM()
    for idx, t in enumerate(text_list):
        dom.raw_paragraphs.append(Paragraph(
            id=f"p_{idx}",
            text=t,
            style_name="Normal",
            runs=[Run(text=t)],
            source="body",
            docx_para_index=idx,
        ))
    return dom


class TestJSDConventionsAndOrchestration(unittest.TestCase):
    """
    Tests JSD-specific style conventions, author query generation in orchestrator,
    and journal profile isolation.
    """

    def test_sensitive_terminology_checker(self):
        dom = make_dom(["Many developing countries face environmental hurdles."])
        profile = {"publisher": "JSD Journal"}
        checker = StyleConventionsChecker()
        issues = checker.check(dom, profile)

        st_issues = [i for i in issues if i.rule_id == "AQ_SENSITIVE_TERMINOLOGY"]
        self.assertEqual(len(st_issues), 1)
        self.assertEqual(st_issues[0].category, "Author Query")
        self.assertIn("World Bank", st_issues[0].message)

    def test_orchestrator_uncited_floats_become_sage_queries(self):
        dom = make_dom(["Body text without figure mention."])
        profile = {"publisher": "JSD Journal", "checkers": []}
        orchestrator = EditorialOrchestrator(profile)

        # Inject an uncited figure issue
        issues = [
            Issue(
                rule_id="FIGURE_UNCITED",
                category="Structure",
                severity="Warning",
                message="Figure 3 is declared but not cited/referenced in the body text.",
                para_index=2
            )
        ]
        queries = orchestrator._extract_author_queries(issues, dom)
        self.assertEqual(len(queries), 1)
        self.assertIn("Author: Please provide text cue for Figures 3", queries[0].text)

    def test_orchestrator_heading_jump_becomes_sage_query(self):
        dom = make_dom(["Body text."])
        profile = {"publisher": "JSD Journal", "checkers": []}
        orchestrator = EditorialOrchestrator(profile)

        issues = [
            Issue(
                rule_id="HEADING_LEVEL_JUMP",
                category="Structure",
                severity="Warning",
                message="Heading level jump detected: Level 1 to Level 3",
                para_index=5
            )
        ]
        queries = orchestrator._extract_author_queries(issues, dom)
        self.assertEqual(len(queries), 1)
        self.assertEqual(queries[0].text, "Author: Please check whether the hierarchy of section headings (Level A, Level B and Level C) is correct as set.")

    def test_oxford_ise_exceptions_preserved(self):
        """Mandatory -ise words must never be converted to -ize."""
        mandatory_words = ["advertise", "exercise", "supervise", "surprise", "comprise"]
        for word in mandatory_words:
            self.assertIn(word, _ISE_EXCEPTION_STEMS, f"{word} must be in _ISE_EXCEPTION_STEMS")

    def test_copy_editing_checker_resolves_jsd_json(self):
        """CopyEditingChecker must resolve jsd.json for JSD Journal profile."""
        dom = make_dom(["In 19th century, there were 5 methods."])
        profile = {"publisher": "JSD Journal"}
        checker = CopyEditingChecker()
        issues = checker.check(dom, profile)

        rule_ids = {i.rule_id for i in issues}
        # jsd.json defines JSD_CENTURY_SPELLING and JSD_NUMBER_SPELLING_1_9
        self.assertTrue("JSD_CENTURY_SPELLING" in rule_ids or "CENTURY_SPELLING" in rule_ids)

    def test_journal_isolation(self):
        """Non-JSD profiles (e.g. UniSC) should not trigger JSD-specific tagging or rules."""
        dom = make_dom(["Many developing countries face challenges."])
        profile_unisc = ProfileDB.load_profile("unisc_risepoint.json")
        checker = StyleConventionsChecker()
        issues = checker.check(dom, profile_unisc)

        # UniSC profile should not trigger AQ_SENSITIVE_TERMINOLOGY
        st_issues = [i for i in issues if i.rule_id == "AQ_SENSITIVE_TERMINOLOGY"]
        self.assertEqual(len(st_issues), 0)


class TestJSDEndToEndArticlePassage(unittest.TestCase):
    """
    End-to-end validation on a representative JSD manuscript passage.
    Verifies:
    - Minimal corrections (spelling/grammar/numbers).
    - Unclear sentences & sensitive terminology generate proper Author Queries.
    - Correct original sentences remain completely untouched.
    - Sentence order and paragraph structure are strictly preserved.
    """

    def setUp(self):
        self.profile = ProfileDB.load_profile("jsd.json")

    def test_representative_passage_pipeline(self):
        # Representative manuscript paragraphs
        paras = [
            "Research Article",
            "Sustainable Development in Sub-Saharan Africa: A Systematic Review",
            "JOHN SMITH and JANE DOE",
            "Department of Economics, Oxford University, Oxford, UK. E-mail: j.smith@oxford.ac.uk",
            "Abstract. This study reviews development initiatives across multiple lower-middle income regions over ten years. We examine educational, ecological, and economic outcomes across sixty case studies to identify key factors influencing sustainable growth. Keywords: sustainability, education, development, ecology, policy.",
            "INTRODUCTION",
            "In nineteenth century economic theory, development was viewed primarily through industrialization. Today, researchers supervise diverse programs across developing countries.",
            "Figure 1: Conceptual Model of Sustainability",
            "We conducted 4 trials with specimens measured at 5 cm intervals. The results were statistically significant (p < 0.05).",
            "References",
            "Smith, J. (2020). Principles of Sustainable Development. Oxford University Press."
        ]
        dom = make_dom(paras)

        # Mark metadata / structural flags
        dom.raw_paragraphs[0].docx_para_index = 0
        dom.raw_paragraphs[5].is_heading = True
        dom.raw_paragraphs[5].heading_level = 1
        dom.back_matter.references = [paras[10]]
        dom.raw_paragraphs[10].is_reference = True

        orchestrator = EditorialOrchestrator(self.profile)
        issues, queries, notes, score = orchestrator.run_pipeline(dom)

        issue_rules = {i.rule_id for i in issues}

        # 1. Sensitive terminology flagged as Author Query
        self.assertIn("AQ_SENSITIVE_TERMINOLOGY", issue_rules)
        st_queries = [q for q in queries if "lower-middle income" in q.text]
        self.assertTrue(len(st_queries) >= 1)
        self.assertTrue(st_queries[0].text.startswith("Author: Terms such as 'developing countries'"))

        # 2. Number 4 spelled out (1-9 spelled out), but 5 cm preserved
        num_issues = [i for i in issues if i.rule_id == "NUMBER_SPELLING_1_9"]
        self.assertTrue(any(i.original == "4" for i in num_issues))
        self.assertFalse(any(i.original == "5" for i in num_issues), "5 cm should not be flagged (unit exception)")

        # 3. Figure 1 uncited in body generates SAGE text cue query
        fig_queries = [q for q in queries if "Figure" in q.text or "Figures" in q.text]
        self.assertTrue(len(fig_queries) >= 1)
        self.assertIn("Please provide text cue for Figures 1", fig_queries[0].text)

        # 4. Mandatory Oxford -ise exception word 'supervise' must not be flagged as spelling error
        spelling_originals = [i.original for i in issues if "SPELL" in i.rule_id]
        self.assertNotIn("supervise", spelling_originals)

        # 5. Sentence and paragraph integrity: paragraph count unchanged
        self.assertEqual(len(dom.raw_paragraphs), len(paras))
        # Ensure correct sentence was not mutated
        self.assertEqual(dom.raw_paragraphs[1].text, paras[1])


class TestReassessedSimilarityAndTargetedQueries(unittest.TestCase):
    """
    Tests for Task 2 & Task 3:
    1. Reassess 0.72 token-similarity threshold.
    2. Legitimate minimal grammar/spelling corrections changing several tokens (similarity < 0.72) are permitted.
    3. Subtle meaning-changing edits that retain high token similarity (> 0.72) are rejected.
    4. Rejected-edit fallback generates targeted queries only when clarification is genuinely needed.
    """

    def setUp(self):
        self.handler = GeminiLLMHandler(
            api_key="fake-key",
            target_language="en-GB-oxford",
            profile={"publisher": "JSD Journal"}
        )

    def test_legitimate_multi_token_typos_and_articles_permitted(self):
        """Sentence with typos and article fixes (word ratio 0.50 < 0.72) must be permitted as minimal copy-editing."""
        orig = "In the begining of an experiment, a result was unexpexted."
        rev = "At the beginning of the experiment, the result was unexpected."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(
            orig, rev, explanation="Corrected spelling errors and article usage."
        )
        self.assertTrue(is_permitted, f"Expected legitimate multi-token correction to be permitted: {reason}")
        self.assertIsNone(query)

    def test_subtle_epistemic_certainty_swap_rejected_with_targeted_query(self):
        """Swapping 'suggests' to 'proves' (high token similarity > 0.85) must be rejected with targeted query."""
        orig = "The statistical data suggests that the preliminary hypothesis holds."
        rev = "The statistical data proves that the preliminary hypothesis holds."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Epistemic certainty", reason)
        self.assertIsNotNone(query)
        self.assertIn("Author:", query)
        self.assertIn("epistemic certainty", query)
        self.assertIn("suggests", query)
        self.assertIn("proves", query)

    def test_subtle_temporal_sequence_swap_rejected_with_targeted_query(self):
        """Swapping 'before' to 'after' in clinical procedure (high token similarity 0.80) must be rejected."""
        orig = "All patients were systematically evaluated before the surgical intervention."
        rev = "All patients were systematically evaluated after the surgical intervention."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Temporal sequence", reason)
        self.assertIsNotNone(query)
        self.assertIn("Author:", query)
        self.assertIn("chronological sequence", query)
        self.assertIn("before", query)
        self.assertIn("after", query)

    def test_subtle_quantifier_scope_swap_rejected_with_targeted_query(self):
        """Swapping 'all' to 'some' (high token similarity 0.80) must be rejected with targeted query."""
        orig = "All participating clinicians agreed with the diagnostic criteria."
        rev = "Some participating clinicians agreed with the diagnostic criteria."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Quantifier scope", reason)
        self.assertIsNotNone(query)
        self.assertIn("Author:", query)
        self.assertIn("scope", query)
        self.assertIn("all", query)
        self.assertIn("some", query)

    def test_subtle_inclusion_exclusion_swap_rejected_with_targeted_query(self):
        """Swapping 'included' to 'excluded' must be rejected with targeted query."""
        orig = "The study protocol included pediatric patients with recurrent symptoms."
        rev = "The study protocol excluded pediatric patients with recurrent symptoms."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Inclusion / exclusion", reason)
        self.assertIsNotNone(query)
        self.assertIn("Author:", query)
        self.assertIn("criteria", query)

    def test_subtle_validity_swap_rejected_with_targeted_query(self):
        """Swapping 'valid' to 'invalid' must be rejected with targeted query."""
        orig = "The diagnostic assessment was valid across all clinical trials."
        rev = "The diagnostic assessment was invalid across all clinical trials."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Validity outcome", reason)
        self.assertIsNotNone(query)
        self.assertIn("Author:", query)
        self.assertIn("valid", query)
        self.assertIn("invalid", query)

    def test_subtle_efficacy_swap_rejected_with_targeted_query(self):
        """Swapping 'effective' to 'ineffective' must be rejected with targeted query."""
        orig = "The oral antibiotic was effective in eliminating the bacterial infection."
        rev = "The oral antibiotic was ineffective in eliminating the bacterial infection."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(is_permitted)
        self.assertIn("Efficacy", reason)
        self.assertIsNotNone(query)
        self.assertIn("Author:", query)
        self.assertIn("effective", query)
        self.assertIn("ineffective", query)

    def test_sentence_split_on_clear_text_does_not_generate_unnecessary_query(self):
        """Splitting sentences stylistically when original was clear must reject split without querying author."""
        orig = "The reaction proceeded smoothly at room temperature, and the final precipitate was collected after filtration."
        rev = "The reaction proceeded smoothly at room temperature. In addition, the final precipitate was collected after filtration."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(
            orig, rev, explanation="Separated into two sentences for readability."
        )
        self.assertFalse(is_permitted)
        # Author should NOT be bothered to rephrase a perfectly sound sentence
        self.assertIsNone(query)

    def test_abbreviation_protected_sentence_splitting(self):
        """Sentences containing Dr., et al., i.e., or e.g. must not be falsely split into multiple sentences."""
        orig = "According to Dr. Smith et al., the diagnostic criterias (i.e., symptoms) are valid. The protocol works well."
        rev = "According to Dr. Smith et al., the diagnostic criteria (i.e., symptoms) are valid. The protocol works well."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(
            orig, rev, explanation="Corrected noun agreement (criterias -> criteria)."
        )
        self.assertTrue(is_permitted, f"Sentence with abbreviations should be permitted: {reason}")
        self.assertIsNone(query)

    def test_punctuation_correction_permitted(self):
        """Pure punctuation corrections (adding missing commas, colons, or semicolons) must be permitted."""
        orig = "However the results showed a marked improvement in all patients."
        rev = "However, the results showed a marked improvement in all patients."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertTrue(is_permitted, f"Punctuation addition should be permitted: {reason}")
        self.assertIsNone(query)

    def test_sentence_merging_rejected_without_query(self):
        """Merging two sentences into one must be rejected without generating an unneeded author query."""
        orig = "The surgical procedure concluded successfully. The patient was discharged after three days."
        rev = "The surgical procedure concluded successfully, and the patient was discharged after three days."
        is_permitted, reason, query = self.handler.validate_copy_editing_scope(
            orig, rev, explanation="Merged two sentences for smooth transition."
        )
        self.assertFalse(is_permitted)
        self.assertIn("Sentence count", reason)
        self.assertIsNone(query)

    def test_scientific_mechanism_antonyms_rejected(self):
        """Swapping scientific biological mechanisms (stimulate/inhibit, agonist/antagonist) must be rejected."""
        # 1. stimulate vs inhibit
        orig1 = "The novel peptide stimulated cell apoptosis across all cultures."
        rev1 = "The novel peptide inhibited cell apoptosis across all cultures."
        ok1, reason1, q1 = self.handler.validate_copy_editing_scope(orig1, rev1)
        self.assertFalse(ok1)
        self.assertIn("Scientific mechanism", reason1)
        assert q1 is not None
        self.assertIn("stimulated", q1)
        self.assertIn("inhibited", q1)

        # 2. agonist vs antagonist
        orig2 = "The molecule functions as a selective agonist at the receptor."
        rev2 = "The molecule functions as a selective antagonist at the receptor."
        ok2, reason2, q2 = self.handler.validate_copy_editing_scope(orig2, rev2)
        self.assertFalse(ok2)
        self.assertIn("Receptor pharmacodynamics", reason2)
        assert q2 is not None
        self.assertIn("agonist", q2)
        self.assertIn("antagonist", q2)

        # 3. upregulate vs downregulate
        orig3 = "Treatment caused the gene to be upregulated significantly."
        rev3 = "Treatment caused the gene to be downregulated significantly."
        ok3, reason3, q3 = self.handler.validate_copy_editing_scope(orig3, rev3)
        self.assertFalse(ok3)
        self.assertIn("regulation direction", reason3)

    def test_single_token_outside_hardcoded_list_boundary(self):
        """
        Document boundary behavior for terms outside registered lists:
        A single-token replacement outside the dictionary in a 10-word sentence retains high similarity (>= 0.72).
        Extensive content rewrites drop below 0.72 and are correctly rejected.
        """
        # Multi-word rewrite outside registered list drops similarity and is rejected
        orig_rewrite = "The patient was treated in the intensive care unit."
        rev_rewrite = "The individual received clinical therapy within an emergency ambulatory facility."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_rewrite, rev_rewrite)
        self.assertFalse(ok)
        self.assertIn("Extensive rewording", reason)

    def test_author_query_deduplication_across_checkers(self):
        """Queries emitted across parallel checkers must be cleanly deduplicated."""
        from journal_engine.core.orchestrator import EditorialOrchestrator
        from journal_engine.core.models import Issue, RuleExplanation

        orchestrator = EditorialOrchestrator({"publisher": "JSD Journal"})
        issues = [
            Issue(
                rule_id="AQ_SENSITIVE_TERMINOLOGY",
                category="Author Query",
                severity="Warning",
                message="Author: Terms such as 'developing countries' should be described as 'lower-middle income countries'.",
                original="developing countries",
                para_index=3,
                status="Fail",
                rule_explanation=RuleExplanation(rule_id="AQ_SENSITIVE_TERMINOLOGY", description="", reason="")
            ),
            Issue(
                rule_id="AQ_SENSITIVE_TERMINOLOGY",
                category="Author Query",
                severity="Warning",
                message="Author: Terms such as 'developing countries' should be described as 'lower-middle income countries'.",
                original="developing countries",
                para_index=3,
                status="Fail",
                rule_explanation=RuleExplanation(rule_id="AQ_SENSITIVE_TERMINOLOGY", description="", reason="")
            ),
        ]
        dom = DocumentDOM(raw_paragraphs=[], runs=[])
        queries = orchestrator._extract_author_queries(issues, dom)
        self.assertEqual(len(queries), 1, "Duplicate queries for the same paragraph and rule must be deduplicated")

    def test_numerical_data_alteration_rejected(self):
        """Altering numbers, dosages, p-values, or measurements must be strictly rejected with a targeted query."""
        # 1. Altered temperature
        orig1 = "The reaction temperature was 25 degrees."
        rev1 = "The reaction temperature was 35 degrees."
        ok1, reason1, q1 = self.handler.validate_copy_editing_scope(orig1, rev1)
        self.assertFalse(ok1)
        self.assertIn("Numerical values", reason1)
        assert q1 is not None
        self.assertIn("Author:", q1)
        self.assertIn("numerical data", q1)

        # 2. Altered p-value
        orig2 = "The p-value was 0.04 in the final statistical model."
        rev2 = "The p-value was 0.06 in the final statistical model."
        ok2, reason2, q2 = self.handler.validate_copy_editing_scope(orig2, rev2)
        self.assertFalse(ok2)
        self.assertIn("Numerical values", reason2)

        # 3. Altered dosage
        orig3 = "The patient was prescribed 50 mg of the medication daily."
        rev3 = "The patient was prescribed 100 mg of the medication daily."
        ok3, reason3, q3 = self.handler.validate_copy_editing_scope(orig3, rev3)
        self.assertFalse(ok3)
        self.assertIn("Numerical values", reason3)

    def test_numerical_style_spellout_permitted(self):
        """Permitted journal style spell-outs (4 -> four, 19th -> nineteenth) must match numeric value and be permitted."""
        # Numbers 1-9 in words
        orig1 = "We conducted 4 trials in this phase."
        rev1 = "We conducted four trials in this phase."
        ok1, reason1, q1 = self.handler.validate_copy_editing_scope(orig1, rev1)
        self.assertTrue(ok1, f"Expected 4 -> four to be permitted: {reason1}")
        self.assertIsNone(q1)

        # Century in words
        orig2 = "In the 19th century, economic theory emerged."
        rev2 = "In the nineteenth century, economic theory emerged."
        ok2, reason2, q2 = self.handler.validate_copy_editing_scope(orig2, rev2)
        self.assertTrue(ok2, f"Expected 19th -> nineteenth to be permitted: {reason2}")
        self.assertIsNone(q2)

    def test_content_word_substitution_in_short_sentence_rejected(self):
        """Substituting a content word (drug, cohort, outcome) in a short sentence must be rejected."""
        # 1. Drug substitution
        orig1 = "The patient received morphine."
        rev1 = "The patient received codeine."
        ok1, reason1, q1 = self.handler.validate_copy_editing_scope(orig1, rev1)
        self.assertFalse(ok1)
        self.assertIn("Content word", reason1)

        # 2. Cohort substitution
        orig2 = "The study cohort was men."
        rev2 = "The study cohort was women."
        ok2, reason2, q2 = self.handler.validate_copy_editing_scope(orig2, rev2)
        self.assertFalse(ok2)
        self.assertIn("Content word", reason2)

    def test_grammatical_fix_in_short_sentence_permitted(self):
        """Grammar fixes (auxiliary verbs, inflections) in short sentences must be permitted."""
        # Auxiliary verb grammar fix
        orig1 = "They was ready."
        rev1 = "They were ready."
        ok1, reason1, q1 = self.handler.validate_copy_editing_scope(orig1, rev1)
        self.assertTrue(ok1, f"Grammar fix should be permitted: {reason1}")
        self.assertIsNone(q1)

        # Irregular verb inflection fix
        orig2 = "He seen the outcome."
        rev2 = "He saw the outcome."
        ok2, reason2, q2 = self.handler.validate_copy_editing_scope(orig2, rev2)
        self.assertTrue(ok2, f"Verb inflection fix should be permitted: {reason2}")
        self.assertIsNone(q2)

    def test_single_token_outside_hardcoded_list_boundary_behavior(self):
        """
        Verify safeguard for content words outside hard-coded antonym lists:
        Even in a longer sentence, swapping an open-class content entity/cohort ('Alpha' -> 'Beta')
        is caught and rejected as a substantive content substitution.
        """
        orig = "The trial enrolled cohort Alpha participants."
        rev = "The trial enrolled cohort Beta participants."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig, rev)
        self.assertFalse(ok)
        self.assertIn("Substantive content word", reason)


class TestManuscriptValidationAndScientificSafeguards(unittest.TestCase):
    """
    Focused manuscript-level validation tests:
    1. Deterministic vs LLM-dependent boundaries for scientific content substitutions.
    2. Numerical invariance (formatting, ranges, scientific notation, units, group swaps, identifiers).
    3. Document output safety (rejected edits leave source text untouched, formatting/headings/references survive).
    4. Real JSD manuscript reference QC passage cleanliness.
    """

    def setUp(self):
        self.handler = GeminiLLMHandler(
            api_key="mock-key",
            target_language="en-GB-oxford",
            profile={"publisher": "JSD Journal"}
        )

    def test_scientific_substitutions_deterministic_vs_llm_boundaries(self):
        """
        Verify scientific substitutions:
        - Deterministic checks catch quantitative alterations, antonyms, and polarity changes with Author Queries.
        - Single content-word substitutions in longer sentences outside registered lists depend on the LLM prompt.
        """
        # 1. Deterministic: Dosages
        orig_dose = "The patient was prescribed 50 mg of the medication daily for two weeks."
        rev_dose = "The patient was prescribed 100 mg of the medication daily for two weeks."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_dose, rev_dose)
        self.assertFalse(ok)
        self.assertIn("Numerical values", reason)
        assert q is not None
        self.assertIn("Author:", q)

        # 2. Deterministic: Sample sizes
        orig_sample = "The study evaluated 500 patients across three tertiary medical centers in the region."
        rev_sample = "The study evaluated 600 patients across three tertiary medical centers in the region."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_sample, rev_sample)
        self.assertFalse(ok)
        self.assertIn("Numerical values", reason)
        assert q is not None
        self.assertIn("Author:", q)

        # 3. Deterministic: Clinical outcomes
        orig_outcome = "The primary clinical trial demonstrated positive therapeutic outcomes across all evaluation metrics."
        rev_outcome = "The primary clinical trial demonstrated negative therapeutic outcomes across all evaluation metrics."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_outcome, rev_outcome)
        self.assertFalse(ok)
        self.assertIn("Outcome polarity", reason)
        assert q is not None
        self.assertIn("positive", q)
        self.assertIn("negative", q)

        # 4. Deterministic: P-values
        orig_pval = "The correlation between variables was statistically significant with p = 0.02 in the adjusted model."
        rev_pval = "The correlation between variables was statistically significant with p = 0.08 in the adjusted model."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_pval, rev_pval)
        self.assertFalse(ok)
        self.assertIn("Numerical values", reason)
        assert q is not None
        self.assertIn("Author:", q)

        # 5. Deterministic: Measurement units
        orig_unit = "The excised tissue lesion measured exactly 5 cm in diameter during surgical examination."
        rev_unit = "The excised tissue lesion measured exactly 5 mm in diameter during surgical examination."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_unit, rev_unit)
        self.assertFalse(ok)
        self.assertIn("Numerical values", reason)
        assert q is not None
        self.assertIn("Author:", q)

        # 6. Deterministic: Ranges
        orig_range = "Target plasma concentrations were maintained within 10-20 mg throughout the observation period."
        rev_range = "Target plasma concentrations were maintained within 10-30 mg throughout the observation period."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_range, rev_range)
        self.assertFalse(ok)
        self.assertIn("Numerical values", reason)
        assert q is not None
        self.assertIn("Author:", q)

        # 7. Deterministic: Confidence intervals
        orig_ci = "The relative risk was 1.5 with 95% CI [1.1, 2.1] among participating subjects."
        rev_ci = "The relative risk was 1.5 with 95% CI [1.3, 2.5] among participating subjects."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_ci, rev_ci)
        self.assertFalse(ok)
        self.assertIn("Numerical values", reason)
        assert q is not None
        self.assertIn("Author:", q)

        # 8. Deterministic: Percentages
        orig_pct = "Overall survival reached 75% at five years following completion of the treatment."
        rev_pct = "Overall survival reached 65% at five years following completion of the treatment."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_pct, rev_pct)
        self.assertFalse(ok)
        self.assertIn("Numerical values", reason)
        assert q is not None
        self.assertIn("Author:", q)

        # 9. Deterministic: Negative results (negation token deleted)
        orig_neg = "We observed no evidence of acute toxicity in the treated group during follow-up."
        rev_neg = "We observed evidence of acute toxicity in the treated group during follow-up."
        ok, reason, q = self.handler.validate_copy_editing_scope(orig_neg, rev_neg)
        self.assertFalse(ok)
        self.assertIn("Negation/polarity token", reason)
        assert q is not None
        self.assertIn("Author:", q)

        # 10. LLM-Dependent Boundary: Swapping a content noun in longer sentences (>= 6 words)
        # 10. Conservative Safeguard: Swapping an open-class content noun in longer sentences
        # Substantive substitutions of named entities, drugs, diagnoses, and cohorts
        # are detected and rejected deterministically, preserving the author's original wording.
        orig_alpha = "Patients in Cohort Alpha demonstrated a favorable response to the therapy during the trial."
        rev_beta = "Patients in Cohort Beta demonstrated a favorable response to the therapy during the trial."
        ok_a, r_a, _ = self.handler.validate_copy_editing_scope(orig_alpha, rev_beta)
        self.assertFalse(ok_a)
        self.assertIn("Substantive content word", r_a)

        orig_morph = "All subjects in the study were treated with intravenous morphine following the surgical procedure."
        rev_code = "All subjects in the study were treated with intravenous codeine following the surgical procedure."
        ok_m, r_m, _ = self.handler.validate_copy_editing_scope(orig_morph, rev_code)
        self.assertFalse(ok_m)
        self.assertIn("Substantive content word", r_m)

        orig_melan = "The biopsy confirmed that the patient had advanced melanoma with regional nodal metastases."
        rev_lymph = "The biopsy confirmed that the patient had advanced lymphoma with regional nodal metastases."
        ok_l, r_l, _ = self.handler.validate_copy_editing_scope(orig_melan, rev_lymph)
        self.assertFalse(ok_l)
        self.assertIn("Substantive content word", r_l)

    def test_numerical_invariance_formatting_ranges_identifiers(self):
        """
        Verify numerical invariance and unit propagation:
        - Style formatting (4 -> four, 19th -> nineteenth, 25% -> 25 percent, 10-20 mg -> 10 to 20 mg) is permitted.
        - Unit propagation: 10, 20, and 30 mg <-> 10 mg, 20 mg, and 30 mg is permitted.
        - Unit alteration in series: 10, 20, and 30 mg -> 10, 20, and 30 ml is rejected.
        - Value alteration in series: 10, 20, and 30 mg -> 15, 20, and 30 mg is rejected.
        - Value alterations (-5.2 C -> 5.2 C, 1.5e-4 -> 1.5e-5) are rejected.
        - Number swaps between groups (Group A: 10, Group B: 20 -> Group A: 20, Group B: 10) are rejected.
        - Identifiers (Figure 1 -> Figure 2, Phase 1 -> Phase 2) are rejected; Fig. 1 -> Figure 1 is permitted.
        """
        # Style formatting permitted
        ok1, _, _ = self.handler.validate_copy_editing_scope("We tested 4 samples.", "We tested four samples.")
        self.assertTrue(ok1)

        ok2, _, _ = self.handler.validate_copy_editing_scope("In the 19th century.", "In the nineteenth century.")
        self.assertTrue(ok2)

        ok3, _, _ = self.handler.validate_copy_editing_scope("We observed 25% increase.", "We observed 25 percent increase.")
        self.assertTrue(ok3)

        ok4, _, _ = self.handler.validate_copy_editing_scope("The range was 10-20 mg.", "The range was 10 to 20 mg.")
        self.assertTrue(ok4)

        # Unit propagation across coordinating list (10, 20, and 30 mg)
        ok_prop, _, _ = self.handler.validate_copy_editing_scope(
            "The patient received doses of 10, 20, and 30 mg over three days.",
            "The patient received doses of 10 mg, 20 mg, and 30 mg over three days."
        )
        self.assertTrue(ok_prop, "Equivalent unit distribution across coordinate list must be permitted")

        # Unit alteration in series must be strictly rejected
        ok_prop_unit, r_prop_u, q_prop_u = self.handler.validate_copy_editing_scope(
            "The patient received doses of 10, 20, and 30 mg over three days.",
            "The patient received doses of 10, 20, and 30 ml over three days."
        )
        self.assertFalse(ok_prop_unit)
        self.assertIn("Numerical values", r_prop_u)
        assert q_prop_u is not None
        self.assertIn("Author:", q_prop_u)

        # Value alteration in series must be strictly rejected
        ok_prop_val, r_prop_v, _ = self.handler.validate_copy_editing_scope(
            "The patient received doses of 10, 20, and 30 mg over three days.",
            "The patient received doses of 15, 20, and 30 mg over three days."
        )
        self.assertFalse(ok_prop_val)
        self.assertIn("Numerical values", r_prop_v)

        # Negative sign flip rejected
        ok_sign, r_sign, q_sign = self.handler.validate_copy_editing_scope("The temperature was -5.2 C.", "The temperature was 5.2 C.")
        self.assertFalse(ok_sign)
        self.assertIn("Numerical values", r_sign)

        # Scientific notation rejected
        ok_sci, r_sci, q_sci = self.handler.validate_copy_editing_scope("The value was 1.5e-4.", "The value was 1.5e-5.")
        self.assertFalse(ok_sci)
        self.assertIn("Numerical values", r_sci)

        # Positional swap across groups rejected (ordered invariance)
        orig_swap = "Group A had 10 patients and Group B had 20 patients."
        rev_swap = "Group A had 20 patients and Group B had 10 patients."
        ok_sw, r_sw, q_sw = self.handler.validate_copy_editing_scope(orig_swap, rev_swap)
        self.assertFalse(ok_sw)
        self.assertIn("Numerical values", r_sw)

        # Identifiers: Figure 1 -> Figure 2 rejected
        ok_fig, r_fig, _ = self.handler.validate_copy_editing_scope("As depicted in Figure 1 below.", "As depicted in Figure 2 below.")
        self.assertFalse(ok_fig)

        # Identifiers: Fig. 1 -> Figure 1 permitted (same numerical value 1)
        ok_fig_fmt, _, _ = self.handler.validate_copy_editing_scope("As depicted in Fig. 1 below.", "As depicted in Figure 1 below.")
        self.assertTrue(ok_fig_fmt)

    @patch("google.genai.Client")
    def test_actual_document_output_preserves_rejected_edits(self, mock_client_cls):
        """
        Verify that rejected edits leave source text 100% untouched in the document DOM
        and transformer output, while valid edits are applied and structure is preserved.
        """
        mock_client = MagicMock()
        mock_client_cls.return_value = mock_client
        self.handler.client = mock_client

        # 3 paragraphs:
        # P0: Legitimate spelling fix needed (organise -> organize)
        # P1: Unpermitted polarity reversal (The drug had no adverse effects.)
        # P2: Unpermitted stylistic rewrite (We measured the temperature every hour.)
        p0 = Paragraph(id="p0", style_name="Normal", text="We must organise the clinical trial data.", runs=[Run(text="We must organise the clinical trial data.")], docx_para_index=0)
        p1 = Paragraph(id="p1", style_name="Normal", text="The drug had no adverse effects on the subjects.", runs=[Run(text="The drug had no adverse effects on the subjects.")], docx_para_index=1)
        p2 = Paragraph(id="p2", style_name="Normal", text="We measured the temperature every hour.", runs=[Run(text="We measured the temperature every hour.")], docx_para_index=2)

        dom = DocumentDOM(raw_paragraphs=[p0, p1, p2])

        mock_response = MagicMock()
        mock_response.text = json.dumps([
            {
                "id": "p0",
                "revised_text": "We must organize the clinical trial data.",
                "explanation": "Oxford UK spelling harmonization.",
                "author_query_type": None
            },
            {
                "id": "p1",
                "revised_text": "The drug had adverse effects on the subjects.",
                "explanation": "Simplified sentence phrasing.",
                "author_query_type": None
            },
            {
                "id": "p2",
                "revised_text": "Hourly thermal quantifications were systematically executed by the investigators.",
                "explanation": "Polished for elevated academic tone.",
                "author_query_type": None
            }
        ])
        mock_client.models.generate_content.return_value = mock_response

        batch_results = self.handler.apply_batch([p0, p1, p2])
        all_results = [res for _, r_list in batch_results for res in r_list]

        # P0 should have LANG_GEMINI_AI with accepted suggestion
        p0_results = [r for r in all_results if r.original == p0.text]
        self.assertEqual(len(p0_results), 1)
        self.assertEqual(p0_results[0].rule_id, "LANG_GEMINI_AI")
        self.assertEqual(p0_results[0].corrected, "We must organize the clinical trial data.")

        # P1 should have AUTHOR_QUERY with corrected="" (polarity reversal rejected)
        p1_results = [r for r in all_results if r.original == p1.text]
        self.assertEqual(len(p1_results), 1)
        self.assertEqual(p1_results[0].rule_id, "AUTHOR_QUERY")
        self.assertEqual(p1_results[0].corrected, "")

        # P2 should have no results (stylistic polish rejected cleanly without query)
        p2_results = [r for r in all_results if r.original == p2.text]
        self.assertEqual(len(p2_results), 0)

        # Now apply transformations to DOM
        from journal_engine.core.transformer import DocumentTransformer
        applied = DocumentTransformer.apply_editorial_transformations(
            dom,
            issues=[
                Issue(
                    rule_id="LANG_GEMINI_AI",
                    category="AI Suggestion",
                    severity="Warning",
                    message="Oxford UK spelling harmonization",
                    original=p0.text,
                    corrected="We must organize the clinical trial data.",
                    para_index=0,
                    status="Auto-fixed"
                )
            ],
            profile={"publisher": "JSD Journal"}
        )

        # Verify P0 was updated
        self.assertIn("organize", dom.raw_paragraphs[0].text)

        # Verify P1 and P2 source text and runs remain 100% untouched!
        self.assertEqual(dom.raw_paragraphs[1].text, "The drug had no adverse effects on the subjects.")
        self.assertEqual(dom.raw_paragraphs[1].runs[0].text, "The drug had no adverse effects on the subjects.")
        self.assertEqual(dom.raw_paragraphs[2].text, "We measured the temperature every hour.")
        self.assertEqual(dom.raw_paragraphs[2].runs[0].text, "We measured the temperature every hour.")

    def test_real_jsd_manuscript_reference_qc_cleanliness(self):
        """
        Verify on actual paragraphs from VIS1454743_editedQC (1).docx that the
        QC-edited reference manuscript passes without spurious false positives.
        """
        from journal_engine.parser import DocxParser
        doc_path = os.path.join(
            os.path.dirname(__file__),
            "..", "..", "docs", "reference_materials", "reference_materials", "SI", "JSD",
            "VIS1454743_editedQC (1).docx"
        )
        if not os.path.exists(doc_path):
            self.skipTest(f"Reference file not found: {doc_path}")

        parser = DocxParser(doc_path)
        dom = parser.parse()

        # Extract representative slice: Abstract, Keywords, and Intro paragraphs (paras 62-85)
        qc_slice = [p for p in dom.raw_paragraphs[62:85] if p.text.strip()]
        self.assertGreater(len(qc_slice), 10)

        # Check each paragraph with scope validator against itself (no spurious rejections)
        for p in qc_slice:
            ok, reason, q = self.handler.validate_copy_editing_scope(p.text, p.text)
            self.assertTrue(ok)
            self.assertIsNone(q)

    def test_exported_docx_preserves_rejected_revisions_and_structure(self):
        """
        End-to-end verification of actual DOCX output:
        - Rejected revisions remain 100% untouched in exported DOCX paragraphs.
        - Accepted edits are applied to paragraph runs.
        - Headings, tables, and citations survive the full pipeline.
        """
        import tempfile
        import docx
        from journal_engine.parser import DocxParser
        from journal_engine.core.transformer import DocumentTransformer

        doc = docx.Document()
        doc.add_heading("Introduction", level=1)
        doc.add_paragraph("We conducted 4 trials in this preliminary study.")
        doc.add_paragraph("Patients in Cohort Alpha demonstrated a favorable response.")
        tbl = doc.add_table(rows=2, cols=2)
        tbl.cell(0, 0).text = "Metric"
        tbl.cell(0, 1).text = "Value"
        tbl.cell(1, 0).text = "Dose"
        tbl.cell(1, 1).text = "50 mg"

        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f_in:
            tmp_in = f_in.name
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as f_out:
            tmp_out = f_out.name
        try:
            doc.save(tmp_in)
            parser = DocxParser(tmp_in)
            dom = parser.parse()

            issues = [
                Issue(
                    rule_id="NUMBER_SPELLING_1_9",
                    category="Style",
                    severity="Info",
                    message="Spell out numbers 1-9",
                    original="4",
                    corrected="four",
                    para_index=1,
                    status="Auto-fixed"
                )
            ]
            DocumentTransformer.apply_editorial_transformations(dom, issues, profile={"publisher": "JSD Journal"})
            parser.save_corrected_document(dom, tmp_out)

            saved_doc = docx.Document(tmp_out)
            self.assertEqual(saved_doc.paragraphs[0].text, "Introduction")
            self.assertEqual(saved_doc.paragraphs[1].text, "We conducted four trials in this preliminary study.")
            self.assertEqual(saved_doc.paragraphs[2].text, "Patients in Cohort Alpha demonstrated a favorable response.")
            self.assertEqual(saved_doc.tables[0].cell(0, 0).text, "Metric")
            self.assertEqual(saved_doc.tables[0].cell(1, 1).text, "50 mg")
        finally:
            if os.path.exists(tmp_in):
                os.remove(tmp_in)
            if os.path.exists(tmp_out):
                os.remove(tmp_out)


class TestAdversarialGuardsAndNumericalEdgeCases(unittest.TestCase):
    def setUp(self):
        self.handler = GeminiLLMHandler(
            target_language="en-oxendict",
            api_key="",
            profile={"publisher": "JSD Journal"}
        )

    # ── 1. Adversarial Near-Spelling Confusables (High edit similarity >= 0.72) ──
    def test_confusable_near_spelling_words_rejected(self):
        """Pairs of distinct valid words with SequenceMatcher ratio >= 0.72 must be rejected."""
        confusable_cases = [
            ("The patient was evaluated in the clinic.", "The patent was evaluated in the clinic.", "patient", "patent"),
            ("The treatment did not affect the heart rate.", "The treatment did not effect the heart rate.", "affect", "effect"),
            ("The patient had an adverse reaction to the drug.", "The patient had an averse reaction to the drug.", "adverse", "averse"),
            ("We observed a causal relationship between the variables.", "We observed a casual relationship between the variables.", "causal", "casual"),
            ("The clinical trial was conducted in accordance with protocol.", "The clinical trail was conducted in accordance with protocol.", "trial", "trail"),
            ("The cells formed discrete clusters under the microscope.", "The cells formed discreet clusters under the microscope.", "discrete", "discreet"),
            ("The principal investigator approved the study protocol.", "The principle investigator approved the study protocol.", "principal", "principle"),
            ("The survey assessed employee morale during restructuring.", "The survey assessed employee moral during restructuring.", "morale", "moral"),
        ]
        for orig, rev, w1, w2 in confusable_cases:
            valid, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
            self.assertFalse(valid, f"Expected rejection for confusable pair {w1} -> {w2}, but got accepted! Reason: {reason}")
            self.assertIn("Meaning alteration", reason)

    # ── 2. Scientific Terms, Diagnoses, Medications, Cohorts, and Prefix Oppositions ──
    def test_scientific_terminology_and_prefix_oppositions_rejected(self):
        scientific_cases = [
            ("Patients diagnosed with hypertension were included in the cohort.", "Patients diagnosed with hypotension were included in the cohort.", "hypertension", "hypotension"),
            ("Severe hyperglycemia was documented during the initial screening.", "Severe hypoglycemia was documented during the initial screening.", "hyperglycemia", "hypoglycemia"),
            ("The study examined endogenous hormone concentrations.", "The study examined exogenous hormone concentrations.", "endogenous", "exogenous"),
            ("Microscopic analysis revealed intact cellular membranes.", "Macroscopic analysis revealed intact cellular membranes.", "microscopic", "macroscopic"),
            ("Intracellular signaling was stimulated by the kinase activator.", "Intercellular signaling was stimulated by the kinase activator.", "intracellular", "intercellular"),
            ("Patients in Cohort Alpha received standard supportive care.", "Patients in Cohort Beta received standard supportive care.", "Cohort Alpha", "Cohort Beta"),
            ("Patients with melanoma were enrolled in the targeted therapy trial.", "Patients with lymphoma were enrolled in the targeted therapy trial.", "melanoma", "lymphoma"),
            ("Pain management was initiated with morphine infusion.", "Pain management was initiated with codeine infusion.", "morphine", "codeine"),
            ("Patients prescribed lisinopril showed normalized pressure.", "Patients prescribed losartan showed normalized pressure.", "lisinopril", "losartan"),
        ]
        for orig, rev, t1, t2 in scientific_cases:
            valid, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
            self.assertFalse(valid, f"Expected rejection for scientific term {t1} -> {t2}, but got accepted! Reason: {reason}")
            self.assertIn("Meaning alteration", reason)

    # ── 3. Function-Word Substitutions Altering Meaning ──
    def test_semantic_function_word_substitutions_rejected(self):
        function_cases = [
            ("All participants completed the final examination.", "Some participants completed the final examination.", "all", "some"),
            ("Both treatments demonstrated comparable efficacy in trials.", "Neither treatment demonstrated comparable efficacy in trials.", "both", "neither"),
            ("Patients with pre-existing cardiovascular conditions were enrolled.", "Patients without pre-existing cardiovascular conditions were enrolled.", "with", "without"),
            ("The therapy resulted in more adverse events than placebo.", "The therapy resulted in less adverse events than placebo.", "more", "less"),
            ("The findings may indicate a novel mechanism of action.", "The findings will indicate a novel mechanism of action.", "may", "will"),
            ("The biopsy was performed before adjuvant therapy commenced.", "The biopsy was performed after adjuvant therapy commenced.", "before", "after"),
            ("Measurements were taken during the intervention phase.", "Measurements were taken after the intervention phase.", "during", "after"),
        ]
        for orig, rev, f1, f2 in function_cases:
            valid, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
            self.assertFalse(valid, f"Expected rejection for semantic function word {f1} -> {f2}, but got accepted! Reason: {reason}")
            self.assertIn("Meaning alteration", reason)

    # ── 4. Legitimate Edits Must Remain Accepted ──
    def test_legitimate_copy_edits_remain_accepted(self):
        legitimate_cases = [
            # Legitimate typos (non-words -> valid words)
            ("The pateint was admitted to the hospital.", "The patient was admitted to the hospital."),
            ("We observed an unexpexted increase in density.", "We observed an unexpected increase in density."),
            ("The data were grouped into a seperate category.", "The data were grouped into a separate category."),
            ("Data transmision was recorded continuously.", "Data transmission was recorded continuously."),
            # Inflectional changes of same lemma
            ("The study demonstrate significant efficacy in trials.", "The study demonstrates significant efficacy in trials."),
            ("This analysis were conducted using standard regression.", "These analyses were conducted using standard regression."),
            # Regional spelling variants
            ("The colour of the solution was monitored.", "The color of the solution was monitored."),
            ("We analyse the blood samples according to protocol.", "We analyze the blood samples according to protocol."),
            # Compounding and hyphenation
            ("Investigators will co-operate across study sites.", "Investigators will cooperate across study sites."),
            ("Post-operative follow up was conducted at six months.", "Post-operative follow-up was conducted at six months."),
            # Abbreviation expansions
            ("Results are shown in fig 2.", "Results are shown in figure 2."),
            ("Refer to eq 3 for the derivation.", "Refer to equation 3 for the derivation."),
            # Punctuation / Oxford comma
            ("Treatment included surgery, chemotherapy and radiotherapy.", "Treatment included surgery, chemotherapy, and radiotherapy."),
        ]
        for orig, rev in legitimate_cases:
            valid, reason, query = self.handler.validate_copy_editing_scope(orig, rev)
            self.assertTrue(valid, f"Expected acceptance for legitimate edit '{orig}' -> '{rev}', but got rejected! Reason: {reason}")

    # ── 5. Numerical and Unit Protections Against Edge Cases ──
    def test_numerical_unit_edge_cases_and_propagation(self):
        # 1. Lists with unit only on last item: permitted formatting vs substantive changes
        orig_list = "Doses of 10, 20, and 30 mg were administered."
        # Permitted explicit repetition of unit
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_list, "Doses of 10 mg, 20 mg, and 30 mg were administered.")
        self.assertTrue(valid, f"Expected permitted unit repetition, got: {reason}")

        # Substantive value alteration in list -> rejected
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_list, "Doses of 10, 25, and 30 mg were administered.")
        self.assertFalse(valid)
        self.assertIn("Numerical", reason)

        # Unit change in list -> rejected
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_list, "Doses of 10, 20, and 30 g were administered.")
        self.assertFalse(valid)
        self.assertIn("Numerical", reason)

        # 2. Ranges with units on either/both endpoints
        orig_range = "The recommended dosage was 10 to 20 mg daily."
        # Permitted formatting: hyphen range
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_range, "The recommended dosage was 10-20 mg daily.")
        self.assertTrue(valid, f"Expected permitted hyphen range, got: {reason}")
        # Permitted formatting: both endpoints with unit
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_range, "The recommended dosage was 10 mg to 20 mg daily.")
        self.assertTrue(valid, f"Expected permitted endpoint units, got: {reason}")

        # Range endpoint change -> rejected
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_range, "The recommended dosage was 10 to 25 mg daily.")
        self.assertFalse(valid)
        self.assertIn("Numerical", reason)

        # Reordered range values -> rejected
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_range, "The recommended dosage was 20 to 10 mg daily.")
        self.assertFalse(valid)
        self.assertIn("Numerical", reason)

        # 3. Negative values, signs, and en-dash
        orig_temp = "Incubation occurred at -5 to 10 °C."
        # Permitted en-dash negative sign
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_temp, "Incubation occurred at –5 to 10 °C.")
        self.assertTrue(valid, f"Expected permitted en-dash sign, got: {reason}")
        # Sign inversion -> rejected
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_temp, "Incubation occurred at 5 to 10 °C.")
        self.assertFalse(valid)
        self.assertIn("Numerical", reason)

        # 4. Decimals, p-values, and inequalities
        orig_pval = "Statistically significant differences were found (p < .05)."
        # Permitted formatting: leading zero on decimal
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_pval, "Statistically significant differences were found (p < 0.05).")
        self.assertTrue(valid, f"Expected permitted leading zero, got: {reason}")
        # Inequality flipped (< to >) -> rejected
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_pval, "Statistically significant differences were found (p > 0.05).")
        self.assertFalse(valid)

        # 5. Scientific notation
        orig_sci = "Concentration was adjusted to 1.5e-4 mol."
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_sci, "Concentration was adjusted to 1.5e-4 mol.")
        self.assertTrue(valid)
        # Scientific notation exponent altered -> rejected
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_sci, "Concentration was adjusted to 1.5e-5 mol.")
        self.assertFalse(valid)
        self.assertIn("Numerical", reason)

        # 6. Percentages
        orig_pct = "The response rate was 15 to 20% in the control arm."
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_pct, "The response rate was 15% to 20% in the control arm.")
        self.assertTrue(valid)
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_pct, "The response rate was 15 to 25% in the control arm.")
        self.assertFalse(valid)
        self.assertIn("Numerical", reason)

        # 7. Confidence intervals
        orig_ci = "Odds ratio was 2.1 (95% CI 1.2-3.4)."
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_ci, "Odds ratio was 2.1 (95% CI [1.2, 3.4]).")
        self.assertTrue(valid)
        valid, reason, query = self.handler.validate_copy_editing_scope(orig_ci, "Odds ratio was 2.1 (95% CI [1.5, 3.4]).")
        self.assertFalse(valid)
        self.assertIn("Numerical", reason)


if __name__ == "__main__":
    unittest.main()



