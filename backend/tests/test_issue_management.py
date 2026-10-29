"""
backend/tests/test_issue_management.py

Comprehensive regression test suite for the Issue Management System across all supported journal standards:
1. Filters & Category counts: Spelling, Grammar, Punctuation, Numbers, Symbols, Structure, References, Style.
2. Selection persistence: Accumulation from multiple manual selections, deduplication, and distinct occurrence separation.
3. Issue lifecycle: Active -> Resolved / Dismissed / Auto-resolved, with persistence across re-analysis and storage.
4. Citation logic: Pending Validation on partial selection, auto-resolution upon reference discovery, confirmed missing only on full document, and separate counts.
5. Full-document reconciliation: Merging selection findings with full document without loss or duplicates, and invalidation on edits.
6. Single source of truth: All views and counts derive from the canonical issue collection.
7. Multi-standard verification: Tested across JSD, Sage India, and UniSC / Risepoint.
"""

import os
import re
import json
import pytest
import django
from rest_framework.test import APIClient

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
django.setup()

from api_app.models import AnalysisDocument, AnalysisRecord


@pytest.fixture(autouse=True)
def clean_db():
    from django.conf import settings
    db_name = str(settings.DATABASES["default"]["NAME"])
    assert "test_db" in db_name or ":memory:" in db_name, f"Safety check: refusing to clean non-test db: {db_name}"
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()
    yield
    AnalysisRecord.objects.all().delete()
    AnalysisDocument.objects.all().delete()


@pytest.fixture
def client():
    return APIClient()


SUPPORTED_STANDARDS = ["jsd.json", "sage_india.json", "unisc_risepoint.json"]


# =========================================================================
# 1. Multi-Standard Backend Citation Validation Tests
# =========================================================================
@pytest.mark.parametrize("config_name", SUPPORTED_STANDARDS)
def test_selection_citation_pending_validation_across_all_standards(client, config_name):
    """
    On any supported standard, analyzing a selection with an in-text citation whose
    reference is not in the selection must mark the citation as Pending Validation
    (provisional, Info severity), never confirmed missing.
    """
    selected_text = "Clinical trial evidence was synthesized recently (Smith, 2021) in dermatological care."
    resp = client.post("/analyze", {
        "text": selected_text,
        "is_selection": True,
        "config": config_name,
        "target_language": "uk"
    }, format="json")

    assert resp.status_code == 200
    data = resp.json()

    # Find citation issues
    citation_issues = [
        i for i in data
        if "Smith, 2021" in i.get("original", "") or i.get("category") == "References"
    ]
    assert len(citation_issues) >= 1

    for cit in citation_issues:
        if "Smith" in cit.get("original", ""):
            assert cit.get("is_provisional") is True
            assert cit.get("severity") == "Info"
            assert cit.get("validation_outcome") in ("pending_document_validation", "provisional")
            assert cit.get("status") in ("Pending Validation", "Unresolved")
            # Must NOT be flagged as confirmed missing or Error
            assert cit.get("severity") != "Error"
            assert cit.get("validation_outcome") != "confirmed_missing"


@pytest.mark.parametrize("config_name", SUPPORTED_STANDARDS)
def test_full_document_matches_references_across_all_standards(client, config_name):
    """
    In a complete document containing both the citation and its reference entry,
    the citation must be matched, resulting in 0 missing reference errors across all standards.
    """
    full_text = (
        "Introduction: Clinical observations in surgical treatments.\n"
        "Methods: Trial protocols were evaluated (Smith, 2021) across cohorts.\n"
        "Discussion: Findings demonstrate consistency with previous research.\n"
        "References\n"
        "Smith, J. (2021). Clinical dermatology and therapeutic protocols. Journal of Surgical Dermatology, 5(2), 101-110."
    )
    resp = client.post("/analyze", {
        "text": full_text,
        "is_selection": False,
        "config": config_name,
        "target_language": "uk"
    }, format="json")

    assert resp.status_code == 200
    data = resp.json()

    # No confirmed missing reference errors for Smith, 2021
    missing_smith = [
        i for i in data
        if "Smith" in i.get("original", "") and i.get("validation_outcome") == "confirmed_missing"
    ]
    assert len(missing_smith) == 0


