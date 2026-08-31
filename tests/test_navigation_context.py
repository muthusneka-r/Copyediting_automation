import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.rules.engine import compute_nav_context

class TestNavigationContext(unittest.TestCase):
    def test_compute_nav_context_simple(self):
        text = "This is a simple test sentence for navigation."
        # target: "simple"
        start = text.find("simple")
        end = start + len("simple")
        
        ctx, offset = compute_nav_context(text, start, end)
        
        # It should expand to nearest spaces within 15 chars
        # 15 chars before "simple" -> "This is a "
        # 15 chars after "simple" -> " test sentence "
        self.assertIn("simple", ctx)
        self.assertEqual(ctx[offset:offset+len("simple")], "simple")

    def test_compute_nav_context_whitespace(self):
        text = "This has  double space."
        # target: "  "
        start = text.find("  ")
        end = start + 2
        
        ctx, offset = compute_nav_context(text, start, end)
        
        self.assertIn("has  double", ctx)
        self.assertEqual(ctx[offset:offset+2], "  ")

    def test_compute_nav_context_comma(self):
        text = "Hello , world."
        # target: " ,"
        start = text.find(" ,")
        end = start + 2
        
        ctx, offset = compute_nav_context(text, start, end)
        
        self.assertIn("Hello , world", ctx)
        self.assertEqual(ctx[offset:offset+2], " ,")

    def test_compute_nav_context_boundaries(self):
        text = "Short."
        start = 0
        end = 5
        ctx, offset = compute_nav_context(text, start, end)
        self.assertEqual(ctx, text)
        self.assertEqual(offset, 0)

if __name__ == "__main__":
    unittest.main()
