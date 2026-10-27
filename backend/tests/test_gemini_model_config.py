import os
import sys
import json
import unittest
from unittest.mock import MagicMock, patch

# Ensure backend and core are importable
backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
core_dir = os.path.join(backend_dir, "core")
api_dir = os.path.join(backend_dir, "api")
for d in [core_dir, api_dir, backend_dir]:
    if d not in sys.path:
        sys.path.insert(0, d)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
import django
django.setup()

from journal_engine.dom import Paragraph, Run
from journal_engine.language.handlers import (
    DEFAULT_GEMINI_MODEL,
    get_gemini_model,
    GeminiLLMHandler,
)
from journal_engine.language.engine import LanguageEngine
from journal_engine.tracking.tracker import AnalysisTracker
from api_app.models import AnalysisDocument, AnalysisRecord


class TestGeminiModelConfiguration(unittest.TestCase):
    """
    Automated test suite verifying the Gemini model configuration,
    environment-variable override, API error fallback, and persistence consistency.
    """

    def setUp(self):
        # Save original GEMINI_MODEL env var
        self.original_env_model = os.environ.get("GEMINI_MODEL")
        self.lang_config_dir = os.path.join(backend_dir, "configs", "language")

    def tearDown(self):
        # Restore original GEMINI_MODEL env var
        if self.original_env_model is not None:
            os.environ["GEMINI_MODEL"] = self.original_env_model
        else:
            os.environ.pop("GEMINI_MODEL", None)

    def test_01_default_model_selection(self):
        """Verifies default model is 'gemini-3.8-flash' when GEMINI_MODEL is unset or empty."""
        from journal_engine.gemini_config import (
            DEFAULT_GEMINI_MODEL as CFG_DEFAULT,
            get_gemini_model as cfg_get_gemini_model,
        )
        os.environ.pop("GEMINI_MODEL", None)
        self.assertEqual(CFG_DEFAULT, "gemini-3.8-flash")
        self.assertEqual(cfg_get_gemini_model(), "gemini-3.8-flash")
        self.assertEqual(DEFAULT_GEMINI_MODEL, "gemini-3.8-flash")
        self.assertEqual(get_gemini_model(), "gemini-3.8-flash")

        os.environ["GEMINI_MODEL"] = "   "
        self.assertEqual(cfg_get_gemini_model(), "gemini-3.8-flash")
        self.assertEqual(get_gemini_model(), "gemini-3.8-flash")

        handler = GeminiLLMHandler(target_language="en", api_key="test-key")
        self.assertEqual(handler.model_name, "gemini-3.8-flash")

        # Django model default check
        field_default = AnalysisRecord._meta.get_field("model_name").default
        self.assertEqual(field_default, "gemini-3.8-flash")

    def test_02_environment_variable_override(self):
        """Verifies GEMINI_MODEL env var overrides default model across components."""
        os.environ["GEMINI_MODEL"] = "gemini-2.5-pro"
        self.assertEqual(get_gemini_model(), "gemini-2.5-pro")

        handler = GeminiLLMHandler(target_language="en", api_key="test-key")
        self.assertEqual(handler.model_name, "gemini-2.5-pro")

        # Explicit model_name argument takes precedence over environment variable
        custom_handler = GeminiLLMHandler(
            target_language="en",
            api_key="test-key",
            model_name="gemini-experimental"
        )
        self.assertEqual(custom_handler.model_name, "gemini-experimental")

        # LanguageEngine propagation
        engine = LanguageEngine(
            target_language="en",
            config_dir=self.lang_config_dir,
            gemini_api_key="test-key",
            model_name="gemini-engine-override",
        )
        self.assertEqual(engine.llm_handler.model_name, "gemini-engine-override")

    def test_03_missing_api_key_results_in_no_external_call(self):
        """Verifies missing or empty GEMINI_API_KEY does not invoke external API."""
        with patch("journal_engine.language.handlers.genai") as mock_genai:
            handler = GeminiLLMHandler(target_language="en", api_key="")
            self.assertIsNone(handler.client)

            # 1. apply_batch with empty key returns empty issue lists without external calls
            p = Paragraph(
                id="p_test_1",
                style_name="Normal",
                text="This is a test paragraph with sufficient word count.",
                runs=[Run(text="This is a test paragraph with sufficient word count.")]
            )
            results = handler.apply_batch([p])
            self.assertEqual(len(results), 1)
            self.assertEqual(results[0][0], p)
            self.assertEqual(results[0][1], [])
            self.assertFalse(mock_genai.Client.called)

            # 2. validate_semantic_variant with empty key returns safe MANUAL_REVIEW fallback
            sem_res = handler.validate_semantic_variant("word", "sentence context", "uk")
            self.assertEqual(sem_res.get("decision"), "MANUAL_REVIEW")
            self.assertIn("no API key", sem_res.get("reason", ""))
            self.assertFalse(mock_genai.Client.called)

            # 3. classify_proper_nouns_batch with empty key returns empty dict
            candidates = [{"word": "Apple", "context": "Apple released a new device."}]
            prop_res = handler.classify_proper_nouns_batch(candidates)
            self.assertEqual(prop_res, {})
            self.assertFalse(mock_genai.Client.called)

    @patch("google.genai.Client")
    def test_04_successful_classification_uses_configured_model(self, mock_client_class):
        """Verifies configured model is passed to generate_content during API calls."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        configured_model = "gemini-3.8-flash"
        handler = GeminiLLMHandler(
            target_language="en-AU",
            api_key="mock-api-key",
            model_name=configured_model
        )
        handler.client = mock_client

        # Mock generate_content response for apply_batch
        mock_resp = MagicMock()
        mock_resp.text = json.dumps([{
            "id": "p_batch_1",
            "revised_text": "The results show significant improvement.",
            "explanation": "Subject-verb agreement correction: shows -> show.",
            "author_query_type": None
        }])
        mock_client.models.generate_content.return_value = mock_resp

        p = Paragraph(
            id="p_batch_1",
            style_name="Normal",
            text="The results shows significant improvement.",
            runs=[Run(text="The results shows significant improvement.")]
        )
        results = handler.apply_batch([p])

        self.assertTrue(mock_client.models.generate_content.called)
        call_kwargs = mock_client.models.generate_content.call_args.kwargs
        self.assertEqual(call_kwargs.get("model"), configured_model)
        self.assertEqual(len(results), 1)
        self.assertEqual(len(results[0][1]), 1)
        self.assertEqual(results[0][1][0].rule_id, "LANG_GEMINI_AI")
        self.assertEqual(results[0][1][0].corrected, "The results show significant improvement.")

    @patch("time.sleep", return_value=None)
    @patch("google.genai.Client")
    def test_05_api_errors_trigger_local_fallback_without_scan_failure(self, mock_client_class, mock_sleep):
        """Verifies 404, 429, timeout, or model errors trigger safe local fallback and do not stop scanning."""
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client

        handler = GeminiLLMHandler(
            target_language="en",
            api_key="mock-api-key",
            model_name="gemini-3.8-flash"
        )
        handler.client = mock_client

        # Simulate 404 Model Not Found or 429 Rate Limit error
        mock_client.models.generate_content.side_effect = Exception("404 Resource not found: models/gemini-3.8-flash")

        p = Paragraph(
            id="p_err_1",
            style_name="Normal",
            text="Some test text that encounters API failure.",
            runs=[Run(text="Some test text that encounters API failure.")]
        )
        # apply_batch must not raise an unhandled exception
        try:
            batch_results = handler.apply_batch([p])
        except Exception as exc:
            self.fail(f"apply_batch raised an unhandled exception on API error: {exc}")

        # The result for this paragraph should safely fall back to an empty issue list
        self.assertEqual(batch_results[0][0], p)
        self.assertEqual(batch_results[0][1], [])

        # classify_proper_nouns_batch must also safely fall back
        try:
            candidates = [{"word": "UnknownName", "context": "This is context for UnknownName."}]
            prop_results = handler.classify_proper_nouns_batch(candidates)
            self.assertEqual(prop_results, {})
        except Exception as exc:
            self.fail(f"classify_proper_nouns_batch raised an unhandled exception: {exc}")

    def test_06_tracking_persistence_uses_configured_model(self):
        """Verifies AnalysisTracker persists effective model name to AnalysisRecord."""
        doc, _ = AnalysisDocument.objects.get_or_create(
            document_id="doc_gemini_test_01",
            defaults={"file_fingerprint": "hash_test_gemini_01"}
        )

        tracker = AnalysisTracker()
        batch_items = [{"id": "item_1", "text": "Testing model persistence in tracking."}]
        results_by_id = {"item_1": [{"rule_id": "TEST_RULE", "status": "Fail"}]}

        # 1. Record completed batch with default model
        tracker.record_completed_batch(
            document_id=doc.document_id,
            batch_items=batch_items,
            results_by_id=results_by_id,
            condition_id="TEST_COND",
            condition_version="1.0",
            model_name=None  # Should resolve to get_gemini_model()
        )

        rec = AnalysisRecord.objects.filter(
            document=doc,
            paragraph_id="item_1",
            condition_id="TEST_COND"
        ).first()

        self.assertIsNotNone(rec)
        self.assertEqual(rec.model_name, "gemini-3.8-flash")

        # 2. Record failure with custom model
        tracker.record_failure(
            document_id=doc.document_id,
            item_id="item_2",
            item_text="Failed item text",
            condition_id="FAIL_COND",
            condition_version="1.0",
            error_msg="Test error message",
            model_name="gemini-custom-tracked"
        )

        fail_rec = AnalysisRecord.objects.filter(
            document=doc,
            paragraph_id="item_2",
            condition_id="FAIL_COND"
        ).first()

        self.assertIsNotNone(fail_rec)
        self.assertEqual(fail_rec.model_name, "gemini-custom-tracked")
        self.assertEqual(fail_rec.status, "failed")
        self.assertIn("Test error message", fail_rec.error_info)


if __name__ == "__main__":
    unittest.main()