@pytest.mark.parametrize("config_name", SUPPORTED_STANDARDS)
def test_full_document_confirms_missing_reference_across_all_standards(client, config_name):
    """
    In full document analysis with a References section present, a citation lacking
    a bibliography entry must be confirmed missing (Severity: Error).
    """
    full_text = (
        "Introduction: Clinical observations in modern care.\n"
        "Methods: Historical guidelines (UnreferencedAuthor, 2019) were referenced.\n"
        "Discussion: Consistent results.\n"
        "References\n"
        "OtherAuthor, A. (2020). Standard dermatology reference text. Academic Press."
    )
    resp = client.post("/analyze", {
        "text": full_text,
        "is_selection": False,
        "config": config_name,
        "target_language": "uk"
    }, format="json")

    assert resp.status_code == 200
    data = resp.json()

    missing_cit = [
        i for i in data
        if "UnreferencedAuthor" in i.get("original", "")
    ]
    assert len(missing_cit) >= 1
    assert any(
        i.get("severity") == "Error" and (
            i.get("validation_outcome") == "confirmed_missing" or
            i.get("rule_id") in ("MISSING_REFERENCE_INFORMATION", "CE_REFERENCE_INTEGRITY_001")
        )
        for i in missing_cit
    )


# =========================================================================
# 2. Canonical Issue Store Reference Implementation & Regression Suite
# =========================================================================
class PythonCanonicalIssueStore:
    """
    Exact Python mirror of CanonicalIssueStore from frontend/word_addin/src/taskpane.js.
    Validates selection accumulation, deduplication, occurrence separation,
    citation lifecycle, persistence, and reactive count calculations.
    """
    def __init__(self, profile="jsd.json"):
        self.profile = profile
        self.issues = {}
        self.userStatuses = {}
        self.docValidationStatus = "unvalidated"

    def get_issue_key(self, issue):
        g_idx = issue.get("global_para_index", issue.get("para_index", -1))
        char_start = issue.get("char_start", 0)
        rule_id = issue.get("rule_id", "")
        orig = (issue.get("original") or "").strip()

        citation_rules = [
            "REF_CITATION_EXTRACT", "REF_CITATION_MISSING", "REF_CITATION_RESOLVED",
            "MISSING_REFERENCE_INFORMATION", "CE_REFERENCE_INTEGRITY_001",
            "JSD_REF_AUTHOR_DATE_APA7", "REF_AUTHOR_DATE_APA7"
        ]
        if rule_id in citation_rules or (issue.get("category") == "References" and re.match(r"^\(?[A-Za-z]+[,\s]+\d{4}\)?$", orig)):
            rule_id = "CITATION_REF"

        nav_ctx = (issue.get("navigation_context") or "").strip()
        anchor = nav_ctx[:30] if (char_start == 0 and nav_ctx) else f"c{char_start}"
        return f"para::{g_idx}::{anchor}::{rule_id}::{orig}"

    def get_issue(self, key):
        return self.issues.get(key)

    def set_issue_status(self, key, new_status, meta=None):
        if key in self.issues:
            issue = self.issues[key]
            issue["status"] = new_status
            if new_status == "resolved":
                issue["resolved"] = True
                issue["dismissed"] = False
                issue["resolved_by"] = (meta.get("resolved_by") if meta else "user_manual")
            elif new_status == "dismissed":
                issue["dismissed"] = True
                issue["resolved"] = False
                issue["resolved_by"] = (meta.get("resolved_by") if meta else "user_dismissed")
            elif new_status == "active":
                issue["resolved"] = False
                issue["dismissed"] = False
                issue["resolved_by"] = None
            self.userStatuses[key] = {
                "status": new_status,
                "resolved_by": issue.get("resolved_by"),
            }

    def auto_resolve_matching_citations(self, ref_texts):
        if not ref_texts:
            return 0
        resolved_count = 0
        comb_ref_text = "\n".join(ref_texts).lower()

        for key, iss in self.issues.items():
            st = iss.get("status", "active")
            is_prov = iss.get("is_provisional") or iss.get("validation_outcome") in ("pending_document_validation", "provisional")
            is_cit = iss.get("category") == "References" or "citation" in (iss.get("rule_id") or "").lower()

            if is_cit and is_prov and st not in ("resolved", "dismissed"):
                orig = iss.get("original") or ""
                m = re.search(r"([A-Za-z]+)[,\s]+(\d{4})", orig)
                if m:
                    auth = m.group(1).lower()
                    yr = m.group(2)
                    if auth in comb_ref_text and yr in comb_ref_text:
                        iss["status"] = "resolved"
                        iss["resolved"] = True
                        iss["resolved_by"] = "reference_matched"
                        iss["is_provisional"] = False
                        iss["validation_outcome"] = "matched"
                        self.userStatuses[key] = {
                            "status": "resolved",
                            "resolved_by": "reference_matched",
                        }
                        resolved_count += 1
        return resolved_count

    def add_or_update_selection(self, new_issues, analyzed_indices=None, raw_para_texts=None):
        analyzed_indices = analyzed_indices or []
        raw_para_texts = raw_para_texts or []

        # 1. Identify reference texts
        ref_texts = []
        is_ref_section = False
        for p_idx, text in enumerate(raw_para_texts):
            clean = text.strip()
            if re.match(r"^(references|bibliography)\b", clean, re.IGNORECASE):
                is_ref_section = True
            if is_ref_section or len(re.findall(r"\(\d{4}\)|\b\d{4}\b", clean)) >= 1:
                ref_texts.append(clean)

        if ref_texts:
            self.auto_resolve_matching_citations(ref_texts)

        # 2. Add or update new issues
        incoming_keys_by_para = {}
        for raw_iss in new_issues:
            iss = dict(raw_iss)
            key = self.get_issue_key(iss)
            iss["canonicalKey"] = key
            p_idx = iss.get("global_para_index", iss.get("para_index", -1))

            if p_idx not in incoming_keys_by_para:
                incoming_keys_by_para[p_idx] = set()
            incoming_keys_by_para[p_idx].add(key)

            # Preserve user decision if existing
            if key in self.userStatuses:
                saved = self.userStatuses[key]
                iss["status"] = saved["status"]
                iss["resolved"] = (saved["status"] == "resolved")
                iss["dismissed"] = (saved["status"] == "dismissed")
                if saved.get("resolved_by"):
                    iss["resolved_by"] = saved["resolved_by"]
            else:
                if iss.get("status") == "Resolved" or iss.get("resolved_by") == "reference_matched":
                    iss["status"] = "resolved"
                    iss["resolved"] = True
                elif iss.get("validation_outcome") in ("pending_document_validation", "provisional") or iss.get("is_provisional"):
                    iss["status"] = "pending_validation"
                    iss["resolved"] = False
                    iss["dismissed"] = False
                elif iss.get("status") not in ("resolved", "dismissed"):
                    iss["status"] = "active"
                    iss["resolved"] = False
                    iss["dismissed"] = False

            self.issues[key] = iss

        # 3. Clean paragraph resolution: if paragraph was reanalyzed and previous active issue is no longer reported
        for p_idx in analyzed_indices:
            incoming = incoming_keys_by_para.get(p_idx, set())
            for key, iss in list(self.issues.items()):
                iss_para = iss.get("global_para_index", iss.get("para_index", -1))
                if iss_para == p_idx and key not in incoming and iss.get("status") == "active":
                    iss["status"] = "resolved"
                    iss["resolved"] = True
                    iss["resolved_by"] = "auto_verified"

    def reconcile_full_document(self, doc_issues):
        self.docValidationStatus = "validated"
        doc_keys = set()
        incoming_by_para = {}

        for raw_iss in doc_issues:
            iss = dict(raw_iss)
            key = self.get_issue_key(iss)
            iss["canonicalKey"] = key
            doc_keys.add(key)
            p_idx = iss.get("global_para_index", iss.get("para_index", -1))
            if p_idx not in incoming_by_para:
                incoming_by_para[p_idx] = set()
            incoming_by_para[p_idx].add(key)

            if key in self.userStatuses:
                saved = self.userStatuses[key]
                iss["status"] = saved["status"]
                iss["resolved"] = (saved["status"] == "resolved")
                iss["dismissed"] = (saved["status"] == "dismissed")
                iss["resolved_by"] = saved.get("resolved_by")
            else:
                if iss.get("validation_outcome") == "confirmed_missing" or iss.get("rule_id") == "REF_CITATION_MISSING":
                    iss["status"] = "confirmed_missing"
                    iss["severity"] = "Error"
                elif iss.get("validation_outcome") == "matched" or iss.get("status") == "Resolved":
                    iss["status"] = "resolved"
                    iss["resolved"] = True
                else:
                    iss["status"] = "active"

            self.issues[key] = iss

        # Existing pending validation citations without matching doc issues become confirmed missing
        is_unisc = "unisc" in (self.profile or "").lower()
        keys_to_delete = []
        for key, iss in list(self.issues.items()):
            r_id = iss.get("rule_id", "")
            is_space_rule = r_id in ("SPACING_MULTIPLE", "MULTIPLE_SPACES", "LANG_GRAMMAR_CONSECUTIVE_SPACES", "LANG_GRAMMAR_WHITESPACE_RULE", "CONSECUTIVE_SPACES", "WHITESPACE_RULE") or "_CONSECUTIVE_SPACES" in r_id or "_WHITESPACE_RULE" in r_id
            if key not in doc_keys:
                if is_unisc and is_space_rule:
                    keys_to_delete.append(key)
                elif iss.get("status") == "pending_validation" or iss.get("validation_outcome") == "pending_document_validation":
                    iss["status"] = "confirmed_missing"
                    iss["severity"] = "Error"
                    iss["message"] = f"Citation '{iss.get('original', '')}' is confirmed missing from document references."
                elif iss.get("status") == "active" and (iss.get("global_para_index", -1) in incoming_by_para or not incoming_by_para):
                    iss["status"] = "resolved"
                    iss["resolved"] = True
                    iss["resolved_by"] = "full_doc_clean"
            elif is_unisc and is_space_rule:
                keys_to_delete.append(key)

        for k in keys_to_delete:
            self.issues.pop(k, None)
            self.userStatuses.pop(k, None)

    def get_counts(self):
        c = {
            "totalActive": 0, "errors": 0, "warnings": 0,
            "pending": 0, "confirmedMissing": 0, "needsReview": 0,
            "resolved": 0, "dismissed": 0,
            "spelling": 0, "grammar": 0, "punctuation": 0,
            "numbers": 0, "symbols": 0, "structure": 0,
            "references": 0, "wording": 0,
        }

        category_map = {
            "spelling": "spelling", "typo": "spelling",
            "grammar": "grammar", "syntax": "grammar",
            "punctuation": "punctuation",
            "numbers": "numbers", "units": "numbers",
            "symbols": "symbols",
            "structure": "structure", "metadata": "structure", "formatting": "structure",
            "references": "references", "citation": "references", "citations": "references",
            "style": "wording", "usage": "wording", "wording": "wording",
        }

        for iss in self.issues.values():
            st = iss.get("status", "active")
            sev = (iss.get("severity") or "warning").lower()
            cat = category_map.get((iss.get("category") or "").lower(), "wording")

            if st == "resolved":
                c["resolved"] += 1
            elif st == "dismissed":
                c["dismissed"] += 1
            elif st == "pending_validation":
                c["pending"] += 1
                c["totalActive"] += 1
                c[cat] += 1
            elif st == "confirmed_missing":
                c["confirmedMissing"] += 1
                c["totalActive"] += 1
                c["errors"] += 1
                c[cat] += 1
            elif st == "needs_review":
                c["needsReview"] += 1
                c["totalActive"] += 1
                c["warnings"] += 1
                c[cat] += 1
            else:
                c["totalActive"] += 1
                if sev == "error":
                    c["errors"] += 1
                else:
                    c["warnings"] += 1
                c[cat] += 1

        return c


