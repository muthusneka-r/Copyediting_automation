import os
import sys
import json
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.language.engine import LanguageEngine
from journal_engine.language.handlers import GrammarHandler
from journal_engine.dom import Paragraph, Run

class TestLanguageRouting(unittest.TestCase):
    def setUp(self):
        self.config_dir = os.path.join(os.path.dirname(__file__), "..", "configs", "language")

    def test_jsd_grammar_routing(self):
        """JSD Journal (en-GB-oxford) must route to en-GB in LanguageTool, not en-US."""
        profile = {
            "publisher": "JSD Journal",
            "language_variant": "en-GB-oxford"
        }
        engine = LanguageEngine(
            target_language="uk", 
            config_dir=self.config_dir, 
            profile=profile
        )
        
        # Find GrammarHandler
        gh = next((h for h in engine.handlers if isinstance(h, GrammarHandler)), None)
        self.assertIsNotNone(gh, "GrammarHandler should be loaded")
        
        if gh.tool:
            lang_tag = getattr(gh.tool.language, 'tag', str(gh.tool.language))
            self.assertIn(
                "GB",
                lang_tag,
                "LanguageTool must be initialized with en-GB for JSD"
            )

    def test_grammar_does_not_flag_british_spellings_under_jsd(self):
        """Verify that LanguageTool (en-GB) does not flag valid British spellings."""
        profile = {
            "publisher": "JSD Journal",
            "language_variant": "en-GB-oxford"
        }
        engine = LanguageEngine(
            target_language="uk", 
            config_dir=self.config_dir, 
            profile=profile
        )
        gh = next((h for h in engine.handlers if isinstance(h, GrammarHandler)), None)
        if not gh or not gh.tool:
            self.skipTest("LanguageTool not available")
            
        text = "The colour of the grey centre is indicative of its behaviour. The organisation is idealised."
        p = Paragraph(id="p1", text=text, runs=[Run(text=text)], source="body", docx_para_index=0, style_name="Normal")
        
        from journal_engine.dom import DocumentDOM
        dom = DocumentDOM()
        dom.raw_paragraphs.append(p)
        
        _, results, _ = engine.process_document(dom, dry_run=True)
        flags = [r.rule_id for r in results]
        
        # There should be NO MORFOLOGIK_RULE_EN_US
        for f in flags:
            self.assertNotIn("EN_US", f, "No EN_US rules should fire for JSD")
        
        # Ensure British spellings were preserved
        flagged_words = [r.original.lower() for r in results if r.original]
        
        for w in ["colour", "grey", "centre", "behaviour"]:
            self.assertNotIn(w, flagged_words, f"'{w}' should not be flagged under JSD")
            
        # Ensure Oxford -ize rules were applied
        self.assertIn("organisation", flagged_words)
        self.assertIn("idealised", flagged_words)
        
        org_result = next((r for r in results if r.original.lower() == "organisation"), None)
        self.assertEqual(org_result.corrected.lower(), "organization")
        
        ideal_result = next((r for r in results if r.original.lower() == "idealised"), None)
        self.assertEqual(ideal_result.corrected.lower(), "idealized")

if __name__ == "__main__":
    unittest.main()
