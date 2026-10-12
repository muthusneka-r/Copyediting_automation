import unittest
import json
import os
import tempfile
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.language.engine import LanguageEngine
from journal_engine.rules.engine import RuleEngine

class TestUniSCProfile(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        
        # Write dummy configs to avoid loading real paths that might fail in isolated tests
        os.makedirs(os.path.join(self.tmpdir.name, "language"), exist_ok=True)
        
        # Spelling baseline
        with open(os.path.join(self.tmpdir.name, "language", "spelling.json"), "w", encoding='utf-8') as f:
            json.dump({"uk_to_us": {"appendices": "appendixes", "organise": "organize"}}, f)
        
        with open(os.path.join(self.tmpdir.name, "language", "protected_words.json"), "w", encoding='utf-8') as f:
            json.dump({"protected_words": []}, f)
            
        # UniSC vocabulary mapped words (e.g. adviser instead of advisor)
        with open(os.path.join(self.tmpdir.name, "language", "unisc_vocabulary.json"), "w", encoding='utf-8') as f:
            json.dump({
                "unisc": {
                    "appendices": "appendixes",
                    "advisor": "adviser",
                    "acknowledgment": "acknowledgement"
                },
                "protected_words": ["alphanumeric", "air-conditioner"]
            }, f)
            
        # Write unisc risepoint rules
        with open(os.path.join(self.tmpdir.name, "unisc_risepoint.json"), "w", encoding='utf-8') as f:
            json.dump({
                "rules": [
                    {
                      "rule_id": "MODULE_NAMING",
                      "category": "UniSC Naming",
                      "severity": "Warning",
                      "auto_fix": True,
                      "description": "Capitalise 'Module' when referring to a numbered module (e.g., Module 1). UniSC §1.",
                      "pattern": "\\bmodule\\s+(\\d+)\\b",
                      "replacement": "Module \\g<1>"
                    }
                ]
            }, f)

    def tearDown(self):
        self.tmpdir.cleanup()

    def test_unisc_vocabulary_loading(self):
        """Test that SpellingHandler loads unisc_vocabulary.json and overrides defaults."""
        engine = LanguageEngine(
            target_language="en-AU", 
            config_dir=os.path.join(self.tmpdir.name, "language"),
            profile={"publisher": "UniSC Risepoint"}
        )
        
        # Test spelling correction using the vocabulary mapping
        dom = DocumentDOM()
        para = Paragraph(
            id="p_test1", style_name="Normal",
            text="The advisor needs the appendices and acknowledgment.",
            runs=[Run(text="The advisor needs the appendices and acknowledgment.")]
        )
        dom.raw_paragraphs.append(para)
        _, results, _ = engine.process_document(dom, dry_run=True)
        
        # We expect advisor -> adviser, appendices -> appendixes, acknowledgment -> acknowledgement
        fixes = {r.original.lower(): r.corrected.lower() for r in results}
        
        self.assertEqual(fixes.get("advisor"), "adviser")
        self.assertEqual(fixes.get("appendices"), "appendixes")
        self.assertEqual(fixes.get("acknowledgment"), "acknowledgement")
        
    def test_unisc_rule_engine(self):
        """Test regex rules for UniSC naming."""
        engine = RuleEngine(config_path=os.path.join(self.tmpdir.name, "unisc_risepoint.json"))
        
        dom = DocumentDOM()
        para = Paragraph(
            id="p_test2", style_name="Normal",
            text="Please refer to module 4.",
            runs=[Run(text="Please refer to module 4.")]
        )
        dom.raw_paragraphs.append(para)
        results = engine.validate_document(dom, dry_run=True)
        
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].original, "module 4")
        self.assertEqual(results[0].corrected, "Module 4")

if __name__ == '__main__':
    unittest.main()
