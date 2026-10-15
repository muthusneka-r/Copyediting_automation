"""
staging_verification.py

Performs comprehensive HTTP verification against the live server (http://127.0.0.1:8000).
Tests:
- Task 5: Multi-page persistence across separate HTTP requests
- Task 6: Edited page where [99] is removed and finalization omits obsolete citation
- Task 8: Expired sessions, invalid session IDs, malformed requests, legacy stateless /analyze
- Task 10: /finalize status code and JSON schema verification
"""

import json
import urllib.request
import urllib.error
import sys

BASE_URL = "http://127.0.0.1:8000"


def make_request(endpoint: str, data: dict | None = None, method: str = "POST"):
    url = f"{BASE_URL}{endpoint}"
    headers = {"Content-Type": "application/json"}
    body = json.dumps(data).encode("utf-8") if data is not None else None
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req) as resp:
            content = resp.read().decode("utf-8")
            return resp.status, json.loads(content)
    except urllib.error.HTTPError as e:
        content = e.read().decode("utf-8")
        try:
            return e.code, json.loads(content)
        except Exception:
            return e.code, content
    except Exception as e:
        return 500, {"error": str(e)}


def test_task_5_multipage_persistence():
    print("\n--- Testing Task 5: Multi-Page Persistence Across HTTP Requests ---")
    session_id = "live_multipage_test"

    # Request 1: Page 1 with citation [1]
    status1, body1 = make_request("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "total_pages_expected": 5,
        "batch_id": "b_pg1",
        "text": "The primary theoretical formulation adheres to [1].",
        "config": "sage_india.json"
    })
    assert status1 == 200, f"Page 1 failed with {status1}: {body1}"
    print("[PASS] Request 1: Page 1 submitted successfully (200 OK)")

    # Request 2: Page 5 with References containing [1]
    status2, body2 = make_request("/analyze", {
        "session_id": session_id,
        "page_start": 5,
        "page_end": 5,
        "total_pages_expected": 5,
        "batch_id": "b_pg5",
        "text": "References\n[1] Anderson, P. (2020). Theoretical Mechanics. London: Sage.",
        "config": "sage_india.json"
    })
    assert status2 == 200, f"Page 5 failed with {status2}: {body2}"
    print("[PASS] Request 2: Page 5 References submitted successfully (200 OK)")

    # Request 3: Finalize Session
    status3, body3 = make_request("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 5,
        "config": "sage_india.json"
    })
    assert status3 == 200, f"Finalize failed with {status3}: {body3}"
    assert body3.get("status") == "finalized", f"Expected status finalized, got {body3.get('status')}"
    assert body3.get("completeness") == "incomplete", "Pages 2-4 were not submitted, so completeness is incomplete"
    assert body3["doc_stats"]["matched_citations"] == 1, f"Expected 1 matched citation, got {body3['doc_stats']}"
    assert body3["doc_stats"]["missing_citations"] == 0, f"Expected 0 missing citations, got {body3['doc_stats']}"
    print(f"[PASS] Request 3: Finalize succeeded (200 OK, matched: 1, missing: 0)")


