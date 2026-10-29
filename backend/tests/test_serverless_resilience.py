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