# =========================================================================
# 3. Store Unit Regression Tests
# =========================================================================
def test_selection_accumulation_and_distinct_occurrences():
    """
    Multiple selections must accumulate findings rather than overwriting.
    Two occurrences of the same misspelled word at different character offsets
    in the same paragraph must remain distinct issues.
    """
    store = PythonCanonicalIssueStore()

    # Selection 1: Paragraph 1 has two identical typos at different offsets
    sel1_issues = [
        {"global_para_index": 1, "char_start": 10, "rule_id": "SPELL_001", "original": "recieve", "category": "Spelling"},
        {"global_para_index": 1, "char_start": 45, "rule_id": "SPELL_001", "original": "recieve", "category": "Spelling"},
    ]
    store.add_or_update_selection(sel1_issues, analyzed_indices=[1], raw_para_texts=["", "text"])

    assert len(store.issues) == 2
    keys = list(store.issues.keys())
    assert keys[0] != keys[1]
    counts = store.get_counts()
    assert counts["totalActive"] == 2
    assert counts["spelling"] == 2

    # Selection 2: Paragraph 4 has a grammar issue -> must accumulate, not overwrite P[1]
    sel2_issues = [
        {"global_para_index": 4, "char_start": 5, "rule_id": "GRAMMAR_001", "original": "they is", "category": "Grammar"}
    ]
    store.add_or_update_selection(sel2_issues, analyzed_indices=[4], raw_para_texts=["text"])

    assert len(store.issues) == 3
    counts = store.get_counts()
    assert counts["totalActive"] == 3
    assert counts["spelling"] == 2
    assert counts["grammar"] == 1


