"""
Regression Tests: Context-Aware Proper Noun and Author Name Spelling Protection

Tests verification of:
1. Valid unfamiliar author surnames in parenthetical and narrative citations.
2. The same author name appearing multiple times across citations and body prose.
3. Genuine misspellings in ordinary prose (e.g. recieve, accomodate, occured, teh).
4. Genuine typos at sentence start (e.g. Teh -> The, Recieve -> Receive).
5. Possible misspellings of author names flagged as review suggestions (LANG_TYPO_AUTHOR).
6. Institution names, mixed-case acronyms, and technical vocabulary (UniSC, Buderim, Swinburne, UNESCO, TensorFlow).
7. Different citation formats and multi-author references.
8. Gemini integration: batched classification, rate-limit resilience, offline/unavailable fallback.
9. Profile isolation across JSD, Sage India, and UniSC/Risepoint profiles.
"""

import os
import unittest
from unittest.mock import MagicMock, patch

from journal_engine.dom import DocumentDOM, FrontMatter, BackMatter, Paragraph, Run
from journal_engine.language.engine import LanguageEngine
from journal_engine.language.proper_nouns import ProperNounExtractor
from journal_engine.language.handlers import GeneralSpellChecker, GeminiLLMHandler


CONFIG_DIR = os.path.join(os.path.dirname(__file__), "..", "configs", "language")


