import sys
import os
import json
import unittest
from unittest.mock import MagicMock, patch

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.dom import Paragraph, Run
from journal_engine.language.handlers import GeminiLLMHandler
from journal_engine.rules.engine import RuleResult

class TestGeminiLLMHandler(unittest.TestCase):
    def setUp(self):
        self.patcher = patch("google.genai.Client")
        self.mock_client_class = self.patcher.start()
        self.mock_client = MagicMock()
        self.mock_client_class.return_value = self.mock_client
        
        self.handler = GeminiLLMHandler(
            target_language="au",
            api_key="mock_key",
            profile={"publisher": "UniSC / Risepoint"}
        )
        self.handler.client = self.mock_client

    def tearDown(self):
        self.patcher.stop()

    def test_clear_sentence(self):
        # 1. Clear sentence -> no semantic issue
        p = Paragraph(id="p_1", style_name="Normal", text="This is a clear sentence with no issues.", runs=[Run(text="This is a clear sentence with no issues.")])
        
        mock_response = MagicMock()
        mock_response.text = "[]"
        self.mock_client.models.generate_content.return_value = mock_response
        
        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]
        
        self.assertEqual(len(results), 0)

    def test_grammar_error(self):
        # 2. Grammar error -> minimal correction
        p = Paragraph(id="p_2", style_name="Normal", text="The results shows significant improvement.", runs=[Run(text="The results shows significant improvement.")])
        
        mock_response = MagicMock()
        mock_response.text = json.dumps([{
            "id": "p_2",
            "revised_text": "The results show significant improvement.",
            "explanation": "Subject-verb agreement correction: shows -> show.",
            "author_query_type": None
        }])
        self.mock_client.models.generate_content.return_value = mock_response
        
        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]
        
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].rule_id, "LANG_GEMINI_AI")
        self.assertEqual(results[0].corrected, "The results show significant improvement.")
        self.assertEqual(results[0].category, "AI Suggestion")

    def test_incomplete_sentence(self):
        # 3. Incomplete sentence -> Author Query
        p = Paragraph(id="p_3", style_name="Normal", text="Because the finite-volume method provides a conservative solution.", runs=[Run(text="Because the finite-volume method provides a conservative solution.")])
        
        mock_response = MagicMock()
        mock_response.text = json.dumps([{
            "id": "p_3",
            "revised_text": None,
            "explanation": "Please complete this sentence as it lacks a main clause.",
            "author_query_type": "INCOMPLETE_SENTENCE"
        }])
        self.mock_client.models.generate_content.return_value = mock_response
        
        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]
        
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].rule_id, "AUTHOR_QUERY")
        self.assertEqual(results[0].corrected, "")
        self.assertEqual(results[0].accepted, False)
        self.assertIn("INCOMPLETE_SENTENCE", results[0].message)

    def test_ambiguous_pronoun(self):
        # 4. Ambiguous pronoun -> Author Query
        p = Paragraph(id="p_4", style_name="Normal", text="The method was applied to this, which improved the result.", runs=[Run(text="The method was applied to this, which improved the result.")])
        
        mock_response = MagicMock()
        mock_response.text = json.dumps([{
            "id": "p_4",
            "revised_text": None,
            "explanation": "Please clarify what 'this' refers to.",
            "author_query_type": "UNCLEAR_REFERENCE"
        }])
        self.mock_client.models.generate_content.return_value = mock_response
        
        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]
        
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].rule_id, "AUTHOR_QUERY")
        self.assertEqual(results[0].corrected, "")
        self.assertEqual(results[0].accepted, False)
        self.assertIn("UNCLEAR_REFERENCE", results[0].message)

    def test_unclear_meaning(self):
        # 5. Unclear meaning -> Author Query
        p = Paragraph(id="p_5", style_name="Normal", text="The semantic incoherency is impossible to interprets confidently without clarification.", runs=[Run(text="The semantic incoherency is impossible to interprets confidently without clarification.")])
        
        mock_response = MagicMock()
        mock_response.text = json.dumps([{
            "id": "p_5",
            "revised_text": None,
            "explanation": "The meaning of this sentence is unclear. Please clarify.",
            "author_query_type": "UNCLEAR_MEANING"
        }])
        self.mock_client.models.generate_content.return_value = mock_response
        
        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]
        
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].rule_id, "AUTHOR_QUERY")
        self.assertEqual(results[0].corrected, "")
        self.assertEqual(results[0].accepted, False)
        self.assertIn("UNCLEAR_MEANING", results[0].message)

    def test_possible_contradiction(self):
        # 6. Possible contradiction -> Author Query
        p = Paragraph(id="p_6", style_name="Normal", text="The method is independent of mesh resolution. Its accuracy strongly depends on mesh resolution.", runs=[Run(text="The method is independent of mesh resolution. Its accuracy strongly depends on mesh resolution.")])
        
        mock_response = MagicMock()
        mock_response.text = json.dumps([{
            "id": "p_6",
            "revised_text": None,
            "explanation": "Discrepancy: the method is stated to be both independent of and strongly dependent on mesh resolution.",
            "author_query_type": "DISCREPANCY"
        }])
        self.mock_client.models.generate_content.return_value = mock_response
        
        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]
        
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].rule_id, "AUTHOR_QUERY")
        self.assertEqual(results[0].corrected, "")
        self.assertEqual(results[0].accepted, False)
        self.assertIn("DISCREPANCY", results[0].message)

    def test_valid_scientific_sentence(self):
        # 7. Unusual but valid scientific sentence -> no false positive
        p = Paragraph(id="p_7", style_name="Normal", text="We observe a non-monotonic convergence pattern under extreme shear rate conditions.", runs=[Run(text="We observe a non-monotonic convergence pattern under extreme shear rate conditions.")])
        
        mock_response = MagicMock()
        mock_response.text = "[]"
        self.mock_client.models.generate_content.return_value = mock_response
        
        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]
        
        self.assertEqual(len(results), 0)

    def test_authors_voice_no_rewriting(self):
        # 8. Author's voice -> no rewriting
        p = Paragraph(id="p_8", style_name="Normal", text="A quite different approach was taken by Smith, who investigated heat flux.", runs=[Run(text="A quite different approach was taken by Smith, who investigated heat flux.")])
        
        mock_response = MagicMock()
        mock_response.text = "[]"
        self.mock_client.models.generate_content.return_value = mock_response
        
        batch_results = self.handler.apply_batch([p])
        results = batch_results[0][1]
        
        self.assertEqual(len(results), 0)
