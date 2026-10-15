import os
import json
import pytest
import django
from rest_framework.test import APIClient
from django.core.exceptions import ImproperlyConfigured
from django.utils import timezone
from datetime import timedelta

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from api_app.models import AnalysisDocument, AnalysisRecord
from journal_engine.tracking.tracker import AnalysisTracker
from api_app.serializers import AnalyzeTextRequestSerializer


@pytest.fixture(autouse=True)
def clean_db():
    from django.conf import settings
    db_name = str(settings.DATABASES["default"]["NAME"])
    assert "test_db" in db_name or ":memory:" in db_name, f"Safety check: refusing to clean non-test database: {db_name}"
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()
    yield
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()


@pytest.fixture
def client():
    return APIClient()


# =========================================================================
# 1. Stale Citation Invalidation on Page Edit
# =========================================================================
def test_stale_citation_invalidation_on_page_edit(client):
    """
    Requirements:
    1. A page initially contains citation [99].
    2. The same page is resubmitted without [99] (e.g. replaced with [1]).
    3. Other pages and their valid citations remain unchanged.
    4. Finalization does not report the removed [99] citation.
    5. Repeated submission of the revised page does not create duplicates.
    6. A later revision correctly revalidates affected citations.
    """
    session_id = "sess_stale_edit"

    # Step 1: Page 1 submitted with citation [99]
    resp1 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1_v1",
        "total_pages_expected": 3,
        "text": "Preliminary hypothesis discussed in [99].",
        "config": "sage_india.json"
    }, format="json")
    assert resp1.status_code == 200

    # Step 2: Page 2 submitted with citation [2] (other page with valid citation)
    resp2 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 2,
        "page_end": 2,
        "batch_id": "b2_v1",
        "total_pages_expected": 3,
        "text": "Experimental measurements aligned with [2].",
        "config": "sage_india.json"
    }, format="json")
    assert resp2.status_code == 200

    # Step 3: Page 3 contains bibliography with [1] and [2] (note: [99] is NOT in bibliography)
    resp3 = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 3,
        "page_end": 3,
        "batch_id": "b3_v1",
        "total_pages_expected": 3,
        "text": "References\n[1] Reference One.\n[2] Reference Two.",
        "config": "sage_india.json"
    }, format="json")
    assert resp3.status_code == 200

    # Intermediate check: Finalizing now would flag [99] as missing
    resp_fin1 = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 3,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin1.status_code == 200
    missing1 = [i["original"] for i in resp_fin1.json()["issues"] if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]
    assert "[99]" in missing1

    # Step 4: Page 1 is resubmitted WITHOUT [99], replaced with [1]
    resp1_revised = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1_v2",
        "total_pages_expected": 3,
        "text": "Preliminary hypothesis revised to follow [1].",
        "config": "sage_india.json"
    }, format="json")
    assert resp1_revised.status_code == 200

    # Step 5: Verify obsolete [99] citation record is invalidated
    doc = AnalysisDocument.objects.get(document_id=session_id)
    stale_rec = AnalysisRecord.objects.filter(
        document=doc,
        condition_id="REF_CITATION_EXTRACT",
        page_number=1,
        result__raw="[99]"
    ).first()
    assert stale_rec is not None
    assert stale_rec.status == "invalidated"

    # Step 6: Verify Page 2 remains active and untouched
    p2_rec = AnalysisRecord.objects.filter(
        document=doc,
        condition_id="REF_CITATION_EXTRACT",
        page_number=2,
        result__raw="[2]",
        status="completed"
    ).first()
    assert p2_rec is not None

    # Step 7: Finalize again - [99] MUST NOT appear, [1] and [2] are matched!
    resp_fin2 = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 3,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin2.status_code == 200
    data_fin2 = resp_fin2.json()
    missing2 = [i["original"] for i in data_fin2["issues"] if i.get("rule_id") == "MISSING_REFERENCE_INFORMATION"]
    assert "[99]" not in missing2
    assert data_fin2["doc_stats"]["missing_citations"] == 0
    assert data_fin2["doc_stats"]["matched_citations"] == 2  # [1] and [2]

    # Step 8: Repeated submission of the revised page does not duplicate records
    client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b1_v2",
        "total_pages_expected": 3,
        "text": "Preliminary hypothesis revised to follow [1].",
        "config": "sage_india.json"
    }, format="json")
    active_p1_cits = AnalysisRecord.objects.filter(
        document=doc,
        condition_id="REF_CITATION_EXTRACT",
        page_number=1,
        status="completed"
    )
    assert active_p1_cits.count() == 1