class TestProperNounSpellingProtection(unittest.TestCase):
    def setUp(self):
        self.engine = LanguageEngine(
            target_language="en-AU",
            config_dir=CONFIG_DIR,
            profile={"publisher": "UniSC / Risepoint", "language_variant": "en-AU"}
        )

    def _make_dom(self, text_list, authors=None, affiliations=None, references=None, acknowledgements=None):
        raw_paragraphs = [
            Paragraph(id=f"p{i}", style_name="Normal", text=t, runs=[Run(text=t)])
            for i, t in enumerate(text_list)
        ]
        return DocumentDOM(
            front_matter=FrontMatter(
                authors=authors or [],
                affiliations=affiliations or [],
            ),
            back_matter=BackMatter(
                references=references or [],
                acknowledgements=acknowledgements or None,
            ),
            raw_paragraphs=raw_paragraphs,
        )

    def test_author_surname_in_parenthetical_citations_not_flagged(self):
        """
        Valid author surnames in parenthetical citations like (Harish, 2022),
        (Vaswani et al., 2017), (Patankar, 1980) must not be flagged as spelling errors.
        """
        text = "This algorithm was first formulated by (Vaswani et al., 2017) and later improved (Harish, 2022; Patankar, 1980)."
        dom = self._make_dom([text])
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        spelling_originals = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        self.assertNotIn("Harish", spelling_originals)
        self.assertNotIn("Vaswani", spelling_originals)
        self.assertNotIn("Patankar", spelling_originals)

    def test_author_surname_in_narrative_citations_not_flagged(self):
        """
        Valid author surnames in narrative citations like Harish (2022) or Patankar (1980)
        must not be flagged as typos.
        """
        text = "As Harish (2022) demonstrated, and Patankar (1980) argued, computational stability is critical."
        dom = self._make_dom([text])
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        spelling_originals = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        self.assertNotIn("Harish", spelling_originals)
        self.assertNotIn("Patankar", spelling_originals)

    def test_multi_author_citations_and_ampersand(self):
        """
        Multi-author references like (Smith & Jones, 2020) and (Kumar, Singh, & Sharma, 2021)
        must protect all author surnames.
        """
        text = "Recent studies (Smith & Jones, 2020; Kumar, Singh, & Sharma, 2021) observed consistent patterns."
        dom = self._make_dom([text])
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        spelling_originals = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        self.assertNotIn("Smith", spelling_originals)
        self.assertNotIn("Jones", spelling_originals)
        self.assertNotIn("Kumar", spelling_originals)
        self.assertNotIn("Singh", spelling_originals)
        self.assertNotIn("Sharma", spelling_originals)

    def test_same_name_appearing_in_citations_references_and_ordinary_prose(self):
        """
        When Patankar is cited in references or citations, subsequent mentions in ordinary
        prose (e.g. 'As Patankar demonstrated in the numerical scheme...') must also be protected.
        """
        refs = ["Patankar, S. V. (1980). Numerical heat transfer and fluid flow. McGraw-Hill."]
        paras = [
            "Patankar (1980) introduced the SIMPLE algorithm.",
            "As Patankar demonstrated in the numerical discretization, convergence is assured.",
            "Furthermore, the formulation developed by Patankar preserves physical bounds."
        ]
        dom = self._make_dom(paras, references=refs)
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        patankar_issues = [r for r in results if r.original == "Patankar" and (r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id)]
        self.assertEqual(len(patankar_issues), 0, f"Expected 0 issues for Patankar, found: {patankar_issues}")

    def test_names_in_bylines_affiliations_and_acknowledgements(self):
        """
        Names and institutions from front matter authors, affiliations, and acknowledgements
        must not be flagged as spelling errors in prose.
        """
        authors = ["M. Harish", "Jane Vaswani"]
        affiliations = ["University of the Sunshine Coast, Buderim, Queensland", "Swinburne University"]
        acks = "We thank Dr. Szymanski and Prof. LeCun for insightful discussions."
        paras = [
            "The research at Buderim and Swinburne was supervised by Harish and Vaswani.",
            "Special guidance was provided by Szymanski and LeCun during data collection."
        ]
        dom = self._make_dom(paras, authors=authors, affiliations=affiliations, acknowledgements=acks)
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        flagged_originals = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        for name in ["Buderim", "Swinburne", "Harish", "Vaswani", "Szymanski", "LeCun"]:
            self.assertNotIn(name, flagged_originals, f"Proper noun '{name}' was incorrectly flagged as typo.")

    def test_genuine_misspellings_in_ordinary_prose_detected(self):
        """
        Genuine misspellings in prose (recieve, accomodate, occured, teh) must continue
        to be detected as LANG_TYPO with status 'Auto-fixed' and severity 'Error'.
        """
        paras = [
            "We did not recieve the survey responses in time.",
            "The facility cannot accomodate additional participants.",
            "An error occured during sample processing."
        ]
        dom = self._make_dom(paras)
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        typo_map = {r.original: r for r in results if r.rule_id == "LANG_TYPO"}
        self.assertIn("recieve", typo_map)
        self.assertEqual(typo_map["recieve"].corrected, "receive")
        self.assertEqual(typo_map["recieve"].status, "Auto-fixed")
        self.assertEqual(typo_map["recieve"].severity, "Error")

        self.assertIn("accomodate", typo_map)
        self.assertEqual(typo_map["accomodate"].corrected, "accommodate")

        self.assertIn("occured", typo_map)
        self.assertEqual(typo_map["occured"].corrected, "occurred")

    def test_sentence_initial_genuine_typos_detected_with_case_preserved(self):
        """
        Sentence-initial typos like 'Teh' or 'Recieve' must still be detected and
        corrected with initial capitalization preserved ('The', 'Receive').
        """
        paras = [
            "Teh simulation produced accurate results.",
            "Recieve the sample immediately upon arrival."
        ]
        dom = self._make_dom(paras)
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        typos = {r.original: r.corrected for r in results if r.rule_id == "LANG_TYPO"}
        self.assertEqual(typos.get("Teh"), "The")
        self.assertEqual(typos.get("Recieve"), "Receive")

    def test_possible_misspelling_of_author_names_downgraded_to_review(self):
        """
        When there is reliable evidence of a typo in an author name (e.g. 'Vaswni' vs 'Vaswani',
        'Patanka' vs 'Patankar' cited in references), it must be surfaced as a LANG_TYPO_AUTHOR
        review suggestion with severity 'Warning' and status 'Review' — NOT automatically overwritten.
        """
        refs = [
            "Patankar, S. V. (1980). Numerical heat transfer. McGraw-Hill.",
            "Vaswani, A. (2017). Attention is all you need. NeurIPS."
        ]
        paras = ["As Patanka and Vaswni noted, the model performs well."]
        dom = self._make_dom(paras, references=refs)
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        author_typo_issues = [r for r in results if r.rule_id == "LANG_TYPO_AUTHOR"]
        self.assertTrue(len(author_typo_issues) >= 1)
        for issue in author_typo_issues:
            self.assertEqual(issue.status, "Review", "Author typos must have status='Review', never 'Auto-fixed'.")
            self.assertEqual(issue.severity, "Warning")
            self.assertFalse(issue.accepted)
            self.assertIn(issue.original, ["Patanka", "Vaswni"])

    def test_institution_names_acronyms_and_technical_vocabulary(self):
        """
        Institution names (UniSC), acronyms (UNESCO, CSIRO), and mixed-case technical
        terms (TensorFlow, LaTeX, LeCun) must never be mutated or flagged as spelling errors.
        """
        paras = [
            "Researchers at UniSC, CSIRO, and UNESCO utilized TensorFlow and LaTeX for data analysis."
        ]
        dom = self._make_dom(paras)
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        flagged = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        for term in ["UniSC", "CSIRO", "UNESCO", "TensorFlow", "LaTeX"]:
            self.assertNotIn(term, flagged, f"Term '{term}' was flagged as spelling/grammar error.")

    def test_gemini_batch_classification_proper_noun_suppressed(self):
        """
        When Gemini classifies an uncertain capitalized candidate as a proper noun,
        the word is protected and no spelling error is raised.
        """
        handler = GeminiLLMHandler("en-AU", "dummy-key", profile={"publisher": "UniSC / Risepoint"})
        mock_response = MagicMock()
        mock_response.text = '''[
            {
                "id": "pn_buderim",
                "word": "Buderim",
                "is_proper_noun": true,
                "is_genuine_typo": false,
                "suggested_correction": null,
                "confidence": 0.98,
                "reason": "Town in Queensland, Australia."
            }
        ]'''
        handler.client = MagicMock()
        handler.client.models.generate_content.return_value = mock_response

        classifications = handler.classify_proper_nouns_batch([{"word": "Buderim", "context": "Field station at Buderim."}])
        self.assertIn("buderim", classifications)
        self.assertTrue(classifications["buderim"]["is_proper_noun"])

    def test_gemini_batch_classification_through_process_document_path(self):
        """
        Verify that LanguageEngine.process_document() executes the full batch classification
        path when llm_handler is active, without UnboundLocalError or crash, protecting
        classified proper nouns while catching genuine prose typos.
        """
        handler = GeminiLLMHandler("en-AU", "dummy-key", profile={"publisher": "UniSC / Risepoint"})
        mock_response = MagicMock()
        mock_response.text = '''[
            {
                "id": "pn_buderim",
                "word": "Buderim",
                "is_proper_noun": true,
                "is_genuine_typo": false,
                "suggested_correction": null,
                "confidence": 0.98,
                "reason": "Town in Queensland, Australia."
            }
        ]'''
        handler.client = MagicMock()
        handler.client.models.generate_content.return_value = mock_response

        engine = LanguageEngine(
            target_language="en-AU",
            config_dir=CONFIG_DIR,
            profile={"publisher": "UniSC / Risepoint", "language_variant": "en-AU"}
        )
        engine.llm_handler = handler

        text = "The field trial took place at Buderim, where we recieve reliable data."
        dom = self._make_dom([text])
        _, results, _ = engine.process_document(dom, dry_run=True, full_text=text)

        flagged_originals = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        self.assertNotIn("Buderim", flagged_originals, "Buderim should be protected by Gemini classification")

        typo_map = {r.original: r.corrected for r in results if r.rule_id == "LANG_TYPO"}
        self.assertIn("recieve", typo_map, "Genuine typo 'recieve' must still be caught")
        self.assertEqual(typo_map["recieve"], "receive")

    def test_gemini_unavailable_or_rate_limited_fallback_is_resilient(self):
        """
        When Gemini fails due to rate limits or API errors, deterministic checks keep working
        without crashing, and author names are not converted into random dictionary words.
        """
        handler = GeminiLLMHandler("en-AU", "dummy-key", profile={"publisher": "UniSC / Risepoint"})
        handler.client = MagicMock()
        handler.client.models.generate_content.side_effect = Exception("429 ResourceExhausted: rate limit exceeded")

        # Must not raise an unhandled exception
        classifications = handler.classify_proper_nouns_batch([{"word": "Harish", "context": "Harish tested the model."}])
        self.assertEqual(classifications, {})

        # GeneralSpellChecker with this handler must fall back safely to deterministic rules
        checker = GeneralSpellChecker(
            target_language="en-AU",
            protected_words=[],
            document_author_names={"Harish"},
            llm_handler=handler
        )
        para = Paragraph(id="p1", style_name="Normal", text="Harish evaluated the model.", runs=[Run(text="Harish evaluated the model.")])
        _, results = checker.apply(para.text, para=para, dry_run=True)
        flagged = [r for r in results if r.original == "Harish" and r.status == "Auto-fixed"]
        self.assertEqual(len(flagged), 0, "Harish should not be auto-fixed when Gemini is rate-limited.")

    def test_profile_isolation_unisc_risepoint(self):
        """
        UniSC / Risepoint profile (en-AU): Australian English regional spelling preserved,
        proper nouns protected.
        """
        engine_unisc = LanguageEngine(
            target_language="en-AU",
            config_dir=CONFIG_DIR,
            profile={"publisher": "UniSC / Risepoint", "language_variant": "en-AU"}
        )
        text = "At UniSC, colour and organise are standard forms described by Blazek (2015)."
        dom = self._make_dom([text])
        _, results, _ = engine_unisc.process_document(dom, dry_run=True)

        flagged_originals = {r.original for r in results if r.rule_id == "LANG_TYPO"}
        self.assertNotIn("UniSC", flagged_originals)
        self.assertNotIn("Blazek", flagged_originals)
        self.assertNotIn("colour", flagged_originals)
        self.assertNotIn("organise", flagged_originals)

    def test_profile_isolation_jsd(self):
        """
        JSD profile (en-GB-oxford): Oxford -ize spelling preserved, author names protected.
        """
        engine_jsd = LanguageEngine(
            target_language="en-GB-oxford",
            config_dir=CONFIG_DIR,
            profile={"publisher": "JSD Journal", "language_variant": "en-GB-oxford"}
        )
        text = "Holst (2022) studied sustainable development and organize was utilized."
        dom = self._make_dom([text])
        _, results, _ = engine_jsd.process_document(dom, dry_run=True)

        flagged_originals = {r.original for r in results if r.rule_id == "LANG_TYPO"}
        self.assertNotIn("Holst", flagged_originals)
        self.assertNotIn("organize", flagged_originals)

    def test_profile_isolation_sage_india(self):
        """
        Sage India profile (en-GB): UK -ise spelling preserved, author names protected.
        """
        engine_si = LanguageEngine(
            target_language="en-GB",
            config_dir=CONFIG_DIR,
            profile={"publisher": "Sage India", "language_variant": "en-GB"}
        )
        text = "Kumar (2021) observed that organisations prioritise sustainable practice."
        dom = self._make_dom([text])
        _, results, _ = engine_si.process_document(dom, dry_run=True)

        flagged_originals = {r.original for r in results if r.rule_id == "LANG_TYPO"}
        self.assertNotIn("Kumar", flagged_originals)
        self.assertNotIn("organisations", flagged_originals)
        self.assertNotIn("prioritise", flagged_originals)

    def test_narrative_citation_with_comma_and_multi_authors(self):
        """
        Narrative citations with commas before parenthesis like 'Blazek, (2015)'
        and multi-author narrative citations like 'Mogren, Gericke, and Scherp (2018)'
        must protect all names.
        """
        text = "Source: Blazek, (2015) Computational Fluid Dynamics, and Mogren, Gericke, and Scherp (2018) showed whole school approaches."
        dom = self._make_dom([text])
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        spelling_originals = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        self.assertNotIn("Blazek", spelling_originals)
        self.assertNotIn("Mogren", spelling_originals)
        self.assertNotIn("Gericke", spelling_originals)
        self.assertNotIn("Scherp", spelling_originals)

    def test_harvard_unparenthesized_narrative_and_possessive(self):
        """
        Harvard unparenthesized citation 'Blazek 2015' and possessive forms like 'Patankar\'s'
        must be protected from both spellchecker and LanguageTool.
        """
        text = "According to Blazek 2015, Patankar's formulation provides stability, but we recieve poor reslts."
        dom = self._make_dom([text], references=["Patankar, S. V. (1980). Numerical Heat Transfer."])
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        spelling_originals = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        self.assertNotIn("Blazek", spelling_originals)
        self.assertNotIn("Patankar", spelling_originals)
        self.assertNotIn("Patankar's", spelling_originals)

        # Genuine prose typos in that exact same paragraph MUST still be caught
        typo_map = {r.original: r.corrected for r in results if r.rule_id == "LANG_TYPO"}
        self.assertIn("recieve", typo_map)
        self.assertEqual(typo_map["recieve"], "receive")
        self.assertIn("reslts", typo_map)
        self.assertEqual(typo_map["reslts"], "results")

    def test_dynamic_synthetic_names_not_hardcoded(self):
        """
        Generates completely synthetic author surnames that have never appeared in any dictionary
        and confirms they are protected via document context while adjacent prose typos are detected.
        """
        synthetic_authors = ["Zylkofski", "Qwertynov", "Vandermerwe", "Brostokovich"]
        para1 = f"In recent work by ({synthetic_authors[0]} & {synthetic_authors[1]}, 2024), we recieve important insights."
        para2 = f"Furthermore, {synthetic_authors[2]} (2023) and {synthetic_authors[3]}'s model had accomodate issues."
        ref_entry = f"{synthetic_authors[0]}, A. and {synthetic_authors[1]}, B. (2024). Advanced methods."

        dom = self._make_dom([para1, para2], references=[ref_entry])
        _, results, _ = self.engine.process_document(dom, dry_run=True)

        flagged_originals = {r.original for r in results if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id}
        for name in synthetic_authors:
            self.assertNotIn(name, flagged_originals)
            self.assertNotIn(f"{name}'s", flagged_originals)

        # Genuine prose typos MUST still be caught
        typos_found = {r.original for r in results if r.rule_id == "LANG_TYPO"}
        self.assertIn("recieve", typos_found)
        self.assertIn("accomodate", typos_found)

    def test_batch_analysis_with_full_text_via_api(self):
        """
        End-to-end regression test: Word add-in calls /analyze with a single batch (is_batch=True)
        and passes the full manuscript in full_text. References in full_text must protect author
        names in Batch 1, while genuine typos in Batch 1 are detected.
        """
        import django
        os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
        django.setup()
        from rest_framework.test import APIClient

        client = APIClient()
        batch_text = "According to Blazek (2015), the scheme is robust. Also, Mogren, Gericke, and Scherp (2018) investigated WIA. We recieve good reslts."
        full_text = batch_text + "\n\nReferences\nBlazek, J 2015, Computational fluid dynamics...\nMogren, A., Gericke, N., and Scherp, H.-Å. (2018). Whole school approaches."

        resp = client.post("/analyze", {
            "text": batch_text,
            "full_text": full_text,
            "target_language": "en-AU",
            "config": "unisc_risepoint.json",
            "is_batch": True,
            "batch_index": 0,
            "total_batches": 2,
            "session_id": "test_batch_proper_noun_session"
        }, format="json")

        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        issues = data if isinstance(data, list) else data.get("issues", [])

        # Proper nouns MUST NOT be flagged as typos or Morfologik spelling errors
        spelling_issues = [
            iss for iss in issues
            if iss.get("rule_id") == "LANG_TYPO" or "MORFOLOGIK" in iss.get("rule_id", "")
        ]
        spelling_originals = {iss.get("original") for iss in spelling_issues}
        self.assertNotIn("Blazek", spelling_originals)
        self.assertNotIn("Mogren", spelling_originals)
        self.assertNotIn("Gericke", spelling_originals)
        self.assertNotIn("Scherp", spelling_originals)

        # Genuine typos MUST be flagged
        typo_map = {iss.get("original"): iss.get("corrected") for iss in issues if iss.get("rule_id") == "LANG_TYPO"}
        self.assertIn("recieve", typo_map)
        self.assertEqual(typo_map["recieve"], "receive")
        self.assertIn("reslts", typo_map)
        self.assertEqual(typo_map["reslts"], "results")

    def test_australian_spelling_accuracy_unisc(self):
        """
        Regression test: In the UniSC profile (en-AU), valid Australian English spellings
        including 'discretisation', 'memorise', 'neighbouring', 'colour'
        must not be flagged as genuine spelling errors or typos.
        Genuine misspellings ('recieve', 'accomodate', 'teh', 'discretissation') must still be detected.
        """
        engine_unisc = LanguageEngine(
            target_language="en-AU",
            config_dir=CONFIG_DIR,
            profile={"publisher": "UniSC Risepoint", "language_variant": "en-AU"}
        )
        para_valid = (
            "The discretisation of neighbouring grid cells allowed researchers to memorise "
            "the formulation, while colour and organisation characterised the model."
        )
        para_typos = (
            "However, we recieve unstable output when we accomodate teh parameters with discretissation errors."
        )
        dom = self._make_dom([para_valid, para_typos])
        _, results, _ = engine_unisc.process_document(dom, dry_run=True)

        spelling_errors = [
            r for r in results
            if r.rule_id in ("LANG_TYPO", "LANG_SPELLING") or "MORFOLOGIK" in r.rule_id
        ]
        flagged_originals = {r.original.lower() for r in spelling_errors}

        # Valid Australian spellings must NOT be flagged
        for valid_au_word in ["discretisation", "memorise", "neighbouring", "colour", "organisation", "characterised"]:
            self.assertNotIn(valid_au_word, flagged_originals, f"Valid Australian spelling '{valid_au_word}' must not be flagged")

        # Genuine misspellings MUST be flagged as typos
        typo_map = {r.original.lower(): r.corrected.lower() for r in results if r.rule_id == "LANG_TYPO"}
        self.assertIn("recieve", typo_map)
        self.assertEqual(typo_map["recieve"], "receive")
        self.assertIn("accomodate", typo_map)
        self.assertEqual(typo_map["accomodate"], "accommodate")
        self.assertIn("teh", typo_map)
        self.assertEqual(typo_map["teh"], "the")
        self.assertIn("discretissation", typo_map)

    def test_profile_isolation_spelling_conventions_au_jsd_sage(self):
        """
        Ensures UniSC (en-AU), Sage India (en-GB), and JSD (en-GB-oxford) maintain
        their respective regional spelling conventions without cross-contamination.
        """
        # 1. UniSC (en-AU): Australian English (Macquarie / Style Manual: -ise, -our, -re)
        engine_unisc = LanguageEngine(
            target_language="en-AU",
            config_dir=CONFIG_DIR,
            profile={"publisher": "UniSC Risepoint", "language_variant": "en-AU"}
        )
        dom_unisc = self._make_dom(["The neighbouring centres specialise in discretisation and memorise techniques."])
        _, res_unisc, _ = engine_unisc.process_document(dom_unisc, dry_run=True)
        unisc_typos = {r.original.lower() for r in res_unisc if r.rule_id == "LANG_TYPO"}
        self.assertNotIn("neighbouring", unisc_typos)
        self.assertNotIn("centres", unisc_typos)
        self.assertNotIn("specialise", unisc_typos)
        self.assertNotIn("discretisation", unisc_typos)
        self.assertNotIn("memorise", unisc_typos)

        # 2. Sage India (en-GB): British English (-ise, -our, -re)
        engine_sage = LanguageEngine(
            target_language="en-GB",
            config_dir=CONFIG_DIR,
            profile={"publisher": "Sage India", "language_variant": "en-GB"}
        )
        dom_sage = self._make_dom([
            "The neighbouring organisation will prioritise sustainable labour.",
            "American spelling neighboring is tested."
        ])
        _, res_sage, _ = engine_sage.process_document(dom_sage, dry_run=True)
        sage_typos = {r.original.lower() for r in res_sage if r.rule_id == "LANG_TYPO"}
        self.assertNotIn("neighbouring", sage_typos)
        self.assertNotIn("organisation", sage_typos)
        self.assertNotIn("prioritise", sage_typos)
        self.assertNotIn("labour", sage_typos)
        # In Sage India (UK), 'neighboring' is converted to UK 'neighbouring' via SpellingHandler
        sage_spelling_fixes = {r.original.lower(): r.corrected.lower() for r in res_sage if r.rule_id == "LANG_SPELLING"}
        if "neighboring" in sage_spelling_fixes:
            self.assertEqual(sage_spelling_fixes["neighboring"], "neighbouring")

        # 3. JSD (en-GB-oxford): Oxford English (-ize with UK -our, -re)
        engine_jsd = LanguageEngine(
            target_language="en-GB-oxford",
            config_dir=CONFIG_DIR,
            profile={"publisher": "JSD Journal", "language_variant": "en-GB-oxford"}
        )
        dom_jsd = self._make_dom([
            "The neighbouring centre utilized advanced methods to organize the data.",
            "We recieve great feedback."
        ])
        _, res_jsd, _ = engine_jsd.process_document(dom_jsd, dry_run=True)
        jsd_typos = {r.original.lower(): r.corrected.lower() for r in res_jsd if r.rule_id == "LANG_TYPO"}
        self.assertNotIn("neighbouring", jsd_typos)
        self.assertNotIn("centre", jsd_typos)
        self.assertNotIn("organize", jsd_typos)
        self.assertIn("recieve", jsd_typos)
        self.assertEqual(jsd_typos["recieve"], "receive")


if __name__ == "__main__":
    unittest.main()
