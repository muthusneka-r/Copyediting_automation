import sys
import os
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
