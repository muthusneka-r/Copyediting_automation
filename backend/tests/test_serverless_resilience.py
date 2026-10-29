import os
import unittest.mock
import pytest
from rest_framework.test import APIRequestFactory

from api_app.views import analyze_text
from journal_engine.language.engine import LanguageToolRegistry

factory = APIRequestFactory()

@pytest.fixture(autouse=True)
def clean_registry():
    LanguageToolRegistry.clear()
    yield
    LanguageToolRegistry.clear()

SAMPLE_605_WORDS = """\
The relationship between physical activity and cognitive function has been extensively studied
in recent years. Research suggests that regular aerobic exercise promotes neuroplasticity,
particularly in the hippocampal region, which is critical for memory consolidation and
spatial navigation. Several longitudinal studies have demonstrated that adults who engage
in moderate-intensity physical activity at least three times per week show significantly
higher scores on tests of executive function, processing speed, and episodic memory compared
to sedentary controls.

One proposed mechanism involves the upregulation of brain-derived neurotrophic factor (BDNF),
a protein that supports the survival and growth of neurons. Studies in both rodent models
and human populations have shown that acute bouts of aerobic exercise lead to transient
increases in circulating BDNF levels, with chronic exercise producing more sustained
elevations. These changes have been correlated with improvements in cognitive performance
across multiple domains including working memory, attentional control, and cognitive
flexibility.

Furthermore, exercise has been shown to reduce levels of cortisol and inflammatory markers
such as interleukin-6 (IL-6) and tumour necrosis factor-alpha (TNF-alpha), both of which have
been implicated in age-related cognitive decline. The anti-inflammatory effects of regular
physical activity may therefore represent a complementary pathway through which exercise
confers neuroprotective benefits, particularly in older adults who are at elevated risk
for neurodegenerative conditions such as Alzheimer disease and vascular dementia.

Neuroimaging studies using magnetic resonance imaging (MRI) have provided additional
evidence for the structural benefits of regular exercise. Cross-sectional analyses have
revealed that physically active older adults maintain greater grey matter volume in
prefrontal and temporal regions compared to age-matched sedentary individuals. Longitudinal
interventions, including randomised controlled trials assigning participants to either aerobic
exercise or stretching and toning control conditions, have confirmed that aerobic exercise
produces measurable increases in hippocampal volume over a six-month period. These volumetric
changes were accompanied by improvements in spatial memory as assessed by standardised
neuropsychological tests.

The dose-response relationship between exercise and cognitive outcomes remains an active
area of investigation. Some evidence suggests that higher intensity exercise may produce
greater acute cognitive benefits, possibly due to increased catecholamine release and
enhanced prefrontal cortex activation, whereas moderate-intensity exercise performed
consistently over time may be more effective for producing durable structural brain changes.
Future research should clarify the optimal exercise prescription for maximising cognitive
benefits across different age groups and health conditions, taking into account individual
differences in baseline fitness levels, genetic factors, and cardiovascular health status.

In summary, converging evidence from epidemiological studies, randomised controlled trials,
and neuroimaging research strongly supports the conclusion that regular physical activity is
one of the most effective lifestyle interventions for maintaining and enhancing cognitive
function across the lifespan. Public health recommendations should emphasise the importance
of integrating regular physical activity into daily routines as a strategy for promoting
brain health and reducing the risk of cognitive impairment in ageing populations.
"""


def test_serverless_no_java_multiple_spaces_jsd_and_sage_india():
    """Verify that multiple spaces are detected under JSD and Sage India even without Java."""
    with unittest.mock.patch("shutil.which", return_value=None):
        LanguageToolRegistry.clear()
        for cfg, lang in [("jsd.json", "en-GB"), ("sage_india.json", "en-US")]:
            payload = {
                "text": "This is  a test  with multiple   spaces.",
                "config": cfg,
                "target_language": lang,
                "is_selection": True,
            }
            req = factory.post("/analyze", payload, format="json")
            resp = analyze_text(req)
            assert resp.status_code == 200
            space_findings = [
                i for i in resp.data
                if any(k in i.get("rule_id", "").upper() for k in ("SPACE", "SPACING"))
            ]
            assert len(space_findings) >= 2, f"{cfg} must report multiple spaces without Java"
            assert all(i["rule_id"] == "SPACING_MULTIPLE" for i in space_findings)


def test_serverless_no_java_multiple_spaces_unisc_suppressed():
    """Verify that UniSC suppresses multiple-spaces even without Java."""
    with unittest.mock.patch("shutil.which", return_value=None):
        LanguageToolRegistry.clear()
        payload = {
            "text": "This is  a test  with multiple   spaces.",
            "config": "unisc_risepoint.json",
            "target_language": "en-AU",
            "is_selection": True,
        }
        req = factory.post("/analyze", payload, format="json")
        resp = analyze_text(req)
        assert resp.status_code == 200
        space_findings = [
            i for i in resp.data
            if any(k in i.get("rule_id", "").upper() for k in ("SPACE", "SPACING"))
        ]
        assert len(space_findings) == 0, "UniSC must suppress all multiple space findings"


def test_serverless_no_java_spelling_and_proper_nouns():
    """Verify typo detection and author proper noun protection without Java."""
    with unittest.mock.patch("shutil.which", return_value=None):
        LanguageToolRegistry.clear()
        payload = {
            "text": "According to Dr. Vaswani et al. (2017) and Dr. Hochreiter (1997), teh attention mechanissm had acommodate issues.",
            "config": "unisc_risepoint.json",
            "target_language": "en-AU",
            "is_selection": True,
        }
        req = factory.post("/analyze", payload, format="json")
        resp = analyze_text(req)
        assert resp.status_code == 200
        typos = {
            i.get("original"): i.get("corrected")
            for i in resp.data
            if "TYPO" in i.get("rule_id", "") or "SPELL" in i.get("category", "").upper()
        }
        assert "teh" in typos and typos["teh"] == "the"
        assert "acommodate" in typos and typos["acommodate"] == "accommodate"
        # Names must not be flagged as spelling errors
        spell_originals = {k.lower() for k in typos}
        assert "vaswani" not in spell_originals
        assert "hochreiter" not in spell_originals


