import os
from unittest.mock import MagicMock, patch
import httpx
import pytest

from journal_engine.gemini_config import (
    DEFAULT_GEMINI_REQUEST_TIMEOUT_MS,
    DEFAULT_GEMINI_TOTAL_BUDGET_MS,
    DEFAULT_GEMINI_THINKING_LEVEL,
    DEFAULT_MAX_GEMINI_CALLS_PER_REQUEST,
    DEFAULT_GEMINI_MAX_RETRIES,
    get_gemini_request_timeout_ms,
    get_gemini_total_budget_ms,
    get_gemini_thinking_level,
    get_max_gemini_calls_per_request,
    get_gemini_max_retries,
)
from journal_engine.language.handlers import GeminiLLMHandler


class TestGeminiBoundedConfig:
    def test_default_config_values(self):
        assert DEFAULT_GEMINI_REQUEST_TIMEOUT_MS == 10000
        assert DEFAULT_GEMINI_TOTAL_BUDGET_MS == 25000
        assert DEFAULT_GEMINI_THINKING_LEVEL == "low"

        assert get_gemini_request_timeout_ms() == 10000
        assert get_gemini_total_budget_ms() == 25000
        assert get_gemini_thinking_level() == "low"
        assert DEFAULT_MAX_GEMINI_CALLS_PER_REQUEST == 3
        assert DEFAULT_GEMINI_MAX_RETRIES == 1
        assert get_max_gemini_calls_per_request() == 3
        assert get_gemini_max_retries() == 1

    def test_env_var_overrides(self, monkeypatch):
        monkeypatch.setenv("GEMINI_REQUEST_TIMEOUT_MS", "8000")
        monkeypatch.setenv("GEMINI_TOTAL_BUDGET_MS", "20000")
        monkeypatch.setenv("GEMINI_THINKING_LEVEL", "medium")

        assert get_gemini_request_timeout_ms() == 8000
        assert get_gemini_total_budget_ms() == 20000
        assert get_gemini_thinking_level() == "medium"

    def test_invalid_env_var_fallbacks(self, monkeypatch):
        monkeypatch.setenv("GEMINI_REQUEST_TIMEOUT_MS", "-50")
        monkeypatch.setenv("GEMINI_TOTAL_BUDGET_MS", "not_a_number")
        monkeypatch.setenv("GEMINI_THINKING_LEVEL", "ultra_extreme")

        assert get_gemini_request_timeout_ms() == DEFAULT_GEMINI_REQUEST_TIMEOUT_MS
        assert get_gemini_total_budget_ms() == DEFAULT_GEMINI_TOTAL_BUDGET_MS
        assert get_gemini_thinking_level() == DEFAULT_GEMINI_THINKING_LEVEL


