"""
backend/core/journal_engine/checkers/jsd_references.py

Implements CE_REFERENCE_INTEGRITY_001 specifically for JSD
(Journal of Surgical Dermatology / Journal of Education for Sustainable Development)
author guidelines following APA 7th edition Author-Date citation and reference style.

Authoritative Sources:
- JSD Journal Style Sheet ("APA 7th edition to followed", UK spelling 'z')
- JSD Profile (reference_style: "APA 7", publisher: "JSD Journal")
- Sage India Style Guide, Section: REFERENCES (Author-Date / APA 7)
- JSD unedited manuscripts (parenthetical & narrative author-date referencing)
"""

import re
import unicodedata
from typing import List, Dict, Any, Tuple, Optional, Set
from journal_engine.core.models import Issue, RuleExplanation
from journal_engine.dom import DocumentDOM


RULE_ID_JSD_REF = "CE_REFERENCE_INTEGRITY_001"
CATEGORY_REF = "References"


def normalize_author_token(token: str) -> str:
    """
    Normalizes author surnames for accent-insensitive, case-insensitive comparison.
    """
    nfkd = unicodedata.normalize('NFKD', token)
    ascii_clean = "".join(c for c in nfkd if not unicodedata.combining(c))
    return re.sub(r'[^a-zA-Z0-9]', '', ascii_clean).lower()


def is_math_or_syntax_false_positive(text: str, start: int, end: int, inner_content: str) -> bool:
    """
    Guards against misclassifying mathematical interval notation, array indexing,
    engineering vectors/arrays, or numbered lists as in-text citations.
    """
    clean_inner = inner_content.strip()
    prefix_window = text[max(0, start - 30):start]
    suffix_window = text[end:min(len(text), end + 30)]

    # 1. Reject mathematical intervals: e.g. [0, 1], [0, 100], [-1, 1], [0.5, 1.2], (0, 1), (x, y)
    if clean_inner.startswith("0,") or ",0" in clean_inner or clean_inner == "0":
        return True
    if any(ch in clean_inner for ch in ["-", "+", "±"]) and any(neg.strip().startswith("-") for neg in clean_inner.split(",")):
        return True
    if "." in clean_inner:
        return True
    if text[start] == '(' and re.match(r'^-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?$', clean_inner):
        return True

    # 2. Reject mathematical assignments or formulas: e.g. T = [112, 96, 80], x := [1, 2], array = [...]
    if re.search(r'(?:=|:=|≈|~)\s*$', prefix_window):
        return True
    if re.search(r'\b(?:matrix|array|vector|vec|tensor|dim|list|values|coordinates|domain|interval|temperature|T|x|y|z|u|v|w)\s*=\s*$', prefix_window, re.IGNORECASE):
        return True

    # 3. Reject brackets followed by engineering / scientific units: e.g. [112, 96, 80] °C, [1, 2] mm
    unit_pat = r'^[\s\u2000-\u200b\xa0]*(?:°[CF]|K\b|mm\b|cm\b|m\b|km\b|s\b|ms\b|min\b|h\b|hr\b|kg\b|g\b|mg\b|N\b|kN\b|Pa\b|kPa\b|MPa\b|bar\b|J\b|kJ\b|W\b|kW\b|Hz\b|kHz\b|MHz\b|rad\b|deg\b|V\b|mV\b|A\b|mA\b|ohm\b|Ω|%|\^T|\.T)'
    if re.match(unit_pat, suffix_window):
        return True

    # 4. Reject non-monotonic/descending sequences or large vector arrays: e.g. [112, 96, 80, 64, 48]
    sub_parts = [p.strip() for p in re.split(r'[,;]', clean_inner) if p.strip().isdigit()]
    if len(sub_parts) >= 2:
        nums = [int(p) for p in sub_parts]
        if any(nums[i] > nums[i+1] for i in range(len(nums) - 1)):
            return True
        if any(n > 60 for n in nums):
            return True

    # 5. Reject matrix/array index access or variable indexing: e.g. x[0], matrix[i, j], f[n], arr[1]
    if start > 0:
        prev_char = text[start - 1]
        if prev_char.isalnum() or prev_char in "_$'\"":
            prev_token = text[:start].split()[-1] if text[:start].split() else ""
            if len(prev_token) == 1 and prev_token.islower():
                return True
            if any(sym in prev_token.lower() for sym in ["matrix", "array", "vec", "tensor", "dim", "var"]):
                return True

    # 3. Reject formula lines where brackets/parentheses denote formulas or coordinates
    line_start = text.rfind("\n", 0, start)
    line_start = 0 if line_start == -1 else line_start + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end == -1 else line_end
    line_text = text[line_start:line_end]

    math_symbols = [" = ", " \\in ", " \\leq ", " \\geq ", " \\times ", " \\pm ", " \\approx "]
    if any(sym in line_text for sym in math_symbols):
        prose_cues = ["study", "reported", "ref", "reference", "see", "al.", "author", "published", "according"]
        if not any(cue in line_text.lower() for cue in prose_cues):
            return True

    # 4. Reject numbered list headers or figure/table references: (1), (a), (i), (Table 1), (Figure 2)
    if text[start] == '(' and re.match(r'^(?:\d+|[a-zA-Z]|[ivxIVX]+)$', clean_inner):
        return True
    if re.match(r'^(?:see\s+)?(?:figure|table|fig\.|tab\.|box|appendix|section|eq\.|equation)\s+\d+', clean_inner, re.IGNORECASE):
        return True
    if re.match(r'^(?:e\.g\.|i\.e\.|cf\.|p\.|pp\.)\b', clean_inner, re.IGNORECASE):
        return True

    return False


