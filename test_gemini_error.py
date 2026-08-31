import sys
import os
import json

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))
from journal_engine.language.handlers import GeminiLLMHandler

api_key = "AIzaSy_dummy_key_for_testing"

print("Using dummy API key")

handler = GeminiLLMHandler("uk", api_key, profile={"publisher": "JSD Journal"})

res = handler.validate_semantic_variant("check", "cheque", "The bank issued a check.")
print("RESULT:", json.dumps(res, indent=2))
