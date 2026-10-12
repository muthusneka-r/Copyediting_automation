import os
import sys
import unittest
import json
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Test using Django's test client
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
import django
django.setup()

from django.test import Client

class TestGeminiIntegration(unittest.TestCase):
    def setUp(self):
        self.client = Client()
        self.url = '/analyze'

    @patch('journal_engine.language.handlers.GeminiLLMHandler.validate_semantic_variant')
    @patch('journal_engine.language.handlers.genai')
    def test_configured_gemini_invokes_semantic_validator(self, mock_genai, mock_validate):
        # Mock genai to simulate it being installed
        mock_genai.Client = MagicMock()
        
        
        # Mock the semantic validation response
        mock_validate.return_value = {
            "decision": "SUGGEST",
            "confidence": 0.95,
            "replacement": "cheque",
            "reason": "Test reason"
        }
        
        payload = {
            "text": "The bank issued a check.",
            "target_language": "uk",
            "config": "sage_india.json",
            "gemini_api_key": "fake_api_key"
        }
        
        response = self.client.post(self.url, data=json.dumps(payload), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        
        data = response.json()
        
        # Semantic validator MUST have been called
        self.assertTrue(mock_validate.called)
        
        # There should be no "Gemini API not configured" message
        for item in data:
            self.assertNotIn("Gemini API not configured", item.get("message", ""))
            
        # It should suggest the replacement
        check_issue = next((x for x in data if "check" in x.get("original", "").lower()), None)
        self.assertIsNotNone(check_issue)
        self.assertEqual(check_issue["corrected"], "cheque")

    @patch('journal_engine.language.handlers.GeminiLLMHandler.validate_semantic_variant')
    @patch('journal_engine.language.handlers.genai')
    def test_missing_gemini_returns_manual_review(self, mock_genai, mock_validate):
        payload = {
            "text": "The bank issued a check.",
            "target_language": "uk",
            "config": "sage_india.json",
            "gemini_api_key": ""
        }
        
        response = self.client.post(self.url, data=json.dumps(payload), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        
        data = response.json()
        
        # Semantic validator MUST NOT have been called since no API key
        self.assertFalse(mock_validate.called)
        
        # The issue should explicitly state that Gemini is not configured
        check_issue = next((x for x in data if "check" in x.get("original", "").lower()), None)
        self.assertIsNotNone(check_issue)
        self.assertEqual(check_issue["status"], "Fail")
        self.assertIn("Gemini API not configured", check_issue["message"])
        self.assertIn("Manual review required", check_issue["message"])

if __name__ == "__main__":
    unittest.main()