def test_reanalyzing_selection_deduplicates_without_growing():
    """
    Re-analyzing the exact same selection updates existing issues without adding duplicates.
    """
    store = PythonCanonicalIssueStore()

    sel_issues = [
        {"global_para_index": 2, "char_start": 12, "rule_id": "PUNCT_COMMA", "original": ",,", "category": "Punctuation"}
    ]
    store.add_or_update_selection(sel_issues, analyzed_indices=[2], raw_para_texts=["text"])
    assert len(store.issues) == 1

    # Re-analyze identical paragraph
    store.add_or_update_selection(sel_issues, analyzed_indices=[2], raw_para_texts=["text"])
    assert len(store.issues) == 1
    assert store.get_counts()["totalActive"] == 1
    assert store.get_counts()["punctuation"] == 1


def test_resolve_dismiss_persistence_across_reanalysis():
    """
    User actions (Resolve and Dismiss) persist across subsequent analyses and reloads.
    """
    store = PythonCanonicalIssueStore()

    iss1 = {"global_para_index": 1, "char_start": 10, "rule_id": "SPELL_001", "original": "teh", "category": "Spelling"}
    iss2 = {"global_para_index": 1, "char_start": 30, "rule_id": "PUNCT_COLON", "original": ";", "category": "Punctuation"}
    store.add_or_update_selection([iss1, iss2], analyzed_indices=[1])

    k1 = store.get_issue_key(iss1)
    k2 = store.get_issue_key(iss2)

    # User resolves iss1 and dismisses iss2
    store.set_issue_status(k1, "resolved", {"resolved_by": "user_manual"})
    store.set_issue_status(k2, "dismissed", {"resolved_by": "user_dismissed"})

    counts = store.get_counts()
    assert counts["totalActive"] == 0
    assert counts["resolved"] == 1
    assert counts["dismissed"] == 1
    assert counts["spelling"] == 0
    assert counts["punctuation"] == 0

    # Subsequent re-analysis of paragraph 1 must preserve resolved and dismissed status
    store.add_or_update_selection([iss1, iss2], analyzed_indices=[1])
    iss1_stored = store.get_issue(k1)
    iss2_stored = store.get_issue(k2)
    assert iss1_stored is not None
    assert iss2_stored is not None
    assert iss1_stored["status"] == "resolved"
    assert iss2_stored["status"] == "dismissed"
    counts_after = store.get_counts()
    assert counts_after["totalActive"] == 0
    assert counts_after["resolved"] == 1
    assert counts_after["dismissed"] == 1