def test_serverless_no_java_large_selection_fast():
    """Verify that a 600-word selection with full document context completes quickly without Java."""
    import time
    with unittest.mock.patch("shutil.which", return_value=None):
        LanguageToolRegistry.clear()
        payload = {
            "text": SAMPLE_605_WORDS,
            "config": "unisc_risepoint.json",
            "target_language": "en-AU",
            "is_selection": True,
            "full_text": (SAMPLE_605_WORDS + "\n\n") * 10,
            "global_indices": [0, 1, 2, 3, 4, 5],
        }
        t0 = time.perf_counter()
        req = factory.post("/analyze", payload, format="json")
        resp = analyze_text(req)
        dur = time.perf_counter() - t0
        assert resp.status_code == 200
        assert dur < 8.0, f"Analysis without Java should be fast (took {dur:.2f}s)"
        assert len(resp.data) > 0


def test_continuous_paragraphs_no_false_uppercase_sentence_start():
    """Verify that continuous Word paragraphs (without internal hard line breaks) do not trigger false UPPERCASE_SENTENCE_START."""
    continuous_para = (
        "The relationship between physical exercise and cognitive preservation has garnered substantial attention across "
        "neuroscience and geriatric medicine in recent decades. Emerging clinical literature indicates that sustained aerobic "
        "conditioning enhances neuroplastic adaptation within human cortical structures, most prominently inside the hippocampal "
        "formation. This anatomical region serves an indispensable role in memory encoding, consolidation, and spatial orientation."
    )
    payload = {
        "text": continuous_para,
        "config": "unisc_risepoint.json",
        "target_language": "en-AU",
        "is_selection": True,
    }
    req = factory.post("/analyze", payload, format="json")
    resp = analyze_text(req)
    assert resp.status_code == 200
    uppercase_findings = [f for f in resp.data if "UPPERCASE_SENTENCE_START" in f.get("rule_id", "")]
    assert len(uppercase_findings) == 0, f"Continuous paragraphs must not trigger UPPERCASE_SENTENCE_START: {uppercase_findings}"


def test_intentional_newlines_handled_cleanly():
    """Verify intentional newlines with lowercase line starts are handled cleanly in both serverless and full modes."""
    multiline_text = "first line here\nsecond line without cap\nthird line lowercase"
    
    # 1. Without Java: must not crash and should complete cleanly
    with unittest.mock.patch("shutil.which", return_value=None):
        LanguageToolRegistry.clear()
        payload = {
            "text": multiline_text,
            "config": "unisc_risepoint.json",
            "target_language": "en-AU",
            "is_selection": True,
        }
        req = factory.post("/analyze", payload, format="json")
        resp = analyze_text(req)
        assert resp.status_code == 200

    # 2. With Java: detects intentional lowercase sentence start
    LanguageToolRegistry.clear()
    payload = {
        "text": multiline_text,
        "config": "unisc_risepoint.json",
        "target_language": "en-AU",
        "is_selection": True,
    }
    req = factory.post("/analyze", payload, format="json")
    resp = analyze_text(req)
    assert resp.status_code == 200
    uppercase_findings = [f for f in resp.data if "UPPERCASE_SENTENCE_START" in f.get("rule_id", "")]
    assert len(uppercase_findings) > 0, "Intentional uncapitalized lines should be flagged by LanguageTool"


def test_unisc_serial_comma_and_spacing_preservation():
    """Verify UniSC emits SERIAL_COMMA_UNISC for Oxford commas while suppressing SPACING_MULTIPLE."""
    text = "We tested memory encoding, consolidation,  and spatial orientation  in cohorts."
    with unittest.mock.patch("shutil.which", return_value=None):
        LanguageToolRegistry.clear()
        payload = {
            "text": text,
            "config": "unisc_risepoint.json",
            "target_language": "en-AU",
            "is_selection": True,
        }
        req = factory.post("/analyze", payload, format="json")
        resp = analyze_text(req)
        assert resp.status_code == 200
        
        rule_ids = {f["rule_id"] for f in resp.data}
        assert "SERIAL_COMMA_UNISC" in rule_ids, "UniSC must emit SERIAL_COMMA_UNISC for Oxford commas"
        assert "SPACING_MULTIPLE" not in rule_ids, "UniSC must suppress SPACING_MULTIPLE"


def test_scientific_terms_preserved_without_java():
    """Verify that scientific domain terms are not corrupted in serverless mode."""
    text = (
        "Sustained running enhances neuroplastic adaptation, regulates neurotrophin levels, "
        "and prevents catecholaminergic surges. We observed durable upregulation and avoided "
        "microglial overactivation while noting downregulatory cascades."
    )
    with unittest.mock.patch("shutil.which", return_value=None):
        LanguageToolRegistry.clear()
        payload = {
            "text": text,
            "config": "unisc_risepoint.json",
            "target_language": "en-AU",
            "is_selection": True,
        }
        req = factory.post("/analyze", payload, format="json")
        resp = analyze_text(req)
        assert resp.status_code == 200
        typo_findings = [
            f for f in resp.data
            if "TYPO" in f.get("rule_id", "") or "SPELL" in f.get("category", "").upper()
        ]
        assert len(typo_findings) == 0, f"Scientific terms must not be flagged as typos without Java: {typo_findings}"