def parse_jsd_citations(text: str, page_number: int = 1, para_index: int = 0) -> List[Dict[str, Any]]:
    """
    Extracts APA 7 Author-Date citations from text:
    - Parenthetical: (Smith, 2020), (Smith & Jones, 2020), (Smith et al., 2020), (Smith, 2020a; Jones, 2021)
    - Narrative: Smith (2020), Smith and Jones (2020), Smith et al. (2020)
    Also identifies numeric bracket citations [1] to flag as JSD style violations.
    """
    citations: List[Dict[str, Any]] = []
    seen_spans: Set[Tuple[int, int]] = set()

    year_pattern = r'(?:19\d{2}[a-z]?|20\d{2}[a-z]?|n\.d\.|in\s+press)'

    # 1. Parenthetical Citations: e.g. (Smith & Jones, 2020), (UNESCO, 2021a), (Holst, 2022; IAU, 2024b)
    for p_match in re.finditer(r'\(([^)]+)\)', text):
        block = p_match.group(1).strip()
        start, end = p_match.start(), p_match.end()

        if is_math_or_syntax_false_positive(text, start, end, block):
            continue

        # Split multiple citations separated by semicolon: (Holst, 2022; IAU, 2024b)
        sub_citations = block.split(';')
        for sub in sub_citations:
            sub = sub.strip()
            # Match author part and year part
            m = re.search(r'\b(' + year_pattern + r')(?::\s*\d+|,\s*p{1,2}\.?\s*\d+)?\b', sub)
            if not m:
                continue

            year = m.group(1)
            raw_author_part = sub[:m.start()].strip(" ,;()")

            # If author part is empty or contains non-author words, skip
            if not raw_author_part:
                continue
            if any(skip_word in raw_author_part.lower() for skip_word in ["see figure", "see table", "table", "figure", "equation"]):
                continue

            # Extract primary author surnames
            authors = _extract_authors_from_citation_str(raw_author_part)
            if not authors:
                continue

            # Detect APA 7 ampersand vs 'and' inside parenthetical
            uses_spelled_and = " and " in raw_author_part and "&" not in raw_author_part

            citations.append({
                "type": "author_year",
                "form": "parenthetical",
                "author": authors[0],
                "all_authors": authors,
                "has_et_al": "et al" in raw_author_part.lower(),
                "year": year,
                "raw": f"({sub})",
                "page_number": page_number,
                "para_index": para_index,
                "start": start,
                "end": end,
                "uses_spelled_and": uses_spelled_and,
            })
            seen_spans.add((start, end))

    # 2. Narrative Citations: e.g. Smith (2020), Mathie and Wals (2022), Bacelar-Nicolau et al. (2023)
    narrative_pattern = re.compile(
        r'\b([A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s+(?:and|&)\s+[A-Z][a-zA-Z\u00c0-\u017f\-]+|\s+et\s+al\.)?)\s*\(\s*(' + year_pattern + r'(?::\s*\d+|,\s*p{1,2}\.?\s*\d+)?)\s*\)'
    )
    for m in narrative_pattern.finditer(text):
        start, end = m.start(), m.end()
        # Avoid overlapping already extracted parenthetical citations
        if any(abs(start - s) < 2 for s, _ in seen_spans):
            continue

        raw_author_part = m.group(1).strip()
        year_full = m.group(2).strip()
        # Extract base year
        y_match = re.search(r'\b(' + year_pattern + r')\b', year_full)
        year = y_match.group(1) if y_match else year_full

        authors = _extract_authors_from_citation_str(raw_author_part)
        if not authors:
            continue

        # In narrative citations, APA 7 requires 'and' spelled out rather than '&'
        uses_ampersand_in_narrative = "&" in raw_author_part

        citations.append({
            "type": "author_year",
            "form": "narrative",
            "author": authors[0],
            "all_authors": authors,
            "has_et_al": "et al" in raw_author_part.lower(),
            "year": year,
            "raw": f"{raw_author_part} ({year_full})",
            "page_number": page_number,
            "para_index": para_index,
            "start": start,
            "end": end,
            "uses_ampersand_in_narrative": uses_ampersand_in_narrative,
        })
        seen_spans.add((start, end))

    # 3. Numeric Bracket Citations: [1], [1, 2], [1-3]
    # In JSD style, numeric citations violate APA 7 Author-Date rules
    for m in re.finditer(r'\[(\s*\d+(?:\s*[-–—−,]\s*\d+)*\s*)\]', text):
        inner = m.group(1).strip()
        start, end = m.start(), m.end()
        if is_math_or_syntax_false_positive(text, start, end, inner):
            continue
        citations.append({
            "type": "numeric_discrepancy",
            "form": "numeric_bracket",
            "raw": f"[{inner}]",
            "page_number": page_number,
            "para_index": para_index,
            "start": start,
            "end": end,
        })

    return citations


