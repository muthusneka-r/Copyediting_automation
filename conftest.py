"""
conftest.py  (project root)

Ensures `journal_engine` is importable in every test module without each
test file needing its own sys.path.insert().  pytest auto-discovers this
file before collecting any tests.
"""
import sys
import os

# Add the src/ package directory to the module search path so that
# `from journal_engine.xxx import yyy` works in every test.
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "src"))