def test_citation_auto_resolution_when_reference_appears_in_later_selection():
    """
    When a citation is analyzed in Selection A without references, it is marked Pending Validation.
    When a later Selection C includes the References section containing the match,
    the pending citation is automatically resolved.
    """
    store = PythonCanonicalIssueStore()

    # Selection A: Citation (Smith, 2021)
    cit_issue = {
        "global_para_index": 1,
        "char_start": 20,
        "rule_id": "REF_CITATION_EXTRACT",
        "original": "(Smith, 2021)",
        "category": "References",
        "is_provisional": True,
        "validation_outcome": "pending_document_validation"
    }
    store.add_or_update_selection([cit_issue], analyzed_indices=[1], raw_para_texts=["Text citing (Smith, 2021)."])

    k = store.get_issue_key(cit_issue)
    cit_stored = store.get_issue(k)
    assert cit_stored is not None
    assert cit_stored["status"] == "pending_validation"
    c_start = store.get_counts()
    assert c_start["pending"] == 1
    assert c_start["resolved"] == 0

    # Selection C: References containing Smith (2021)
    ref_paras = [
        "References",
        "Smith, J. (2021). Surgical dermatology advancements. Journal of Surgical Dermatology, 5(2), 101-110."
    ]
    store.add_or_update_selection([], analyzed_indices=[10, 11], raw_para_texts=ref_paras)

    # Citation must now be automatically resolved
    cit_resolved = store.get_issue(k)
    assert cit_resolved is not None
    assert cit_resolved["status"] == "resolved"
    assert cit_resolved["resolved_by"] == "reference_matched"
    c_after = store.get_counts()
    assert c_after["pending"] == 0
    assert c_after["resolved"] == 1
    assert c_after["totalActive"] == 0


