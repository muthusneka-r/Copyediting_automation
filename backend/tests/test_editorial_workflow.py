import os
import sys
import unittest

# Ensure src/ is on sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))

from journal_engine.dom import DocumentDOM, FrontMatter, Paragraph, Run
from journal_engine.core.registry import CheckerRegistry
from journal_engine.core.orchestrator import EditorialOrchestrator
from journal_engine.core.rules_db import ProfileDB

# Import checkers to trigger registration
import journal_engine.checkers


class TestEditorialWorkflow(unittest.TestCase):
    def setUp(self):
        # Create a mock DOM
        self.dom = DocumentDOM()
        self.dom.front_matter = FrontMatter(
            title="A title that should fail title case check.",
            authors=["Dr. John Doe", "Jane Smith"],
            affiliations=["University of science, City, Country"],
            abstract="Short abstract.",
            keywords=["one", "two"]
        )
        # Add paragraphs
        self.dom.raw_paragraphs.append(Paragraph(
            id="p_1",
            text="Table 1. Out of order caption",
            runs=[Run(text="Table 1. Out of order caption")],
            source="body",
            docx_para_index=0,
            style_name="Normal"
        ))

    def test_registry(self):
        registered = CheckerRegistry.list_checkers()
        self.assertIn("front_matter", registered)
        self.assertIn("headings", registered)
        self.assertIn("tables_figures", registered)
        self.assertIn("copy_editing", registered)

    def test_orchestrator(self):
        profile = {
            "publisher": "Test Publisher",
            "abstract_min_words": 50,
            "abstract_max_words": 100,
            "checkers": ["front_matter", "tables_figures", "copy_editing"]
        }
        orchestrator = EditorialOrchestrator(profile)
        issues, queries, notes, score = orchestrator.run_pipeline(self.dom)

        self.assertGreater(len(issues), 0)
        self.assertLess(score, 100.0)


if __name__ == "__main__":
    unittest.main()