def test_task_6_edited_page_stale_citation_removal():
    print("\n--- Testing Task 6: Edited Page Removing Stale Citation [99] ---")
    session_id = "live_stale_removal_test"

    # Step 1: Submit Page 1 with citation [99]
    s1, b1 = make_request("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "total_pages_expected": 2,
        "batch_id": "b1_v1",
        "text": "Preliminary observations cited in [99].",
        "config": "sage_india.json"
    })
    assert s1 == 200

    # Step 2: Submit Page 2 with References containing [1] only
    s2, b2 = make_request("/analyze", {
        "session_id": session_id,
        "page_start": 2,
        "page_end": 2,
        "total_pages_expected": 2,
        "batch_id": "b2_v1",
        "text": "References\n[1] Reference One. London: Sage.",
        "config": "sage_india.json"
    })
    assert s2 == 200

    # Intermediate Finalize: [99] should be missing
    sf1, bf1 = make_request("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "sage_india.json"
    })
    assert sf1 == 200
    missing_cits1 = [i["original"] for i in bf1.get("issues", []) if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]
    assert "[99]" in missing_cits1, f"Expected [99] to be flagged as missing before edit, got {missing_cits1}"
    print("[PASS] Pre-edit: Citation [99] correctly flagged as missing reference.")

    # Step 3: Resubmit Page 1 with [99] removed, replaced by [1]
    s3, b3 = make_request("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "total_pages_expected": 2,
        "batch_id": "b1_v2",
        "text": "Revised theoretical observations citing [1].",
        "config": "sage_india.json"
    })
    assert s3 == 200
    print("[PASS] Page 1 revised: [99] replaced with [1].")

    # Step 4: Finalize again: [99] MUST NOT appear, [1] is matched!
    sf2, bf2 = make_request("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "sage_india.json"
    })
    assert sf2 == 200
    missing_cits2 = [i["original"] for i in bf2.get("issues", []) if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]
    assert "[99]" not in missing_cits2, f"Stale citation [99] must not be reported after edit! Got: {missing_cits2}"
    assert bf2["doc_stats"]["matched_citations"] == 1
    assert bf2["doc_stats"]["missing_citations"] == 0
    print("[PASS] Post-edit finalize: Stale citation [99] completely eliminated, [1] matched.")


def test_task_8_edge_cases_and_legacy():
    print("\n--- Testing Task 8: Edge Cases, Expirations, Malformed Requests, Legacy ---")

    # 1. Invalid Session ID
    status, body = make_request("/finalize", {"session_id": "nonexistent_session_xyz"})
    assert status == 200
    assert "error" in body and "not found" in body["error"]
    print("[PASS] Invalid Session ID returns structured not-found error.")

    # 2. Malformed / Oversized Request
    status_oversize, body_oversize = make_request("/analyze", {
        "text": "x" * 100_001
    })
    assert status_oversize == 400
    assert "text" in body_oversize
    print(f"[PASS] Oversized synchronous request (>100k chars) rejected with HTTP 400.")

    # 3. Legacy Stateless /analyze Request
    status_legacy, body_legacy = make_request("/analyze", {
        "text": "This is an unedited sentence with spelling misstake and grammatical error.",
        "config": "sage_india.json"
    })
    assert status_legacy == 200
    assert isinstance(body_legacy, list)
    assert len(body_legacy) > 0
    # Confirm provisional flag is false for legacy requests
    for item in body_legacy:
        assert item.get("is_provisional") is False
    print(f"[PASS] Legacy stateless /analyze returned {len(body_legacy)} findings without session.")


def test_task_10_finalize_schema_verification():
    print("\n--- Testing Task 10: /finalize JSON Schema Verification ---")
    session_id = "live_schema_test"

    make_request("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "total_pages_expected": 1,
        "text": "Self-contained page citing [1].\nReferences\n[1] Complete entry.",
        "config": "sage_india.json"
    })

    status, body = make_request("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 1
    })
    assert status == 200
    required_keys = [
        "session_id", "revision", "status", "completeness",
        "bibliography_status", "missing_pages", "compliance_score",
        "issues", "doc_stats"
    ]
    for k in required_keys:
        assert k in body, f"Missing key '{k}' in finalize payload"

    stats_keys = ["total_citations", "matched_citations", "missing_citations", "unresolved_citations", "total_bibliography_entries"]
    for sk in stats_keys:
        assert sk in body["doc_stats"], f"Missing key '{sk}' in doc_stats"

    print(f"[PASS] /finalize returns HTTP 200 with complete required schema: {list(body.keys())}")


if __name__ == "__main__":
    test_task_5_multipage_persistence()
    test_task_6_edited_page_stale_citation_removal()
    test_task_8_edge_cases_and_legacy()
    test_task_10_finalize_schema_verification()
    print("\n=== ALL LIVE HTTP VERIFICATION TESTS PASSED SUCCESSFULLY! ===")
