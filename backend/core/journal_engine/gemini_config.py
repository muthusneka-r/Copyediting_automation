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
DEFAULT_GEMINI_MODEL: str = "gemini-2.5-flash"


def get_gemini_model() -> str:
    """
    Returns the active Gemini model identifier.

    Reads from the ``GEMINI_MODEL`` environment variable at call time,
    falling back to :data:`DEFAULT_GEMINI_MODEL`.  Strips surrounding
    whitespace so entries like ``"  "`` are treated as unset.
    """
    env_model = os.getenv("GEMINI_MODEL", "").strip()
    return env_model if env_model else DEFAULT_GEMINI_MODEL