def test_full_document_reconciliation_transitions_unmatched_to_confirmed_missing():
    """
    Unmatched pending citations transition to Confirmed Missing (Error) upon full-document validation,
    while resolved issues and unrelated findings are preserved.
    """
    store = PythonCanonicalIssueStore()

    # Selection findings: one UNESCO citation (will remain missing) and one Grammar finding
    cit = {
        "global_para_index": 1, "char_start": 15, "rule_id": "REF_CITATION_EXTRACT",
        "original": "(UNESCO, 2020)", "category": "References",
        "is_provisional": True, "validation_outcome": "pending_document_validation"
    }
    gram = {
        "global_para_index": 2, "char_start": 5, "rule_id": "GRAMMAR_VERB",
        "original": "was observed", "category": "Grammar"
    }
    store.add_or_update_selection([cit, gram], analyzed_indices=[1, 2], raw_para_texts=["Text", "Text"])

    assert store.get_counts()["pending"] == 1
    assert store.get_counts()["confirmedMissing"] == 0

    # Reconcile with full document results (which does NOT contain UNESCO in references)
    doc_issues = [
        gram,
        # Full doc reports confirmed missing for UNESCO
        {
            "global_para_index": 1, "char_start": 15, "rule_id": "REF_CITATION_MISSING",
            "original": "(UNESCO, 2020)", "category": "References",
            "validation_outcome": "confirmed_missing", "severity": "Error"
        }
    ]
    store.reconcile_full_document(doc_issues)

    counts = store.get_counts()
    assert counts["pending"] == 0
    assert counts["confirmedMissing"] == 1
    assert counts["errors"] == 1
    assert counts["grammar"] == 1
    assert counts["references"] == 1
    assert counts["totalActive"] == 2


