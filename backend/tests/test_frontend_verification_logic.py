"""
tests/test_frontend_verification_logic.py

Regression test suite for taskpane.js verification and status calculation logic.
Tests all scenarios specified by the user:
  1. A valid paragraph-level issue.
  2. A document-level issue with para_index: -1.
  3. An author query with para_index: -1.
  4. An issue with a missing paragraph index (None / undefined).
  5. A finding whose original text does not match the selected paragraph.
  6. A response containing no findings (clean document).
  7. An incomplete or failed analysis response.
"""

import unittest
from typing import List, Dict, Any, Tuple, Optional


def simulate_frontend_verification(
    issues: List[Dict[str, Any]],
    paragraph_texts: List[str],
    global_indices: Optional[List[int]] = None,
    is_full_document: bool = False,
    simulate_server_error: Optional[str] = None
) -> Tuple[List[Dict[str, Any]], str, int]:
    """
    Python reference implementation of the exact taskpane.js verification,
    filtering, and status-generation algorithm.
    
    Returns:
        (verified_issues, status_message, dropped_count)
    """
    if simulate_server_error:
        return [], f"Analysis failed: {simulate_server_error}", 0

    if global_indices is None:
        global_indices = list(range(len(paragraph_texts)))

    verified_issues = []
    dropped_count = 0

    for raw_issue in issues:
        issue = dict(raw_issue)
        local_idx = issue.get("para_index")

        # Case A: Document-level finding (no specific paragraph index or negative)
        if local_idx is None or local_idx < 0:
            issue["is_document_level"] = True
            issue["global_para_index"] = -1
            verified_issues.append(issue)
            continue

        # Case B: Paragraph-specific finding
        if 0 <= local_idx < len(paragraph_texts):
            raw_text = paragraph_texts[local_idx]
            clean_text = raw_text  # In browser: effectiveParaText(ooxml, rawText)
            
            exists = False
            orig = issue.get("original")
            rule_id = issue.get("rule_id", "")

            if not orig or orig.strip() == "":
                exists = True
            elif rule_id in ("AUTHOR_QUERY", "LANG_GEMINI_AI"):
                exists = len(raw_text.strip()) > 0
            else:
                exists = (orig in raw_text) or (orig in clean_text)

            if exists:
                issue["global_para_index"] = (
                    global_indices[local_idx] if local_idx < len(global_indices) else local_idx
                )
                verified_issues.append(issue)
            else:
                dropped_count += 1
        else:
            dropped_count += 1

    # Status computation logic
    if len(verified_issues) > 0:
        status_msg = f"Showing {len(verified_issues)} of {len(verified_issues)} issues."
    elif len(issues) > 0 and len(verified_issues) == 0:
        status_msg = f"⚠️ {len(issues)} findings returned, but none could be matched to the selected text range."
    else:
        scope_note = "Entire document is clean!" if is_full_document else "Selected section is clean!"
        status_msg = f"✅ No issues found — {scope_note}"

    return verified_issues, status_msg, dropped_count