def _extract_authors_from_citation_str(author_str: str) -> List[str]:
    """
    Extracts surname tokens from in-text author strings like 'Smith & Jones' or 'UNESCO'.
    """
    cleaned = author_str.replace("et al.", "").replace("et al", "").strip(" ,;")
    # Corporate/organizational author check
    known_orgs = ["unesco", "united nations", "organisation", "oecd", "world commission", "susedi", "dvv international", "iau"]
    if any(org in cleaned.lower() for org in known_orgs):
        return [cleaned]

    parts = re.split(r'\band\b|\b&\b|,', cleaned)
    authors = []
    for p in parts:
        p_clean = p.strip(" .,()")
        # Handle cases like "Dr. Smith" or "Professor Smith"
        tokens = p_clean.split()
        if tokens:
            surname = tokens[-1]
            if len(surname) > 1 and surname[0].isupper():
                authors.append(surname)
    return authors


def parse_jsd_reference_entry(ref_text: str, idx: int = 0) -> Dict[str, Any]:
    """
    Parses a JSD APA 7 reference entry.
    Extracts author surnames, publication year, and verifies APA 7 styling elements:
    - Author list ampersand (& vs and)
    - Year in parentheses
    - Alphabetical sort key
    """
    cleaned = re.sub(r'\s+', ' ', ref_text).strip()
    year_pattern = r'\((19\d{2}[a-z]?|20\d{2}[a-z]?|n\.d\.|in\s+press)\)'
    y_match = re.search(year_pattern, cleaned)

    year = ""
    authors: List[str] = []
    has_year = bool(y_match)
    year_start_idx = None

    if y_match:
        year = y_match.group(1)
        year_start_idx = y_match.start()
        author_part = cleaned[:y_match.start()].strip()
    else:
        # Fallback if year lacks parentheses
        fallback_y = re.search(r'\b(19\d{2}|20\d{2})\b', cleaned)
        year = fallback_y.group(1) if fallback_y else ""
        year_start_idx = fallback_y.start() if fallback_y else None
        author_part = cleaned[:fallback_y.start()].strip() if fallback_y else cleaned

    # Parse authors
    author_part_clean = author_part.strip(" .,")
    known_orgs = ["unesco", "united nations", "organisation", "oecd", "world commission", "susedi", "dvv international", "iau"]
    if any(org in author_part_clean.lower() for org in known_orgs):
        authors = [author_part_clean]
    else:
        # APA 7: Author, A. A., & Author, B. B.
        chunks = [c.strip() for c in re.split(r'[,;&]|\band\b', author_part_clean) if c.strip()]
        for c in chunks:
            # Skip pure initials like 'A.' or 'J. H.'
            if re.match(r'^(?:[A-Z]\.|\s+)+$', c):
                continue
            clean_name = re.sub(r'\s+[A-Z]\..*$', '', c).strip(' .,')
            if clean_name and len(clean_name) > 1 and clean_name[0].isupper():
                authors.append(clean_name)

    # APA 7 formatting checks
    uses_spelled_and = False
    if y_match and " and " in author_part:
        uses_spelled_and = True

    sort_key = authors[0].lower() if authors else cleaned.lower()

    return {
        "index": idx,
        "raw": cleaned,
        "authors": authors,
        "first_author": authors[0] if authors else "",
        "year": year,
        "has_year_in_parens": has_year,
        "uses_spelled_and": uses_spelled_and,
        "sort_key": sort_key,
        "year_start_idx": year_start_idx,
    }