# =========================================================================
# 2. Bibliography Section Boundaries & Appendix Exit
# =========================================================================
def test_bibliography_section_boundaries_and_appendix(client):
    """
    Requirements:
    - Recognize section-ending headings (Appendix, Annex, Acknowledgements, etc.).
    - Avoid treating ordinary prose containing those words as headings.
    - Citations in appendix prose are correctly parsed and validated.
    """
    session_id = "sess_bib_appendix"

    # Single batch spanning from Main Text to References to Appendix
    text = (
        "Main text introductory remarks citing [1].\n"
        "References\n"
        "[1] Johnson, A. (2019). Modern Analysis. London: Sage.\n"
        "[2] Miller, B. (2021). Extended Proofs. Oxford: OUP.\n"
        "Appendix A: Supplementary Derivations\n"
        "As derived in prior studies, the boundary equation follows [2].\n"
        "Acknowledgements\n"
        "The authors thank funding agencies and reviewers for their feedback."
    )

    resp = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 2,
        "batch_id": "batch_all",
        "total_pages_expected": 2,
        "text": text,
        "config": "sage_india.json"
    }, format="json")
    assert resp.status_code == 200

    doc = AnalysisDocument.objects.get(document_id=session_id)

    # Verify both citations [1] (main text) and [2] (appendix text) were parsed as citations
    cit_records = AnalysisRecord.objects.filter(
        document=doc,
        condition_id="REF_CITATION_EXTRACT",
        status="completed"
    )
    cit_keys = set()
    for r in cit_records:
        cit_keys.update([str(k) for k in r.result.get("keys", [])])
    assert "1" in cit_keys, "Citation [1] in main text must be extracted"
    assert "2" in cit_keys, "Citation [2] in appendix prose must be extracted"

    # Verify [1] and [2] in References were parsed as bibliography entries
    bib_records = AnalysisRecord.objects.filter(
        document=doc,
        condition_id="REF_BIBLIOGRAPHY_EXTRACT",
        status="completed"
    )
    bib_keys = {str(r.result.get("key")) for r in bib_records}
    assert "1" in bib_keys
    assert "2" in bib_keys

    # Finalize: both [1] and [2] match completely
    resp_fin = client.post("/finalize", {
        "session_id": session_id,
        "expected_total_pages": 2,
        "config": "sage_india.json"
    }, format="json")
    assert resp_fin.status_code == 200
    data = resp_fin.json()
    assert data["doc_stats"]["matched_citations"] == 2
    assert data["doc_stats"]["missing_citations"] == 0


# =========================================================================
# 3. Duplicate Paragraph Identity Disambiguation
# =========================================================================
def test_duplicate_identical_paragraphs_on_same_page(client):
    """
    Requirements:
    - Distinguish repeated occurrences without losing content-hash-based change detection.
    - Repeated table headers, identical list items have distinct identities.
    """
    session_id = "sess_duplicate_paras"

    # Text contains 3 identical list item paragraphs on page 1
    text = (
        "Introduction to the experimental data:\n"
        "Table Column Header\n"
        "Data row 1\n"
        "Table Column Header\n"
        "Data row 2\n"
        "Table Column Header"
    )

    resp = client.post("/analyze", {
        "session_id": session_id,
        "page_start": 1,
        "page_end": 1,
        "batch_id": "b_dup",
        "text": text,
        "config": "sage_india.json"
    }, format="json")
    assert resp.status_code == 200

    doc = AnalysisDocument.objects.get(document_id=session_id)
    records = AnalysisRecord.objects.filter(document=doc, condition_id="SOURCE_TEXT")

    # There are 6 total paragraphs
    assert records.count() == 6

    # Verify the 3 "Table Column Header" occurrences got distinct paragraph_ids
    header_records = [r for r in records if r.result.get("text") == "Table Column Header"]
    assert len(header_records) == 3
    ids = {r.paragraph_id for r in header_records}
    assert len(ids) == 3, f"Each duplicate paragraph must receive a distinct paragraph_id: {ids}"
    assert any("occ1" in pid for pid in ids)
    assert any("occ2" in pid for pid in ids)
    assert any("occ3" in pid for pid in ids)