def test_unisc_reanalysis_removes_obsolete_spacing_multiple_without_deleting_unrelated_issues_or_user_decisions():
    """
    Verify that when full reanalysis is run for UniSC/Risepoint profile:
    1. Obsolete SPACING_MULTIPLE findings from stale state/storage are purged completely.
    2. Unrelated active findings (grammar, spelling, etc.) are preserved.
    3. User decisions (resolved, dismissed) on unrelated findings remain intact.
    """
    store = PythonCanonicalIssueStore(profile="unisc_risepoint.json")

    # Seed store with stale SPACING_MULTIPLE and unrelated active/decided issues
    stale_spacing = {
        "global_para_index": 1, "char_start": 10, "rule_id": "SPACING_MULTIPLE",
        "original": "  ", "category": "Typography", "status": "active"
    }
    unrelated_active = {
        "global_para_index": 2, "char_start": 5, "rule_id": "GRAMMAR_VERB",
        "original": "was observed", "category": "Grammar", "status": "active"
    }
    unrelated_resolved = {
        "global_para_index": 3, "char_start": 0, "rule_id": "SPELL_001",
        "original": "recieve", "category": "Spelling", "status": "active"
    }
    unrelated_dismissed = {
        "global_para_index": 4, "char_start": 8, "rule_id": "PUNC_002",
        "original": "however", "category": "Punctuation", "status": "active"
    }

    store.add_or_update_selection(
        [stale_spacing, unrelated_active, unrelated_resolved, unrelated_dismissed],
        analyzed_indices=[1, 2, 3, 4]
    )

    k_res = store.get_issue_key(unrelated_resolved)
    k_dis = store.get_issue_key(unrelated_dismissed)
    store.set_issue_status(k_res, "resolved", {"resolved_by": "user_manual"})
    store.set_issue_status(k_dis, "dismissed", {"resolved_by": "user_dismissed"})

    assert any(iss.get("rule_id") == "SPACING_MULTIPLE" for iss in store.issues.values())

    # Full document reanalysis runs for UniSC (emits only legitimate UniSC findings)
    fresh_doc_issues = [
        unrelated_active,
        unrelated_resolved,
        unrelated_dismissed,
        {
            "global_para_index": 5, "char_start": 2, "rule_id": "UNIT_SPACING",
            "original": "34km", "category": "Typography", "status": "active"
        }
    ]

    store.reconcile_full_document(fresh_doc_issues)

    # 1. SPACING_MULTIPLE is completely removed
    spacing_issues = [iss for iss in store.issues.values() if iss.get("rule_id") == "SPACING_MULTIPLE"]
    assert len(spacing_issues) == 0, "Obsolete SPACING_MULTIPLE must be purged from UniSC store"

    # 2. Unrelated active issue is preserved
    active_issues = [iss for iss in store.issues.values() if iss.get("rule_id") == "GRAMMAR_VERB"]
    assert len(active_issues) == 1
    assert active_issues[0]["status"] == "active"

    # 3. User decisions are preserved
    res_issue = store.get_issue(k_res)
    assert res_issue is not None
    assert res_issue["status"] == "resolved"
    assert res_issue["resolved_by"] == "user_manual"

    dis_issue = store.get_issue(k_dis)
    assert dis_issue is not None
    assert dis_issue["status"] == "dismissed"
    assert dis_issue["resolved_by"] == "user_dismissed"

    # 4. Legitimate UniSC typography rule (UNIT_SPACING) is retained
    unit_issues = [iss for iss in store.issues.values() if iss.get("rule_id") == "UNIT_SPACING"]
    assert len(unit_issues) == 1
    assert unit_issues[0]["status"] == "active"