class TestGeminiHandlerBoundedExecution:
    def test_handler_initializes_with_bounded_options(self):
        handler = GeminiLLMHandler(
            target_language="en-GB",
            api_key="test_api_key_mock",
        )
        assert handler.request_timeout_ms == 10000
        assert handler.total_budget_ms == 25000
        assert handler.thinking_level == "low"
        if handler.client is not None:
            assert handler.client._api_client._http_options.timeout == 10000

    def test_build_generate_content_config_sets_thinking_low(self):
        handler = GeminiLLMHandler(
            target_language="en-GB",
            api_key="test_api_key_mock",
        )
        cfg = handler._build_generate_content_config(response_mime_type="application/json")
        assert cfg is not None
        assert cfg.response_mime_type == "application/json"
        assert cfg.thinking_config is not None
        assert str(cfg.thinking_config.thinking_level).upper() in ("LOW", "THINKINGLEVEL.LOW")

    def test_budget_remaining_enforcement(self):
        handler = GeminiLLMHandler(
            target_language="en-GB",
            api_key="test_api_key_mock",
        )
        handler.total_budget_ms = 10000
        assert handler._has_budget_remaining("test_stage", min_needed_ms=2000) is True

        # Simulate elapsed time reaching 9,000ms
        handler.timing_stats["total_gemini_api_wait_ms"] = 9000.0
        # Now 9000 + 2000 = 11000 > 10000 -> False
        assert handler._has_budget_remaining("test_stage", min_needed_ms=2000) is False

        # Check that it recorded BudgetExceeded failure in timing stats
        summary = handler.get_timing_summary()
        assert summary["failed"] >= 1
        last_call = handler.timing_stats["call_details"][-1]
        assert last_call["error_category"] == "BudgetExceeded"
        assert last_call["used_fallback"] is True

    def test_semantic_variant_timeout_fails_fast_to_manual_review(self):
        handler = GeminiLLMHandler(
            target_language="en-GB",
            api_key="test_api_key_mock",
        )
        handler.client = MagicMock()
        handler.client.models.generate_content.side_effect = httpx.ReadTimeout("Read timed out after 10000ms")

        result = handler.validate_semantic_variant("cheque", "check", "The bank cheque cleared.")
        assert result["decision"] == "MANUAL_REVIEW"
        assert "[API_FAILURE]" in result["reason"]

        summary = handler.get_timing_summary()
        assert summary["failed"] == 1
        last_call = handler.timing_stats["call_details"][-1]
        assert last_call["error_category"] == "TimeoutException"
        assert last_call["used_fallback"] is True

    def test_apply_batch_timeout_fails_fast_without_retrying(self):
        handler = GeminiLLMHandler(
            target_language="en-GB",
            api_key="test_api_key_mock",
        )
        handler.client = MagicMock()
        handler.client.models.generate_content.side_effect = httpx.ReadTimeout("Read timed out after 10000ms")

        para_mock = MagicMock()
        para_mock.id = "p1"
        para_mock.text = "This is a sample sentence."
        run_mock = MagicMock()
        run_mock.text = "This is a sample sentence."
        run_mock.is_protected = False
        run_mock.is_quote = False
        run_mock.is_url = False
        run_mock.is_citation = False
        para_mock.runs = [run_mock]

        with patch("time.sleep") as mock_sleep:
            # apply_batch should fail attempt 1 and break immediately on Timeout without sleeping
            results = handler.apply_batch([para_mock])
            assert mock_sleep.call_count == 0

        summary = handler.get_timing_summary()
        assert summary["failed"] == 1
        last_call = handler.timing_stats["call_details"][-1]
        assert last_call["error_category"] == "TimeoutException"
        assert last_call["used_fallback"] is True

    def test_exhausted_quota_error_fails_fast_without_retrying(self):
        from journal_engine.language.handlers import _is_non_retryable_error, _inspect_error_quota_info

        class MockQuotaError(Exception):
            def __init__(self, code, message, status, details):
                self.code = code
                self.message = message
                self.status = status
                self.details = details
                super().__init__(f"{code} {status}. {message}")

        quota_msg = "You exceeded your current quota, please check your plan and billing details."
        quota_details = {
            "error": {
                "code": 429,
                "message": quota_msg,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {"@type": "type.googleapis.com/google.rpc.ErrorInfo", "reason": "QUOTA_EXCEEDED", "metadata": {"quota_limit": "GenerateContentRequestsPerDayPerProject"}}
                ]
            }
        }
        quota_err = MockQuotaError(429, quota_msg, "RESOURCE_EXHAUSTED", quota_details)

        info = _inspect_error_quota_info(quota_err)
        assert info["status"] == "RESOURCE_EXHAUSTED"
        assert info["reason"] == "QUOTA_EXCEEDED"
        assert info["is_daily_or_billing_exhausted"] is True
        assert _is_non_retryable_error(quota_err) is True

        handler = GeminiLLMHandler(
            target_language="en-GB",
            api_key="test_api_key_mock",
        )
        handler.client = MagicMock()
        handler.client.models.generate_content.side_effect = quota_err

        para_mock = MagicMock()
        para_mock.id = "p1"
        para_mock.text = "This is a sample sentence."
        run_mock = MagicMock()
        run_mock.text = "This is a sample sentence."
        run_mock.is_protected = False
        run_mock.is_quote = False
        run_mock.is_url = False
        run_mock.is_citation = False
        para_mock.runs = [run_mock]

        with patch("time.sleep") as mock_sleep:
            results = handler.apply_batch([para_mock])
            assert mock_sleep.call_count == 0
            assert handler.client is None

        summary = handler.get_timing_summary()
        assert summary["failed"] == 1
        assert summary["retried"] == 0

    def test_max_calls_cap_enforcement(self):
        handler = GeminiLLMHandler(
            target_language="en-GB",
            api_key="test_api_key_mock",
        )
        handler.max_calls_per_request = 3
        handler.timing_stats["total_gemini_calls"] = 2
        assert handler._has_budget_remaining("test_stage") is True

        handler.timing_stats["total_gemini_calls"] = 3
        assert handler._has_budget_remaining("test_stage") is False

        last_call = handler.timing_stats["call_details"][-1]
        assert last_call["error_category"] == "MaxCallsReached"
        assert last_call["used_fallback"] is True

    def test_quota_distinguishes_daily_from_transient_rpm(self):
        from journal_engine.language.handlers import _inspect_error_quota_info, _is_non_retryable_error

        class MockError(Exception):
            def __init__(self, details):
                self.code = 429
                self.details = details
                super().__init__("429 RESOURCE_EXHAUSTED")

        # Case 1: Transient RPM rate limit with retryDelay=4s
        rpm_details = {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "4s"}
                ]
            }
        }
        rpm_err = MockError(rpm_details)
        info_rpm = _inspect_error_quota_info(rpm_err)
        assert info_rpm["is_daily_or_billing_exhausted"] is False
        assert info_rpm["is_transient_rate_limit"] is True
        # retry_delay 4s > 2s budget, so marked non-retryable within this single call budget
        assert _is_non_retryable_error(rpm_err) is True

        # Case 2: Daily exhaustion with retryDelay=68519s
        daily_details = {
            "error": {
                "code": 429,
                "status": "RESOURCE_EXHAUSTED",
                "details": [
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "68519s"}
                ]
            }
        }
        daily_err = MockError(daily_details)
        info_daily = _inspect_error_quota_info(daily_err)
        assert info_daily["is_daily_or_billing_exhausted"] is True
        assert info_daily["is_transient_rate_limit"] is False
        assert _is_non_retryable_error(daily_err) is True