def check_jsd_reference_ordering(parsed_refs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Checks if reference list entries are sorted alphabetically by first author surname.
    """
    issues = []
    for i in range(1, len(parsed_refs)):
        prev_ref = parsed_refs[i - 1]
        curr_ref = parsed_refs[i]

        prev_key = normalize_author_token(prev_ref["sort_key"])
        curr_key = normalize_author_token(curr_ref["sort_key"])

        # Flag if preceding key is alphabetically greater than current key
        if prev_key and curr_key and prev_key > curr_key:
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "DISCREPANCY",
                "validation_outcome": "discrepancy",
                "is_provisional": False,
                "confidence": 0.95,
                "page_number": curr_ref.get("page_number", 1),
                "para_index": curr_ref["index"],
                "original": curr_ref["raw"],
                "corrected": None,
                "jsd_requirement": "APA 7th Edition: Reference list must be arranged alphabetically by the surname of the first author.",
                "message": (
                    f"JSD Style Requirement (APA 7): Reference list must be arranged in alphabetical order. "
                    f"Entry for '{curr_ref['first_author']}' appears after '{prev_ref['first_author']}'."
                ),
            })
    return issues


ORGANIZATION_ALIASES: Dict[str, List[str]] = {
    "unesco": ["unesco", "united nations educational, scientific and cultural organization", "united nations educational"],
    "who": ["who", "world health organization"],
    "cdc": ["cdc", "centers for disease control and prevention", "centers for disease control"],
    "unicef": ["unicef", "united nations children's fund", "united nations children"],
    "fda": ["fda", "food and drug administration"],
    "nih": ["nih", "national institutes of health"],
    "oecd": ["oecd", "organisation for economic co-operation and development", "organization for economic co-operation and development"],
    "wto": ["wto", "world trade organization"],
    "world bank": ["world bank", "international bank for reconstruction and development"],
    "imf": ["imf", "international monetary fund"],
}


def match_jsd_citation_to_references(
    cit: Dict[str, Any],
    references: List[Dict[str, Any]],
    llm_handler: Optional[Any] = None
) -> Tuple[str, Optional[Dict[str, Any]], Optional[str]]:
    """
    Evaluates in-text citation against parsed JSD reference list entries.
    Returns:
        (outcome, matched_ref_dict, details_or_correction)
        outcomes: 'MATCHED' | 'DISCREPANCY' | 'UNMATCHED' | 'AMBIGUOUS' | 'UNPARSEABLE' | 'NEEDS_REVIEW'
    """
    cit_auth = normalize_author_token(cit.get("author", ""))
    cit_year = cit.get("year", "").strip()

    # Check unparseable / incomplete citation
    if not cit_auth or not cit_year or cit.get("is_unparseable"):
        return "UNPARSEABLE", None, None

    exact_matches = []
    candidate_author_matches = []

    cit_auth_lower = cit.get("author", "").strip().lower()
    org_aliases = ORGANIZATION_ALIASES.get(cit_auth_lower, [])

    for ref in references:
        ref_authors = [normalize_author_token(a) for a in ref.get("authors", [])]
        ref_raw_lower = ref.get("raw", "").lower()
        ref_year = ref.get("year", "").strip()

        # Check standard author surname match
        author_matched = any(cit_auth in ra or ra in cit_auth for ra in ref_authors)

        # Check organization acronym/variant match
        if not author_matched and org_aliases:
            if any(al in ra for al in org_aliases for ra in ref_authors) or any(al in ref_raw_lower for al in org_aliases):
                author_matched = True

        if author_matched:
            if cit_year and ref_year and cit_year == ref_year:
                exact_matches.append(ref)
            else:
                candidate_author_matches.append(ref)

    if len(exact_matches) == 1:
        # Exact match!
        return "MATCHED", exact_matches[0], None
    elif len(exact_matches) > 1:
        # Multiple reference list entries share the exact same author surname and publication year
        return "AMBIGUOUS", exact_matches[0], None

    # If author matched but year differed
    if candidate_author_matches:
        candidate_years = {r.get("year", "").strip() for r in candidate_author_matches if r.get("year")}
        if len(candidate_years) > 1:
            # Uncertain / ambiguous which year was intended
            return "AMBIGUOUS", candidate_author_matches[0], None
        best_ref = candidate_author_matches[0]
        correct_year = best_ref.get("year", "").strip()
        correction_suggestion = None
        if correct_year:
            raw_cit = cit.get("raw", "")
            if cit_year in raw_cit:
                correction_suggestion = raw_cit.replace(cit_year, correct_year)
        return "DISCREPANCY", best_ref, correction_suggestion

    # If deterministic match was not found, consult Gemini if available
    if llm_handler and hasattr(llm_handler, "match_citation_to_references") and references:
        try:
            gem_res = llm_handler.match_citation_to_references(cit, references)
            from journal_engine.language.handlers import verify_gemini_citation_match
            v_outcome, v_ref, v_details = verify_gemini_citation_match(gem_res, references, cit)
            if v_outcome == "MATCHED":
                return "MATCHED", v_ref, v_details
            elif v_outcome == "NEEDS_REVIEW":
                return "NEEDS_REVIEW", v_ref, v_details
        except Exception:
            pass

    return "UNMATCHED", None, None


def validate_jsd_document_references(
    citations: List[Dict[str, Any]],
    bibliography_texts: List[str],
    completeness: str = "complete",
    bib_status: str = "detected",
    is_selection: bool = False,
    llm_handler: Optional[Any] = None
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Validates complete or multi-batch JSD manuscript references and citations.
    Classifications returned:
    - MATCHED: Recorded in stats ledger
    - CONFIRMED_MISSING: Missing from reference list when document & bib are complete
    - DISCREPANCY: Year/author mismatch, APA 7 & formatting, numeric citations in JSD
    - PROVISIONAL: Unverified citation awaiting full manuscript
    - EXTRA_REFERENCE: Reference entry never cited in body text
    """
    issues: List[Dict[str, Any]] = []

    # 1. Parse all bibliography entries
    parsed_refs: List[Dict[str, Any]] = []
    seen_refs: Dict[str, int] = {}

    for idx, ref_text in enumerate(bibliography_texts):
        # Skip pure heading text
        if ref_text.strip().lower() in ["references", "bibliography", "works cited", "references and notes"]:
            continue

        ref_entry = parse_jsd_reference_entry(ref_text, idx=idx)
        parsed_refs.append(ref_entry)

        # Check duplicate entries
        norm_text = re.sub(r'\s+', ' ', ref_text).strip().lower()
        if norm_text in seen_refs:
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "DISCREPANCY",
                "validation_outcome": "discrepancy",
                "is_provisional": False,
                "confidence": 1.0,
                "page_number": 1,
                "para_index": idx,
                "original": ref_text,
                "corrected": None,
                "jsd_requirement": "APA 7th Edition: Each bibliographic reference entry must appear only once in the reference list.",
                "message": "JSD Reference Requirement: Duplicate entry found in reference list.",
            })
        else:
            seen_refs[norm_text] = idx

        # Check APA 7 ampersand rule in reference author list
        if ref_entry["uses_spelled_and"]:
            corrected_ref = None
            if ref_entry.get("year_start_idx") is not None:
                year_start = ref_entry["year_start_idx"]
                author_segment = ref_text[:year_start]
                rest_segment = ref_text[year_start:]
                # Replace ' and ' or ', and ' with ', & ' strictly in the author segment
                corrected_author_segment = re.sub(r'(?:,\s*|\s+)and\s+', ', & ', author_segment)
                corrected_ref = corrected_author_segment + rest_segment
            else:
                corrected_ref = re.sub(r'(?:,\s*|\s+)and\s+', ', & ', ref_text, count=1)

            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "DISCREPANCY",
                "validation_outcome": "discrepancy",
                "is_provisional": False,
                "confidence": 1.0,
                "page_number": 1,
                "para_index": idx,
                "original": ref_text,
                "corrected": corrected_ref,
                "jsd_requirement": "APA 7th Edition: In reference list entries, use an ampersand ('&') rather than 'and' before the final author.",
                "message": (
                    "JSD Style Requirement (APA 7): Reference list entries must use an ampersand ('&') "
                    "rather than 'and' before the final author."
                ),
            })

        # Check year in parentheses
        if not ref_entry["has_year_in_parens"]:
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "DISCREPANCY",
                "validation_outcome": "discrepancy",
                "is_provisional": False,
                "confidence": 0.9,
                "page_number": 1,
                "para_index": idx,
                "original": ref_text,
                "corrected": None,
                "jsd_requirement": "APA 7th Edition: Publication year must be enclosed in parentheses immediately following author names.",
                "message": (
                    "JSD Style Requirement (APA 7): Publication year must be enclosed in parentheses "
                    "immediately following the author name(s) (e.g. '(2022)')."
                ),
            })

    # 2. Check reference alphabetical order
    if len(parsed_refs) > 1 and not is_selection:
        order_issues = check_jsd_reference_ordering(parsed_refs)
        issues.extend(order_issues)

    # 3. Citation Validation against References
    matched_count = 0
    missing_count = 0
    discrepancy_count = 0
    provisional_count = 0
    cited_ref_indices: Set[int] = set()

    for cit in citations:
        c_raw = cit.get("raw", "")
        c_page = cit.get("page_number", 1)
        c_para = cit.get("para_index", 0)
        c_g_para = cit.get("global_para_index", c_para)
        c_start = cit.get("start", cit.get("char_start", 0))
        c_end = cit.get("end", cit.get("char_end", 0))
        c_id = cit.get("citation_id")

        # Check for numeric citation in JSD manuscript
        if cit.get("type") == "numeric_discrepancy":
            discrepancy_count += 1
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "DISCREPANCY",
                "validation_outcome": "discrepancy",
                "is_provisional": False,
                "confidence": 1.0,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
                "original": c_raw,
                "corrected": None,
                "jsd_requirement": "JSD Style Requirement: In-text citations must follow Author-Date format, not bracketed numeric citations.",
                "message": (
                    f"JSD Style Requirement (APA 7): In-text citations must follow Author-Date format "
                    f"(e.g. 'Smith (2020)' or '(Smith, 2020)'), not bracketed numeric citations like '{c_raw}'."
                ),
            })
            continue

        # Check parenthetical 'and' vs '&'
        if cit.get("form") == "parenthetical" and cit.get("uses_spelled_and"):
            discrepancy_count += 1
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "DISCREPANCY",
                "validation_outcome": "discrepancy",
                "is_provisional": False,
                "confidence": 0.95,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
                "original": c_raw,
                "corrected": c_raw.replace(" and ", " & "),
                "jsd_requirement": "APA 7th Edition: In parenthetical citations, use an ampersand ('&') instead of 'and' between author names.",
                "message": (
                    f"JSD Style Requirement (APA 7): In parenthetical citations, use an ampersand ('&') "
                    f"instead of 'and' between author names."
                ),
            })

        # Check narrative '&' vs 'and'
        if cit.get("form") == "narrative" and cit.get("uses_ampersand_in_narrative"):
            discrepancy_count += 1
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "DISCREPANCY",
                "validation_outcome": "discrepancy",
                "is_provisional": False,
                "confidence": 0.95,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
                "original": c_raw,
                "corrected": c_raw.replace("&", "and"),
                "jsd_requirement": "APA 7th Edition: In narrative citations, spell out 'and' instead of using an ampersand ('&') between author names.",
                "message": (
                    f"JSD Style Requirement (APA 7): In narrative citations, spell out 'and' "
                    f"instead of using an ampersand ('&') between author names."
                ),
            })

        # Match against reference list
        outcome, matched_ref, correction = match_jsd_citation_to_references(cit, parsed_refs, llm_handler=llm_handler)

        if outcome == "MATCHED":
            matched_count += 1
            if matched_ref:
                cited_ref_indices.add(matched_ref["index"])
            continue

        elif outcome == "NEEDS_REVIEW":
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "NEEDS_REVIEW",
                "validation_outcome": "needs_review",
                "is_provisional": False,
                "confidence": 0.85,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
                "original": c_raw,
                "corrected": None,
                "jsd_requirement": "APA 7th Edition: In-text citations should be verified against reference entries where candidate matches require editorial confirmation.",
                "message": (
                    f"Citation '{c_raw}' on page {c_page} requires review: {correction or 'Candidate reference match requires confirmation'}."
                ),
            })

        elif outcome == "DISCREPANCY":
            discrepancy_count += 1
            if matched_ref:
                cited_ref_indices.add(matched_ref["index"])
            ref_yr = matched_ref.get("year", "") if matched_ref else "Unknown"
            ref_author = matched_ref.get("first_author", "Unknown") if matched_ref else "Unknown"
            cit_yr = cit.get("year", "")
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "DISCREPANCY",
                "validation_outcome": "discrepancy",
                "is_provisional": False,
                "confidence": 0.95,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
                "original": c_raw,
                "corrected": correction,
                "jsd_requirement": "APA 7th Edition Author-Date consistency: The author surname and publication year in each text citation must match the reference list entry.",
                "message": (
                    f"JSD Citation Discrepancy: In-text citation has '{cit.get('author')} ({cit_yr})' "
                    f"but reference list entry has '{ref_author} ({ref_yr})'."
                ),
            })

        elif outcome == "AMBIGUOUS":
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "AMBIGUOUS",
                "validation_outcome": "ambiguous",
                "is_provisional": False,
                "confidence": 0.85,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
                "original": c_raw,
                "corrected": None,
                "jsd_requirement": "APA 7th Edition: In-text citations must unambiguously identify a single reference list entry. When multiple works by the same author share a publication year, add disambiguating suffixes (e.g. '2020a', '2020b').",
                "message": (
                    f"JSD Citation Ambiguous: Citation '{c_raw}' on page {c_page} is ambiguous and matches multiple reference entries. "
                    "Please ensure citations unambiguously identify a single reference entry."
                ),
            })

        elif outcome == "UNPARSEABLE":
            issues.append({
                "rule_id": RULE_ID_JSD_REF,
                "category": CATEGORY_REF,
                "severity": "Warning",
                "classification": "UNPARSEABLE",
                "validation_outcome": "unparseable",
                "is_provisional": False,
                "confidence": 0.80,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
                "original": c_raw,
                "corrected": None,
                "jsd_requirement": "APA 7th Edition: In-text citations must contain valid, parseable author surname and publication year.",
                "message": (
                    f"JSD Citation Unparseable: In-text citation '{c_raw}' on page {c_page} could not be reliably parsed into author and year components. Please verify citation format."
                ),
            })

        else:
            # UNMATCHED citation
            if is_selection or completeness != "complete" or bib_status != "detected":
                provisional_count += 1
                is_sel = is_selection or completeness == "partial"
                issues.append({
                    "rule_id": RULE_ID_JSD_REF,
                    "category": CATEGORY_REF,
                    "severity": "Info" if is_sel else "Warning",
                    "classification": "PENDING_DOCUMENT_VALIDATION" if is_sel else "PROVISIONAL",
                    "validation_outcome": "pending_document_validation" if is_sel else "provisional",
                    "is_provisional": True,
                    "confidence": 0.9,
                    "page_number": c_page,
                    "para_index": c_para,
                    "global_para_index": c_g_para,
                    "char_start": c_start,
                    "char_end": c_end,
                    "citation_id": c_id,
                    "original": c_raw,
                    "corrected": None,
                    "jsd_requirement": "JSD Pipeline Verification: Citations awaiting full document pages and reference list extraction remain provisional until document completeness is confirmed.",
                    "message": (
                        f"Citation '{c_raw}' detected. Reference matching requires full-document analysis."
                        if is_sel else
                        f"JSD Citation Provisional: Citation '{c_raw}' on page {c_page} awaits document-wide reference validation."
                    ),
                })
            else:
                missing_count += 1
                issues.append({
                    "rule_id": RULE_ID_JSD_REF,
                    "category": CATEGORY_REF,
                    "severity": "Error",
                    "classification": "CONFIRMED_MISSING",
                    "validation_outcome": "confirmed_missing",
                    "is_provisional": False,
                    "confidence": 1.0,
                    "page_number": c_page,
                    "para_index": c_para,
                    "global_para_index": c_g_para,
                    "char_start": c_start,
                    "char_end": c_end,
                    "citation_id": c_id,
                    "original": c_raw,
                    "corrected": None,
                    "jsd_requirement": "APA 7th Edition Reference Integrity: Every in-text citation must have a corresponding full entry in the references list.",
                    "message": (
                        f"JSD Reference Missing: Citation '{c_raw}' appears on page {c_page} "
                        f"but has no corresponding entry in the references list."
                    ),
                })

    # 4. Check for Uncited Reference List Entries (EXTRA_REFERENCE)
    # Only in complete document mode
    if len(parsed_refs) > 0 and not is_selection and completeness == "complete":
        for ref_entry in parsed_refs:
            if ref_entry["index"] not in cited_ref_indices:
                issues.append({
                    "rule_id": RULE_ID_JSD_REF,
                    "category": CATEGORY_REF,
                    "severity": "Warning",
                    "classification": "EXTRA_REFERENCE",
                    "validation_outcome": "extra_reference",
                    "is_provisional": False,
                    "confidence": 0.95,
                    "page_number": 1,
                    "para_index": ref_entry["index"],
                    "original": ref_entry["raw"],
                    "corrected": None,
                    "jsd_requirement": "APA 7th Edition: Every entry in the reference list must be cited in the body of the manuscript. Uncited references must be removed.",
                    "message": (
                        f"JSD Reference Uncited (EXTRA_REFERENCE): Reference '{ref_entry['raw'][:60]}...' "
                        f"is listed in the bibliography but is never cited in the manuscript text "
                        f"(APA 7 requirement: every reference list item must be cited in text)."
                    ),
                })

    stats = {
        "total_citations": len(citations),
        "matched_citations": matched_count,
        "missing_citations": missing_count,
        "discrepancy_citations": discrepancy_count,
        "provisional_citations": provisional_count,
        "total_references": len(parsed_refs),
        "extra_references": len(parsed_refs) - len(cited_ref_indices),
    }

    return issues, stats
