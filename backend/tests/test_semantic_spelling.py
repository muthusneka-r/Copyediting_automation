import os
import sys
import unittest
import json
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.dom import Paragraph, Run
from journal_engine.language.handlers import SpellingHandler, GeminiLLMHandler

CONFIG_DIR = os.path.join(os.path.dirname(__file__), "..", "configs", "language")

def _load_spelling_config():
    with open(os.path.join(CONFIG_DIR, "spelling.json"), "r", encoding="utf-8") as f:
        return json.load(f)

def _load_protected_words():
    with open(os.path.join(CONFIG_DIR, "protected_words.json"), "r", encoding="utf-8") as f:
        return json.load(f).get("protected_words", [])

class TestSemanticSpelling(unittest.TestCase):
    def setUp(self):
        # Create a mock Gemini handler
        self.mock_llm = MagicMock(spec=GeminiLLMHandler)
        self.spelling_config = _load_spelling_config()
        self.protected_words = _load_protected_words()

        # Target language: en-GB means 'check' might map to 'cheque'
        profile = {"publisher": "Sage India", "language_variant": "en-GB"}
        self.handler = SpellingHandler(
            target_language="en-GB",
            config=self.spelling_config,
            protected_words=self.protected_words,
            profile=profile,
            llm_handler=self.mock_llm
        )

    def _apply(self, text: str):
        para = Paragraph(id="p1", style_name="Normal", text=text, runs=[Run(text=text)])
        corrected_text, results = self.handler.apply(text, para=para, dry_run=True)
        return results, corrected_text

    def test_check_verb_keep(self):
        # Mock Gemini deciding to KEEP (because 'check' is a verb here)
        self.mock_llm.validate_semantic_variant.return_value = {
            "decision": "KEEP",
            "confidence": 0.95,
            "reason": "'check' is used as a verb to verify."
        }
        
        text = "Please check the results."
        results, corrected = self._apply(text)
        
        flagged = [r for r in results if "check" in r.original.lower()]
        self.assertEqual(len(flagged), 0)
        self.assertIn("check", corrected)

    def test_check_financial_suggest(self):
        # Mock Gemini deciding to SUGGEST (because 'check' is a financial instrument)
        self.mock_llm.validate_semantic_variant.return_value = {
            "decision": "SUGGEST",
            "confidence": 0.95,
            "replacement": "cheque",
            "reason": "'check' is a financial instrument here."
        }
        
        text = "The bank issued a check to the client."
        results, corrected = self._apply(text)
        
        flagged = [r for r in results if r.original.lower() == "check"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0].status, "Auto-fixed")
        self.assertEqual(flagged[0].corrected, "cheque")

    def test_check_ambiguous_manual_review(self):
        # Mock Gemini deciding MANUAL_REVIEW
        self.mock_llm.validate_semantic_variant.return_value = {
            "decision": "MANUAL_REVIEW",
            "confidence": 0.5,
            "reason": "Ambiguous usage."
        }
        
        text = "I have a check."
        results, corrected = self._apply(text)
        
        flagged = [r for r in results if r.original.lower() == "check"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0].status, "Fail")
        self.assertFalse(flagged[0].accepted)
        self.assertIn("Manual review required", flagged[0].message)

    def test_check_no_api_key_fallback(self):
        # Handler without LLM
        handler_no_llm = SpellingHandler(
            target_language="en-GB",
            config=self.spelling_config,
            protected_words=self.protected_words,
            profile={"publisher": "Sage India", "language_variant": "en-GB"},
            llm_handler=None
        )
        
        para = Paragraph(id="p1", style_name="Normal", text="I received a check.", runs=[Run(text="I received a check.")])
        corrected_text, results = handler_no_llm.apply("I received a check.", para=para, dry_run=True)
        
        flagged = [r for r in results if r.original.lower() == "check"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0].status, "Fail")
        self.assertFalse(flagged[0].accepted)
        self.assertIn("Gemini API not configured", flagged[0].message)

    def test_unambiguous_word_no_llm_call(self):
        # Test normal deterministic variants do not call Gemini
        text = "We will organize the event."
        results, corrected = self._apply(text)
        
        # organize -> organise under Sage India (en-GB)
        flagged = [r for r in results if r.original.lower() == "organize"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0].corrected, "organise")
        
        # Gemini should NOT have been called for 'organize'
        self.mock_llm.validate_semantic_variant.assert_not_called()

if __name__ == "__main__":
    unittest.main()