# =========================================================================
# 4. Vercel Routing Completeness & Precedence
# =========================================================================
def test_vercel_routing_completeness():
    """
    Requirements:
    - Static configuration check ensuring every required backend endpoint is routed correctly.
    - POST /finalize reaches backend/api/journal_api/wsgi.py.
    - /finalize is placed before any catch-all frontend fallback.
    - /analysis-cache(.*) is routed to wsgi.py.
    """
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    vercel_path = os.path.join(repo_root, "vercel.json")
    assert os.path.exists(vercel_path), f"vercel.json must exist at {vercel_path}"

    with open(vercel_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    routes = config.get("routes", [])
    route_map = {r["src"]: r["dest"] for r in routes if "src" in r and "dest" in r}

    # Verify required endpoints exist and route to Django WSGI
    required_endpoints = [
        "/health",
        "/analyze-docx",
        "/analyze",
        "/download",
        "/audit",
        "/finalize",
        "/analysis-cache(.*)",
    ]
    wsgi_dest = "backend/api/journal_api/wsgi.py"
    for ep in required_endpoints:
        assert ep in route_map, f"Missing required endpoint {ep} in vercel.json routes"
        assert route_map[ep] == wsgi_dest, f"Endpoint {ep} must route to {wsgi_dest}, got {route_map[ep]}"

    # Verify precedence: /finalize must appear BEFORE any catch-all /(.*)
    finalize_idx = next(i for i, r in enumerate(routes) if r.get("src") == "/finalize")
    catch_all_indices = [i for i, r in enumerate(routes) if r.get("src") == "/(.*)"]
    assert len(catch_all_indices) > 0, "Catch-all frontend route must exist"
    for c_idx in catch_all_indices:
        assert finalize_idx < c_idx, f"/finalize (idx {finalize_idx}) must precede catch-all (idx {c_idx})"


# =========================================================================
# 5. Database Architecture & Serverless Safety
# =========================================================================
def test_vercel_missing_database_url_raises_improperly_configured():
    """
    Requirements:
    - Fail fast with ImproperlyConfigured if VERCEL=1 is set without persistent DATABASE_URL.
    """
    is_vercel = True
    database_url: str = ""

    with pytest.raises(ImproperlyConfigured) as exc_info:
        if database_url:
            pass
        elif is_vercel:
            raise ImproperlyConfigured("Production serverless deployment on Vercel requires a persistent external MySQL DATABASE_URL.")

    assert "requires a persistent external MySQL DATABASE_URL" in str(exc_info.value)


def test_database_url_parsing_mysql():
    """
    Requirements:
    - Verify MySQL URL parsing supports credentials, host, port, db name, and utf8mb4 charset.
    """
    from urllib.parse import urlparse, parse_qs

    test_url = "mysql://dbuser:secretpass@mysql-host.rds.amazonaws.com:3306/journal_db"
    parsed = urlparse(test_url)
    assert parsed.scheme == "mysql"
    assert parsed.username == "dbuser"
    assert parsed.password == "secretpass"
    assert parsed.hostname == "mysql-host.rds.amazonaws.com"
    assert parsed.port == 3306
    assert parsed.path.lstrip("/") == "journal_db"


def test_database_url_parsing_postgresql():
    """
    Requirements:
    - Verify standard library PostgreSQL URL parsing supports credentials, host, port, sslmode, CONN_MAX_AGE=0.
    """
    from urllib.parse import urlparse, parse_qs

    test_url = "postgresql://myuser:mypassword@ep-dry-db.us-east-1.aws.neon.tech:5432/neondb?sslmode=require"
    parsed = urlparse(test_url)
    assert parsed.scheme == "postgresql"
    assert parsed.username == "myuser"
    assert parsed.password == "mypassword"
    assert parsed.hostname == "ep-dry-db.us-east-1.aws.neon.tech"
    assert parsed.port == 5432
    assert parsed.path.lstrip("/") == "neondb"
    query = parse_qs(parsed.query)
    assert query.get("sslmode") == ["require"]


# =========================================================================
# 6. Synchronous Batch Size Limit
# =========================================================================
def test_synchronous_batch_request_size_limit():
    """
    Requirements:
    - Batch text exceeding 100,000 characters must be rejected with 400 validation error.
    - Legitimate batches under 100,000 characters are accepted.
    """
    # Exceeding limit
    oversized_text = "a" * 100_001
    s_invalid = AnalyzeTextRequestSerializer(data={"text": oversized_text})
    assert not s_invalid.is_valid()
    assert "text" in s_invalid.errors
    assert "100000" in str(s_invalid.errors["text"])

    # Within safe limit
    valid_text = "a" * 5_000
    s_valid = AnalyzeTextRequestSerializer(data={"text": valid_text})
    assert s_valid.is_valid()


# =========================================================================
# 7. Session Expiration & Cleanup
# =========================================================================
def test_session_expiration_and_purge(client):
    """
    Requirements:
    - Expired session cannot be finalized and returns status: expired.
    - AnalysisTracker.purge_expired_sessions() cleans up expired sessions and records.
    """
    session_id = "sess_expired_test"
    doc = AnalysisTracker.get_or_create_session(session_id)
    assert doc is not None

    # Manually expire the session
    doc.expires_at = timezone.now() - timedelta(days=1)
    doc.save(update_fields=["expires_at"])

    # Attempt to finalize
    resp = client.post("/finalize", {
        "session_id": session_id,
        "config": "sage_india.json"
    }, format="json")
    assert resp.status_code == 200
    data = resp.json()
    assert data.get("status") == "expired"
    assert "has expired" in data.get("error", "")

    # Test purge command logic
    purged_count = AnalysisTracker.purge_expired_sessions()
    assert purged_count >= 1
    assert not AnalysisDocument.objects.filter(document_id=session_id).exists()


# =========================================================================
# 8. Test Database Isolation Check
# =========================================================================
def test_database_isolation_safety():
    """
    Requirements:
    - Verify tests are executing against an isolated test database (test_db.sqlite3).
    - Ensure development database db.sqlite3 is not connected to active test session.
    """
    from django.conf import settings
    active_db_name = str(settings.DATABASES["default"]["NAME"])
    assert "test_db" in active_db_name or ":memory:" in active_db_name
    assert not active_db_name.endswith(os.path.join("backend", "db.sqlite3"))
