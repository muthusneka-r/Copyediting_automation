"""
journal_engine.gemini_config
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
Lightweight module providing Gemini model configuration constants and helpers.

Intentionally kept free of heavy runtime imports (google-genai, spellchecker,
language handlers, Django ORM) so it can be safely imported during Django
startup (settings.py, models.py) without side-effects.
"""
import os

# Default Gemini model used when GEMINI_MODEL env var is not set.
# Update this constant when certifying a new model for production.
DEFAULT_GEMINI_MODEL: str = "gemini-3.8-flash"

# Per-request HTTP timeout in milliseconds passed to google-genai Client http_options.
DEFAULT_GEMINI_REQUEST_TIMEOUT_MS: int = 10000

# Global accumulated Gemini budget per /analyze request in milliseconds.
DEFAULT_GEMINI_TOTAL_BUDGET_MS: int = 25000

# Reasoning effort level passed to ThinkingConfig for gemini-3.8-flash ("low", "medium", "high").
DEFAULT_GEMINI_THINKING_LEVEL: str = "low"

# Maximum remote Gemini API calls allowed per single /analyze request (prevents Free Tier 15 RPM exhaustion).
DEFAULT_MAX_GEMINI_CALLS_PER_REQUEST: int = 3

# Default maximum attempt count per Gemini operation (1 = single attempt, no retry; 2 = at most 1 retry).
DEFAULT_GEMINI_MAX_RETRIES: int = 1


def get_gemini_model() -> str:
    """
    Returns the active Gemini model identifier.

    Reads from the ``GEMINI_MODEL`` environment variable at call time,
    falling back to :data:`DEFAULT_GEMINI_MODEL`.  Strips surrounding
    whitespace so entries like ``"  "`` are treated as unset.
    """
    env_model = os.getenv("GEMINI_MODEL", "").strip()
    return env_model if env_model else DEFAULT_GEMINI_MODEL


def get_gemini_request_timeout_ms() -> int:
    """
    Returns the per-call HTTP timeout in milliseconds.

    Reads from ``GEMINI_REQUEST_TIMEOUT_MS`` environment variable,
    falling back to :data:`DEFAULT_GEMINI_REQUEST_TIMEOUT_MS`.
    """
    env_val = os.getenv("GEMINI_REQUEST_TIMEOUT_MS", "").strip()
    if env_val.isdigit():
        val = int(env_val)
        if val > 0:
            return val
    return DEFAULT_GEMINI_REQUEST_TIMEOUT_MS


def get_gemini_total_budget_ms() -> int:
    """
    Returns the total Gemini execution budget in milliseconds per analysis request.

    Reads from ``GEMINI_TOTAL_BUDGET_MS`` environment variable,
    falling back to :data:`DEFAULT_GEMINI_TOTAL_BUDGET_MS`.
    """
    env_val = os.getenv("GEMINI_TOTAL_BUDGET_MS", "").strip()
    if env_val.isdigit():
        val = int(env_val)
        if val > 0:
            return val
    return DEFAULT_GEMINI_TOTAL_BUDGET_MS


def get_gemini_thinking_level() -> str:
    """
    Returns the reasoning effort level string for ThinkingConfig.

    Reads from ``GEMINI_THINKING_LEVEL`` environment variable ("low", "medium", "high"),
    falling back to :data:`DEFAULT_GEMINI_THINKING_LEVEL`.
    """
    env_val = os.getenv("GEMINI_THINKING_LEVEL", "").strip().lower()
    if env_val in ("low", "medium", "high"):
        return env_val
    return DEFAULT_GEMINI_THINKING_LEVEL


def get_max_gemini_calls_per_request() -> int:
    """
    Returns the maximum number of remote Gemini calls permitted per /analyze request.

    Reads from ``MAX_GEMINI_CALLS_PER_REQUEST`` environment variable,
    falling back to :data:`DEFAULT_MAX_GEMINI_CALLS_PER_REQUEST`.
    """
    env_val = os.getenv("MAX_GEMINI_CALLS_PER_REQUEST", "").strip()
    if env_val.isdigit():
        val = int(env_val)
        if val > 0:
            return val
    return DEFAULT_MAX_GEMINI_CALLS_PER_REQUEST


def get_gemini_max_retries() -> int:
    """
    Returns the maximum attempt count for Gemini operations.

    Reads from ``GEMINI_MAX_RETRIES`` environment variable,
    falling back to :data:`DEFAULT_GEMINI_MAX_RETRIES`.
    """
    env_val = os.getenv("GEMINI_MAX_RETRIES", "").strip()
    if env_val.isdigit():
        val = int(env_val)
        if val > 0:
            return val
    return DEFAULT_GEMINI_MAX_RETRIES
