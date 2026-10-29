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

    def test_unisc_does_not_emit_spacing_multiple(self):
        """
        Verify that UniSC/Risepoint profile does NOT emit SPACING_MULTIPLE for multiple
        consecutive spaces between words, as it is not explicitly required by the stylesheet.
        """
        prod_unisc_cfg = os.path.join(os.path.dirname(__file__), "..", "configs", "unisc_risepoint.json")
        engine = RuleEngine(config_path=prod_unisc_cfg)

        text = "This  sentence   has    multiple     spaces      between       words."
        dom = DocumentDOM(raw_paragraphs=[Paragraph(id="p0", text=text, runs=[Run(text=text)], style_name="Normal")])
        results = engine.validate_document(dom, dry_run=True)

        emitted_rule_ids = [r.rule_id for r in results]
        self.assertNotIn("SPACING_MULTIPLE", emitted_rule_ids)

    def test_other_profiles_retain_spacing_multiple(self):
        """
        Verify that Sage India and JSD profiles retain SPACING_MULTIPLE rule.
        """
        sage_cfg = os.path.join(os.path.dirname(__file__), "..", "configs", "sage_india.json")
        jsd_cfg = os.path.join(os.path.dirname(__file__), "..", "configs", "jsd.json")

        text = "This  sentence   has    multiple     spaces."
        for cfg_path in (sage_cfg, jsd_cfg):
            engine = RuleEngine(config_path=cfg_path)
            dom = DocumentDOM(raw_paragraphs=[Paragraph(id="p0", text=text, runs=[Run(text=text)], style_name="Normal")])
            results = engine.validate_document(dom, dry_run=True)
            emitted_rule_ids = [r.rule_id for r in results]
            self.assertIn("SPACING_MULTIPLE", emitted_rule_ids)

    def test_unisc_preserves_explicit_spacing_rules(self):
        """
        Verify that explicitly required UniSC spacing rules (numeral-unit spacing, degree spacing,
        thousands thin space, spaced en dash, and time format) are strictly preserved and fire.
        """
        prod_unisc_cfg = os.path.join(os.path.dirname(__file__), "..", "configs", "unisc_risepoint.json")
        engine = RuleEngine(config_path=prod_unisc_cfg)

        # 1. Numeral-unit spacing (§4.6: "separated from figure by a space (34 km, 2.5 kg)")
        dom1 = DocumentDOM(raw_paragraphs=[Paragraph(id="p1", text="The distance was 34km.", runs=[Run(text="The distance was 34km.")], style_name="Normal")])
        res1 = [r.rule_id for r in engine.validate_document(dom1, dry_run=True)]
        self.assertIn("UNIT_SPACING", res1)

        # 2. Degree symbol spacing (§4.6: "insert a space between numeral and degree symbol (32 °C)")
        dom2 = DocumentDOM(raw_paragraphs=[Paragraph(id="p2", text="The temperature was 32°C.", runs=[Run(text="The temperature was 32°C.")], style_name="Normal")])
        res2 = [r.rule_id for r in engine.validate_document(dom2, dry_run=True)]
        self.assertIn("DEGREE_SYMBOL_SPACE", res2)

        # 3. Thousands separator thin space (§4.6: "Use a thin space instead of a comma to denote thousands in numbers above 9999.")
        dom3 = DocumentDOM(raw_paragraphs=[Paragraph(id="p3", text="Sample size was 10,000 cases.", runs=[Run(text="Sample size was 10,000 cases.")], style_name="Normal")])
        res3 = [r.rule_id for r in engine.validate_document(dom3, dry_run=True)]
        self.assertIn("THOUSANDS_SEPARATOR_THIN_SPACE", res3)

        # 4. Spaced en dash for dash (§6: "Use a spaced en rule for a dash.")
        dom4 = DocumentDOM(raw_paragraphs=[Paragraph(id="p4", text="The result — as expected — was valid.", runs=[Run(text="The result — as expected — was valid.")], style_name="Normal")])
        res4 = [r.rule_id for r in engine.validate_document(dom4, dry_run=True)]
        self.assertIn("EM_DASH_TO_EN_DASH", res4)

        # 5. Time format (§4.9: 11.45 pm)
        dom5 = DocumentDOM(raw_paragraphs=[Paragraph(id="p5", text="The lecture starts at 11.45pm.", runs=[Run(text="The lecture starts at 11.45pm.")], style_name="Normal")])
        res5 = [r.rule_id for r in engine.validate_document(dom5, dry_run=True)]
        self.assertTrue(any("TIME_FORMAT" in r for r in res5))

    def test_unisc_api_analysis_does_not_emit_spacing_multiple(self):
        """
        Verify that analyze_text API view for UniSC/Risepoint does NOT emit SPACING_MULTIPLE,
        MULTIPLE_SPACES, or LanguageTool consecutive-spaces rules for multiple consecutive
        spaces between words, across canonical names, aliases, selection, and full-document modes.
        """
        from rest_framework.test import APIRequestFactory
        from api_app.views import analyze_text

        factory = APIRequestFactory()
        text = "This  sentence   has    multiple     spaces      between       words."

        unisc_configs = [
            "unisc_risepoint.json",
            "unisc",
            "unisc_risepoint",
            "UniSC Risepoint core style guide.json",
            "UniSC / Risepoint",
        ]
        forbidden_rules = {
            "SPACING_MULTIPLE",
            "MULTIPLE_SPACES",
            "LANG_GRAMMAR_CONSECUTIVE_SPACES",
            "LANG_GRAMMAR_WHITESPACE_RULE",
            "CONSECUTIVE_SPACES",
            "WHITESPACE_RULE",
        }

        for cfg in unisc_configs:
            for is_sel in (False, True):
                payload = {
                    "text": text,
                    "config": cfg,
                    "target_language": "en-AU",
                    "is_selection": is_sel,
                }
                req = factory.post("/analyze", payload, format="json")
                resp = analyze_text(req)
                self.assertEqual(resp.status_code, 200)
                rule_ids = [item["rule_id"] for item in resp.data]
                for forbidden in forbidden_rules:
                    self.assertNotIn(
                        forbidden,
                        rule_ids,
                        f"Rule {forbidden} unexpectedly emitted for UniSC under config '{cfg}' (is_selection={is_sel})"
                    )

    def test_other_profiles_api_analysis_retains_spacing_multiple(self):
        """
        Verify that analyze_text API view retains SPACING_MULTIPLE for Sage India and JSD
        under both full-document and selection modes.
        """
        from rest_framework.test import APIRequestFactory
        from api_app.views import analyze_text

        factory = APIRequestFactory()
        text = "This  sentence   has    multiple     spaces."

        profiles = [
            ("sage_india.json", "en-GB"),
            ("jsd.json", "en-GB-oxford"),
            ("sage_india", "en-GB"),
            ("jsd", "en-GB-oxford"),
        ]

        for cfg, lang in profiles:
            for is_sel in (False, True):
                payload = {
                    "text": text,
                    "config": cfg,
                    "target_language": lang,
                    "is_selection": is_sel,
                }
                req = factory.post("/analyze", payload, format="json")
                resp = analyze_text(req)
                self.assertEqual(resp.status_code, 200)
                rule_ids = [item["rule_id"] for item in resp.data]
                self.assertIn(
                    "SPACING_MULTIPLE",
                    rule_ids,
                    f"SPACING_MULTIPLE missing for config '{cfg}' (is_selection={is_sel})"
                )

    def test_unisc_still_detects_grammar_and_spelling_issues(self):
        """
        Ensure that suppressing LanguageTool whitespace rules for UniSC does not
        suppress legitimate grammar, spelling, or punctuation rules.
        """
        from rest_framework.test import APIRequestFactory
        from api_app.views import analyze_text

        factory = APIRequestFactory()
        # Text with an obvious spelling typo ("defanitely") and grammar issue ("She go to school every day.")
        text = "She go to school every day. This is defanitely incorrect."

        req = factory.post(
            "/analyze",
            {"text": text, "config": "unisc_risepoint.json", "target_language": "en-AU"},
            format="json",
        )
        resp = analyze_text(req)
        self.assertEqual(resp.status_code, 200)
        rule_ids = [item["rule_id"] for item in resp.data]
        # Should detect spelling issue on "defanitely" (LANG_TYPO)
        self.assertTrue(
            any("TYPO" in r or "SPELL" in r for r in rule_ids),
            f"Expected spelling/typo rule for 'defanitely', got: {rule_ids}"
        )
        # Should detect grammar agreement on "She go" (LANG_GRAMMAR_HE_VERB_AGR)
        self.assertTrue(
            any("GRAMMAR" in r or "AGR" in r for r in rule_ids),
            f"Expected grammar rule for 'She go', got: {rule_ids}"
        )


if __name__ == '__main__':
    unittest.main()
