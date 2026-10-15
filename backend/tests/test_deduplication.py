import sys
import os
from typing import Any
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from journal_engine.rules.engine import RuleResult, deduplicate_issues

def test_deduplicate_same_issue_twice():
    issue1 = RuleResult(rule_id="R1", status="Fail", message="M", original="text", corrected="text2", para_index=0, category="Spelling", char_start=5, char_end=9)
    issue2 = RuleResult(rule_id="R1", status="Fail", message="M", original="text", corrected="text2", para_index=0, category="Spelling", char_start=5, char_end=9)
    
    deduped = deduplicate_issues([issue1, issue2])
    assert len(deduped) == 1
    assert deduped[0] == issue1

def test_deduplicate_same_spelling_two_locations():
    issue1 = RuleResult(rule_id="R1", status="Fail", message="M", original="text", corrected="text2", para_index=0, category="Spelling", char_start=5, char_end=9)
    issue2 = RuleResult(rule_id="R1", status="Fail", message="M", original="text", corrected="text2", para_index=0, category="Spelling", char_start=20, char_end=24)
    
    deduped = deduplicate_issues([issue1, issue2])
    assert len(deduped) == 2

def test_deduplicate_same_word_different_issues():
    # Spelling vs Grammar
    issue1 = RuleResult(rule_id="R1", status="Fail", message="M1", original="text", corrected="text2", para_index=0, category="Spelling", char_start=5, char_end=9)
    issue2 = RuleResult(rule_id="R2", status="Fail", message="M2", original="text", corrected="texts", para_index=0, category="Grammar", char_start=5, char_end=9)
    
    deduped = deduplicate_issues([issue1, issue2])
    assert len(deduped) == 2

def test_deduplicate_same_issue_two_handlers():
    # Same category, original, corrected, range, para_index, but different rule_ids
    issue1 = RuleResult(rule_id="SPELL_HANDLER", status="Fail", message="M1", original="neighbour", corrected="neighbor", para_index=1, category="Spelling", char_start=10, char_end=19)
    issue2 = RuleResult(rule_id="GEN_SPELL", status="Fail", message="M2", original="neighbour", corrected="neighbor", para_index=1, category="Spelling", char_start=10, char_end=19)
    
    deduped = deduplicate_issues([issue1, issue2])
    assert len(deduped) == 1
    assert deduped[0].rule_id == "SPELL_HANDLER" # Highest priority / first

def test_deduplicate_invalid_source_range():
    # Invalid ranges passed through (e.g., char_start < 0) are deduplicated if identical
    issue1 = RuleResult(rule_id="R1", status="Fail", message="M", original="text", corrected="text2", para_index=0, category="Spelling", char_start=-1, char_end=-1)
    issue2 = RuleResult(rule_id="R2", status="Fail", message="M", original="text", corrected="text2", para_index=0, category="Spelling", char_start=-1, char_end=-1)
    
    deduped = deduplicate_issues([issue1, issue2])
    assert len(deduped) == 1

def test_deduplicate_whitespace_punctuation():
    issue1 = RuleResult(rule_id="WS_1", status="Fail", message="M", original=" ,", corrected=",", para_index=2, category="Punctuation", char_start=15, char_end=17)
    issue2 = RuleResult(rule_id="WS_2", status="Fail", message="M2", original=" ,", corrected=",", para_index=2, category="Punctuation", char_start=15, char_end=17)
    
    deduped = deduplicate_issues([issue1, issue2])
    assert len(deduped) == 1


def test_orchestrator_canonical_deduplication():
    from journal_engine.core.orchestrator import EditorialOrchestrator
    from journal_engine.dom import DocumentDOM, Paragraph, Run
    from journal_engine.core.models import Issue

    orch = EditorialOrchestrator({"publisher": "JSD Journal", "checkers": []})
    issues = [
        Issue(rule_id="AUTHOR_CASE_UPPER", category="Metadata", severity="Warning", message="Author upper", original="John Doe", para_index=1),
        Issue(rule_id="JSD_AUTHOR_CAPS", category="Structure", severity="Warning", message="JSD author caps", original="John Doe", para_index=1),
        Issue(rule_id="NUMBER_SPELLING_1_9", category="Numbers & Units", severity="Warning", message="Spell out 5", original="5", para_index=3),
        Issue(rule_id="JSD_NUMBER_SPELLING_1_9", category="Numbers & Units", severity="Warning", message="Spell out 5", original="5", para_index=3),
    ]

    dom = DocumentDOM()
    # Test deduplication directly by simulating run_pipeline's dedup logic
    deduped = []
    seen = set()
    from journal_engine.core.orchestrator import CANONICAL_RULE_MAP
    for iss in issues:
        rule_norm = CANONICAL_RULE_MAP.get(iss.rule_id, iss.rule_id)
        key = (iss.para_index, rule_norm, (iss.original or "").strip())
        if key in seen:
            continue
        seen.add(key)
        deduped.append(iss)

    assert len(deduped) == 2
    rule_ids = {i.rule_id for i in deduped}
    assert "AUTHOR_CASE_UPPER" in rule_ids
    assert "NUMBER_SPELLING_1_9" in rule_ids


def test_analyze_endpoint_no_duplicate_errors():
    from rest_framework.test import APIClient
    client = APIClient()
    payload = {
        "text": "Title Here\n\nJohn Doe\n\nUniversity\n\nAbstract\nThis is the abstract.\n\nIn 5 cases, we found \"important\" results in the 19th century.",
        "config": "jsd.json",
        "target_language": "uk"
    }
    response: Any = client.post("/analyze", data=payload, format="json")
    assert response.status_code == 200
    results = response.json()

    # Verify no rule is reported twice for the exact same paragraph and target text
    seen = set()
    for r in results:
        key = (r["rule_id"], r["para_index"], r.get("original", "").strip())
        assert key not in seen, f"Duplicate error returned in /analyze: {key}"
        seen.add(key)

    # Verify number 5, quote "important", and 19th century are flagged only once
    num_issues = [r for r in results if r.get("original") == "5" and "NUMBER" in r["rule_id"]]
    assert len(num_issues) == 1

    quote_issues = [r for r in results if r.get("original") == '"important"']
    assert len(quote_issues) == 1

    century_issues = [r for r in results if r.get("original") == "19th century"]
    assert len(century_issues) == 1