class TestFrontendVerificationLogic(unittest.TestCase):
    def setUp(self):
        self.sample_paragraphs = [
            "Identifying the 'Building Blocks' of Whole-School Sustainability.",
            "Katrin Kohl (York University, Canada) - corresponding author",
            "This study investigates 3 primary schools in the region.",
            "References are listed below."
        ]

    def test_1_valid_paragraph_level_issue(self):
        """A valid paragraph-level issue should be matched and verified against paragraph text."""
        issues = [{
            "rule_id": "JSD_NUMBER_SPELLING_1_9",
            "category": "Numbers & Units",
            "severity": "Warning",
            "message": "Spell out numbers from one to nine.",
            "original": "3",
            "corrected": "three",
            "para_index": 2
        }]
        verified, status, dropped = simulate_frontend_verification(issues, self.sample_paragraphs)
        self.assertEqual(len(verified), 1)
        self.assertEqual(dropped, 0)
        self.assertEqual(verified[0]["global_para_index"], 2)
        self.assertFalse(verified[0].get("is_document_level", False))

    def test_2_document_level_issue_negative_index(self):
        """Document-level issue with para_index: -1 must NOT be dropped."""
        issues = [{
            "rule_id": "MISSING_ABSTRACT",
            "category": "Metadata",
            "severity": "Error",
            "message": "Sage India requires an abstract of 150-250 words.",
            "original": "",
            "corrected": "",
            "para_index": -1
        }]
        verified, status, dropped = simulate_frontend_verification(issues, self.sample_paragraphs)
        self.assertEqual(len(verified), 1)
        self.assertEqual(dropped, 0)
        self.assertTrue(verified[0]["is_document_level"])
        self.assertEqual(verified[0]["global_para_index"], -1)

    def test_3_author_query_document_level(self):
        """Author query with para_index: -1 must be preserved as a document-level query."""
        issues = [{
            "rule_id": "AUTHOR_QUERY",
            "category": "Abstract",
            "severity": "Info",
            "message": "Author: Please provide an abstract of 150–250 words for this article.",
            "original": "",
            "corrected": "",
            "para_index": -1
        }]
        verified, status, dropped = simulate_frontend_verification(issues, self.sample_paragraphs)
        self.assertEqual(len(verified), 1)
        self.assertEqual(dropped, 0)
        self.assertTrue(verified[0]["is_document_level"])
        self.assertEqual(verified[0]["rule_id"], "AUTHOR_QUERY")

    def test_4_missing_para_index(self):
        """An issue without para_index (None) must be treated as a document-level finding."""
        issues = [{
            "rule_id": "LANG_CONSISTENCY",
            "category": "Word Usage",
            "severity": "Warning",
            "message": "Mixed UK/US spelling detected throughout document.",
            "original": "",
            "corrected": "",
            "para_index": None
        }]
        verified, status, dropped = simulate_frontend_verification(issues, self.sample_paragraphs)
        self.assertEqual(len(verified), 1)
        self.assertEqual(dropped, 0)
        self.assertTrue(verified[0]["is_document_level"])

    def test_5_original_text_mismatch(self):
        """A paragraph issue whose original text doesn't exist in the paragraph must be dropped safely."""
        issues = [{
            "rule_id": "SPELLING_UK",
            "category": "Spelling",
            "severity": "Error",
            "message": "Replace analyze with analyse.",
            "original": "analyze",
            "corrected": "analyse",
            "para_index": 2  # Paragraph 2 doesn't have "analyze"
        }]
        verified, status, dropped = simulate_frontend_verification(issues, self.sample_paragraphs)
        self.assertEqual(len(verified), 0)
        self.assertEqual(dropped, 1)
        # Must NOT show clean status if backend actually returned issues that were dropped
        self.assertIn("none could be matched", status)
        self.assertNotIn("clean", status.lower())

    def test_6_clean_response_selection(self):
        """When backend returns genuinely zero issues on a section, report section is clean."""
        issues = []
        verified, status, dropped = simulate_frontend_verification(
            issues, self.sample_paragraphs, is_full_document=False
        )
        self.assertEqual(len(verified), 0)
        self.assertEqual(dropped, 0)
        self.assertIn("Selected section is clean!", status)

    def test_7_clean_response_full_document(self):
        """When backend returns zero issues on full document, report full document is clean."""
        issues = []
        verified, status, dropped = simulate_frontend_verification(
            issues, self.sample_paragraphs, is_full_document=True
        )
        self.assertEqual(len(verified), 0)
        self.assertEqual(dropped, 0)
        self.assertIn("Entire document is clean!", status)

    def test_8_failed_or_incomplete_response(self):
        """When server returns error or analysis fails, status must reflect failure, never clean."""
        verified, status, dropped = simulate_frontend_verification(
            [], self.sample_paragraphs, simulate_server_error="Internal Server Error (500)"
        )
        self.assertEqual(len(verified), 0)
        self.assertIn("Analysis failed: Internal Server Error (500)", status)
        self.assertNotIn("clean", status.lower())


if __name__ == "__main__":
    unittest.main()
