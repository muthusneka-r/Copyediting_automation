import sys
import os
import unittest
import json
from unittest.mock import MagicMock, patch

sys.path.append(os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.dom import Paragraph, Run, DocumentDOM
from journal_engine.language.handlers import SpellingHandler, GrammarHandler
from journal_engine.language import LanguageEngine
from journal_engine.rules.engine import RuleEngine, RuleResult
from journal_engine.core.rules_db import ProfileDB

class TestRegressionRefinement(unittest.TestCase):
    def test_duplicate_word_offsets(self):
        # Test duplicate-word occurrences produce different char_start/char_end offsets
        config = {
            "us_to_uk": {
                "color": "colour"
            },
            "uk_to_us": {
                "colour": "color"
            }
        }
        handler = SpellingHandler("uk", config, [])
        # Paragraph text has two "color" occurrences
        text = "the color and the color"
        p = Paragraph(id="p1", style_name="Normal", text=text, runs=[Run(text=text)])
        
        _, results = handler.apply(text, para=p, dry_run=True)
        
        # Verify that both occurrences are flagged and have their distinct offsets
        self.assertEqual(len(results), 2)
        
        # First match is at index 4 (length 5)
        self.assertEqual(results[0].original, "color")
        self.assertEqual(results[0].char_start, 4)
        self.assertEqual(results[0].char_end, 9)
        
        # Second match is at index 18 (length 5)
        self.assertEqual(results[1].original, "color")
        self.assertEqual(results[1].char_start, 18)
        self.assertEqual(results[1].char_end, 23)

    def test_language_specific_spelling_unisc(self):
        # Under UniSC (au/Macquarie), colour/neighbour/centre/modelled must NOT be corrected to US forms
        config = {
            "us_to_uk": {
                "color": "colour",
                "center": "centre",
                "neighbor": "neighbour",
                "modeled": "modelled"
            },
            "uk_to_us": {
                "colour": "color",
                "centre": "center",
                "neighbour": "neighbor",
                "modelled": "modeled"
            }
        }
        # SpellingHandler for "au" uses us_to_uk -> US spelling is converted to UK/AU spelling
        handler = SpellingHandler("au", config, [])
        self.assertEqual(handler.target_language, "au")
        self.assertEqual(handler.mappings, config["us_to_uk"])
        
        # Checking correct AU spellings should produce no spelling fixes
        text = "Our neighbour has a colour centre and modelled it."
        _, results = handler.apply(text, None)
        self.assertEqual(len(results), 0)
        
        # Checking US spellings under AU should convert them to AU
        us_text = "Our neighbor has a color center and modeled it."
        corrected_text, results2 = handler.apply(us_text, None)
        self.assertEqual(len(results2), 4)
        self.assertIn("neighbour", corrected_text)
        self.assertIn("colour", corrected_text)
        self.assertIn("centre", corrected_text)
        self.assertIn("modelled", corrected_text)

    def test_grammar_handler_locale_binding(self):
        # GrammarHandler mappings: uk -> en-GB, au -> en-AU, us -> en-US
        with patch("language_tool_python.LanguageTool") as mock_lt:
            GrammarHandler("au", {})
            mock_lt.assert_called_with("en-AU")
            
            GrammarHandler("uk", {})
            mock_lt.assert_called_with("en-GB")
            
            GrammarHandler("us", {})
            mock_lt.assert_called_with("en-US")

    def test_track_changes_offset_calculation(self):
        # Verify offset extraction on simple text
        text = "This is some test text."
        p = Paragraph(id="p1", style_name="Normal", text=text, runs=[Run(text=text)])
        
        # A simple regex rule match
        from journal_engine.rules.engine import RuleConfig
        rule = RuleConfig(rule_id="TEST_RULE", category="Style", severity="Warning", auto_fix=False, description="Flag test", pattern=r"test")
        
        engine = RuleEngine.__new__(RuleEngine)
        results = engine.execute_regex_rule(text, rule)
        
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].original, "test")
        self.assertEqual(results[0].char_start, 13)
        self.assertEqual(results[0].char_end, 17)

    def test_all_profiles_spelling_variants(self):
        import json
        config_dir = os.path.join(os.path.dirname(__file__), "..", "configs", "language")
        with open(os.path.join(config_dir, "spelling.json"), "r") as f:
            spelling_config = json.load(f)
        vocabulary_rules = {}

        # 1. JSD Journal (SI Extended) -> British + Oxford (-ize spelling)
        jsd_profile = {"publisher": "JSD Journal", "language_variant": "en-GB-oxford"}
        jsd_handler = SpellingHandler("en-GB-oxford", spelling_config, [], vocabulary_rules, jsd_profile)
        
        # Standard words should convert from -ise/-yse to -ize/-yze
        res_org, _ = jsd_handler.apply("We should organise the meeting and recognise the work.", None)
        self.assertEqual(res_org, "We should organize the meeting and recognize the work.")
        
        res_ana, _ = jsd_handler.apply("Please analyse the data.", None)
        self.assertEqual(res_ana, "Please analyze the data.")
        
        # Valid lexical exceptions must be preserved (-ise)
        res_exp, _ = jsd_handler.apply("She has the expertise and does the exercise.", None)
        self.assertEqual(res_exp, "She has the expertise and does the exercise.")
        
        res_sur, _ = jsd_handler.apply("What a surprise to advertise here.", None)
        self.assertEqual(res_sur, "What a surprise to advertise here.")

        # Words ending in ise/ize like precise must NOT convert to precize
        res_prec, _ = jsd_handler.apply("Please be precise with the data.", None)
        self.assertEqual(res_prec, "Please be precise with the data.")
        
        # Wrong spelling exceptions (expertize, exercize) should not be touched unless in dict
        res_wrong, _ = jsd_handler.apply("This was an exercize in expertize.", None)
        self.assertEqual(res_wrong, "This was an exercize in expertize.")

        # 2. SI Journal -> British + -ise spelling
        si_profile = {"publisher": "Sage India", "language_variant": "en-GB"}
        si_handler = SpellingHandler("en-GB", spelling_config, [], vocabulary_rules, si_profile)
        
        res_si, _ = si_handler.apply("The color of the center is nice.", None)
        self.assertEqual(res_si, "The colour of the centre is nice.")
        
        # Standard -ize/-yze words converted to -ise/-yse
        res_si_suff, _ = si_handler.apply("We should organize and analyze the meeting.", None)
        self.assertEqual(res_si_suff, "We should organise and analyse the meeting.")
        
        # Exceptions and words like precise are preserved as -ise
        res_si_exp, _ = si_handler.apply("She has the expertise and does the exercise with precise results.", None)
        self.assertEqual(res_si_exp, "She has the expertise and does the exercise with precise results.")

        # 3. UniSC / Risepoint -> Australian + Macquarie (-ise spelling)
        unisc_profile = {"publisher": "UniSC Risepoint", "language_variant": "en-AU"}
        unisc_handler = SpellingHandler("en-AU", spelling_config, [], vocabulary_rules, unisc_profile)
        
        res_unisc, _ = unisc_handler.apply("The color of the center is nice.", None)
        self.assertEqual(res_unisc, "The colour of the centre is nice.")
        
        # Standard -ize/-yze words converted to -ise/-yse
        res_unisc_suff, _ = unisc_handler.apply("We should organize and analyze the meeting.", None)
        self.assertEqual(res_unisc_suff, "We should organise and analyse the meeting.")
        
        # Exceptions are preserved as -ise
        res_unisc_exp, _ = unisc_handler.apply("She has the expertise and does the exercise.", None)
        self.assertEqual(res_unisc_exp, "She has the expertise and does the exercise.")

    def test_profile_switching_isolation(self):
        # Verify that switching profiles resets language configuration and prevents leakage
        config_dir = os.path.join(os.path.dirname(__file__), "..", "configs", "language")
        
        # Switch to JSD
        jsd_profile = ProfileDB.load_profile("jsd.json")
        self.assertEqual(jsd_profile.get("language_variant"), "en-GB-oxford")
        engine_jsd = LanguageEngine("en-GB-oxford", config_dir, profile=jsd_profile)
        self.assertEqual(engine_jsd.target_language, "en-gb-oxford")

        # Switch to UniSC
        unisc_profile = ProfileDB.load_profile("unisc_risepoint.json")
        self.assertEqual(unisc_profile.get("language_variant"), "en-AU")
        engine_unisc = LanguageEngine("en-AU", config_dir, profile=unisc_profile)
        self.assertEqual(engine_unisc.target_language, "en-au")

        # Switch to SI
        si_profile = ProfileDB.load_profile("sage_india.json")
        self.assertEqual(si_profile.get("language_variant"), "en-GB")
        engine_si = LanguageEngine("en-GB", config_dir, profile=si_profile)
        self.assertEqual(engine_si.target_language, "en-gb")

    def test_serial_comma_refinement(self):
        """
        Verify SERIAL_COMMA eliminates false positives for geographical entities,
        author-initial citations, in-text quotations, block quotes, and references,
        while strictly preserving legitimate three-item list findings.
        """
        config_path = os.path.join(os.path.dirname(__file__), "..", "configs", "sage_india.json")
        engine = RuleEngine(config_path)

        def check(text, style_name="Normal", is_ref=False):
            para = Paragraph(id="p0", text=text, runs=[Run(text=text)], style_name=style_name, is_reference=is_ref)
            results = engine.process_paragraph(para, para_index=0, dry_run=True)
            return [r for r in results if r.rule_id == "SERIAL_COMMA"]

        # 1. Geographical false positives: Jammu and Kashmir
        res_srinagar = check("The conference was held in Srinagar, Jammu and Kashmir.")
        self.assertEqual(len(res_srinagar), 0, "Srinagar, Jammu and Kashmir must not be flagged")

        res_jammu = check("Fieldwork took place in Jammu, Jammu and Kashmir.")
        self.assertEqual(len(res_jammu), 0, "Jammu, Jammu and Kashmir must not be flagged")

        # 2. Author citations with single-letter initials
        res_author = check("According to Hanisch, S and Eirdosch, the results differ.")
        self.assertEqual(len(res_author), 0, "Hanisch, S and Eirdosch must not be flagged")

        # 3. Direct in-text quotation protection
        res_quote = check('As noted in the text, "apples, oranges and bananas were tested".')
        self.assertEqual(len(res_quote), 0, "Quoted serial lists must not be altered")

        # 4. Block quotation paragraph protection
        res_bq = check("apples, oranges and bananas were tested in this laboratory.", style_name="Block Quote")
        self.assertEqual(len(res_bq), 0, "Block quote paragraphs must not flag serial comma")

        # 5. Reference paragraph protection
        res_ref = check("Hanisch, S., Smith, J. and Eirdosch, A. (2020). Ecological study.", style_name="Reference", is_ref=True)
        self.assertEqual(len(res_ref), 0, "Reference entries must not flag serial comma")

        # 6. Legitimate positive: three-item series in running prose
        res_tp1 = check("We studied physics, chemistry and biology.")
        self.assertEqual(len(res_tp1), 1, "Legitimate serial list must be flagged")
        self.assertEqual(res_tp1[0].original, "physics, chemistry and biology")

        res_tp2 = check("The diet included apples, oranges and bananas.")
        self.assertEqual(len(res_tp2), 1, "Legitimate serial list must be flagged")
        self.assertEqual(res_tp2[0].original, "apples, oranges and bananas")

        # 7. Introductory prepositional / temporal phrase false positives vs genuine lists
        res_fp_intro1 = check("Later, by 2010, altruism and mindfulness were added gradually.")
        self.assertEqual(len(res_fp_intro1), 0, "Later, by 2010, altruism and mindfulness must not be flagged")

        res_fp_intro2 = check("Over these years, mindfulness and quiet ego remained long-lasting topics.")
        self.assertEqual(len(res_fp_intro2), 0, "Over these years, mindfulness and quiet ego must not be flagged")

        res_fp_intro3 = check("Lastly, for each component, monitoring and evaluation are to be discussed.")
        self.assertEqual(len(res_fp_intro3), 0, "Lastly, for each component, monitoring and evaluation must not be flagged")

        # Genuine lists inside or following introductory phrases must REMAIN detectable
        res_tp_intro_list1 = check("By 2010, 2015 and 2020, student enrollment had increased substantially.")
        self.assertEqual(len(res_tp_intro_list1), 1, "Genuine list inside introductory phrase must be detected")
        self.assertEqual(res_tp_intro_list1[0].original, "2010, 2015 and 2020")

        res_tp_intro_list2 = check("In London, Paris and Berlin, regional summits were conducted.")
        self.assertEqual(len(res_tp_intro_list2), 1, "Genuine list inside introductory phrase must be detected")
        self.assertEqual(res_tp_intro_list2[0].original, "London, Paris and Berlin")

        # Adversarial contrast: genuine verb lists following introductory phrase using enables, supports, allows
        res_tp_intro_verbs = check("In modern classrooms, technology enables, supports and allows active learning.")
        self.assertEqual(len(res_tp_intro_verbs), 1, "Genuine verb list following intro phrase must be detected")
        self.assertEqual(res_tp_intro_verbs[0].original, "enables, supports and allows")

        # Adversarial contrast: genuine adjective lists following introductory phrase using historical, local, cultural
        res_tp_intro_adjs = check("Across the province, the program incorporates historical, local and cultural knowledge.")
        self.assertEqual(len(res_tp_intro_adjs), 1, "Genuine adjective list following intro phrase must be detected")
        self.assertEqual(res_tp_intro_adjs[0].original, "historical, local and cultural")

        # 8. Clause boundary before compound predicate verbs: [Clause ending with Noun], [Verb] and [Verb]
        res_fp_pred = check("Overt actions at the organisational level to align the institution with sustainability, encourages and allows learners to develop.")
        self.assertEqual(len(res_fp_pred), 0, "sustainability, encourages and allows must not be flagged")

        # Positive tests verifying genuine lists with 'allows' and 'supports' REMAIN detectable
        res_tp_allows1 = check("The policy enables, supports and allows innovation across the sector.")
        self.assertEqual(len(res_tp_allows1), 1, "Genuine list containing 'supports' and 'allows' must be detected")
        self.assertEqual(res_tp_allows1[0].original, "enables, supports and allows")

        res_tp_allows2 = check("The platform assists, allows and supports educators in curriculum design.")
        self.assertEqual(len(res_tp_allows2), 1, "Genuine list containing 'allows' and 'supports' must be detected")
        self.assertEqual(res_tp_allows2[0].original, "assists, allows and supports")

        # 9. Noun phrase followed by coordinate adjective pair: [Adj] [Noun1], [Adj] and [Adj] [Noun2]
        res_fp_adj = check("The revised guidance tools incorporated the practical feedback, local and cultural expertise from education officers.")
        self.assertEqual(len(res_fp_adj), 0, "feedback, local and cultural expertise must not be flagged")

        # Positive tests verifying genuine lists with 'local' and 'cultural' REMAIN detectable
        res_tp_adj1 = check("We evaluated national, local and cultural initiatives across the region.")
        self.assertEqual(len(res_tp_adj1), 1, "Genuine list containing 'local' and 'cultural' must be detected")
        self.assertEqual(res_tp_adj1[0].original, "national, local and cultural")

        res_tp_adj2 = check("The curriculum integrates historical, local and cultural perspectives.")
        self.assertEqual(len(res_tp_adj2), 1, "Genuine list containing 'local' and 'cultural' must be detected")
        self.assertEqual(res_tp_adj2[0].original, "historical, local and cultural")

        # 10. Genuine lists across JSD / Sage India manuscripts
        res_tp_jsd = check("They included Brazil, Costa Rica, Cuba, Germany, Japan, Kenya, Malaysia, Romania and Slovenia.")
        self.assertEqual(len(res_tp_jsd), 1, "Malaysia, Romania and Slovenia must be flagged as legitimate list")

        res_tp_si = check("A tool for systematically identifying, organizing and visualizing the literature.")
        self.assertEqual(len(res_tp_si), 1, "identifying, organizing and visualizing must be flagged as legitimate list")
