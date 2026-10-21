import re
from typing import List, Dict, Any, Tuple, Optional, Set
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


def is_math_or_syntax_false_positive(text: str, start: int, end: int, inner_content: str) -> bool:
    """
    Guards against misclassifying mathematical interval notation, array indexing,
    engineering vectors/arrays, or numbered lists as in-text citations.
    """
    clean_inner = inner_content.strip()
    prefix_window = text[max(0, start - 30):start]
    suffix_window = text[end:min(len(text), end + 30)]
    
    # 1. Reject mathematical intervals: e.g. [0, 1], [0, 100], [-1, 1], [0.5, 1.2]
    if clean_inner.startswith("0,") or ",0" in clean_inner or clean_inner == "0":
        return True
    if any(ch in clean_inner for ch in ["-", "+", "±"]) and any(neg.strip().startswith("-") for neg in clean_inner.split(",")):
        return True
    if "." in clean_inner:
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
        # Citations are monotonically ascending ([1, 2, 3]). Descending sequences are data values.
        if any(nums[i] > nums[i+1] for i in range(len(nums) - 1)):
            return True
        if any(n > 60 for n in nums):
            return True

    # 5. Reject matrix/array index access or variable indexing: e.g. x[0], matrix[i, j], f[n], arr[1]
    if start > 0:
        prev_char = text[start - 1]
        if prev_char.isalnum() or prev_char in "_$'\"":
            # Check previous word: single letter or code-like variable
            prev_token = text[:start].split()[-1] if text[:start].split() else ""
            if len(prev_token) == 1 and prev_token.islower():  # e.g. x[1], f[2]
                return True
            if any(sym in prev_token for sym in ["matrix", "array", "vec", "tensor", "dim"]):
                return True

    # 6. Reject formula lines where brackets denote evaluation intervals or coordinates
    line_start = text.rfind("\n", 0, start)
    line_start = 0 if line_start == -1 else line_start + 1
    line_end = text.find("\n", end)
    line_end = len(text) if line_end == -1 else line_end
    line_text = text[line_start:line_end]

    math_symbols = [" = ", " \\in ", " \\leq ", " \\geq ", " \\times ", " \\pm "]
    if any(sym in line_text for sym in math_symbols):
        # Unless words indicating prose citation are present in that line
        prose_cues = ["study", "reported", "ref", "reference", "see", "al.", "author", "published", "according"]
        if not any(cue in line_text.lower() for cue in prose_cues):
            return True

    return False


def parse_numeric_citations(text: str) -> List[Dict[str, Any]]:
    """
    Extracts bracketed numeric citations: [1], [1, 2], [1-3], [1–5].
    Expands ranges and multi-citations, filtering out mathematical false-positives.
    """
    citations = []
    # Match [digits with separators: comma, hyphen, en-dash, em-dash, unicode minus]
    bracket_matches = re.finditer(r'\[(\s*\d+(?:\s*[-–—−,]\s*\d+)*\s*)\]', text)
    for m in bracket_matches:
        inner = m.group(1).strip()
        start, end = m.start(), m.end()

        if is_math_or_syntax_false_positive(text, start, end, inner):
            continue

        raw_str = f"[{inner}]"
        # Split commas/semicolons and expand hyphen/dash ranges
        keys = []
        sub_parts = re.split(r'[,;]', inner)
        for part in sub_parts:
            part = part.strip()
            range_match = re.match(r'^(\d+)\s*[-–—−]\s*(\d+)$', part)
            if range_match:
                start_n = int(range_match.group(1))
                end_n = int(range_match.group(2))
                if 1 <= start_n <= end_n and (end_n - start_n) <= 50:  # Reasonable range cap
                    for n in range(start_n, end_n + 1):
                        keys.append(str(n))
                else:
                    keys.append(str(start_n))
                    keys.append(str(end_n))
            elif part.isdigit() and int(part) > 0:
                keys.append(part)

        if keys:
            citations.append({
                "type": "numeric",
                "keys": keys,
                "raw": raw_str,
                "start": start,
                "end": end
            })

    return citations


def parse_numeric_reference(ref_text: str) -> Optional[Dict[str, Any]]:
    """
    Extracts a numeric bibliography entry key and body text.
    Must start with [1], 1., or 1 followed by content.
    """
    cleaned = ref_text.strip()
    match = re.match(r'^(?:\[(\d+)\]|(\d+)\.|\b(\d+)\b)\s+(.*)', cleaned)
    if match:
        key = match.group(1) or match.group(2) or match.group(3)
        body = match.group(4).strip()
        # Ensure it has substance and doesn't look like an instruction or equation
        if len(body) > 5:
            return {"key": key, "content": body, "raw": cleaned}
    return None


def parse_reference(ref_text: str) -> Tuple[List[str], str]:
    """
    Extracts author-date information from a reference string.
    Supports both parenthesized APA format:
        Smith, J. (2020). Title...
    and unparenthesized Harvard/UniSC format:
        Blazek, J 2015, Computational fluid dynamics...
        ANSYS, Inc. 2026, ANSYS Fluent Theory Guide...
    """
    cleaned = ref_text.strip()
    if not cleaned:
        return [], ""

    # 1. Parenthesized year: (19xx), (20xx), (n.d.), (in press)
    year_match = re.search(r'\((19\d{2}|20\d{2}|n\.d\.|in\s+press)\)', cleaned)
    year = ""
    authors_part = ""
    if year_match:
        year = year_match.group(1)
        authors_part = cleaned[:year_match.start()].strip()
    else:
        # 2. Harvard / unparenthesized year: e.g. 'Blazek, J 2015,' or 'ANSYS, Inc. 2026,'
        m2 = re.search(r'\b(19\d{2}|20\d{2})\b', cleaned)
        if m2:
            candidate_auth = cleaned[:m2.start()].strip(" ,")
            non_authors = {
                "in", "on", "at", "from", "during", "since", "between", "see", "refer",
                "note", "figure", "table", "section", "chapter", "module", "put", "use",
                "select", "source", "source:", "last updated", "last updated:"
            }
            cand_words = candidate_auth.lower().split()
            if cand_words and cand_words[0] not in non_authors and len(candidate_auth) > 1:
                year = m2.group(1)
                authors_part = candidate_auth

    if not year or not authors_part:
        return [], ""

    author_names = []
    known_orgs = [
        "unesco", "united nations", "organisation", "organization", "oecd",
        "world commission", "susedi", "ansys", "university of the sunshine coast",
        "unisc", "who", "csiro", "nasa", "world health organization"
    ]
    if any(org in authors_part.lower() for org in known_orgs):
        author_names = [authors_part.strip("., ")]
        first_token = re.split(r'[,.\s]', authors_part)[0].strip()
        if first_token and first_token not in author_names:
            author_names.append(first_token)
    else:
        parts = re.split(r',|\b&\b|\band\b', authors_part)
        for p in parts:
            p_clean = p.strip(".,() ")
            if "et al" in p_clean.lower():
                p_clean = p_clean.lower().replace("et al", "").strip()
            if p_clean and len(p_clean) > 1 and p_clean[0].isupper():
                author_names.append(p_clean)

    return author_names, year


CITATION_NON_AUTHOR_WORDS = {
    "in", "on", "at", "during", "since", "from", "between", "see", "refer",
    "note", "figure", "fig", "table", "section", "chapter", "equation", "eq",
    "appendix", "module", "unit", "page", "pages", "template", "templates",
    "component", "activity", "watch", "read", "discuss", "step", "steps",
    "level", "levels", "as", "for", "by", "with", "about", "source", "source:",
    "put", "use", "select", "below", "shown"
}


def is_plausible_reference_candidate(ref_text: str) -> bool:
    """
    Determines if a paragraph represents a credible bibliography reference candidate
    rather than instructional prose, a section heading, table notes, or ordinary text.
    """
    clean = ref_text.strip()
    if not clean or len(clean) < 8:
        return False

    clean_lower = clean.lower()
    # Reject obvious headings
    if re.match(r'^(?:\d+[\.\)]\s*|(?:module|chapter|unit|section)\s+\d+[\.:\s\-]+)?(?:references|bibliography|works cited|literature cited|reference list)(?:\s+and\s+notes)?\s*$', clean_lower):
        return False

    # Reject instructional prose and template guidelines
    instructional_phrases = [
        "put in-page", "single-cell table", "templates below", "relates to the component",
        "use comments", "guiding information", "learning designer", "don't worry", "dont worry",
        "production team", "paper version", "storyboard", "black text", "red text",
        "canvas page", "navigate to", "click here", "refer to the guide", "as shown in the"
    ]
    if any(phrase in clean_lower for phrase in instructional_phrases):
        return False

    # 1. Numeric reference candidate (e.g. [1] or 1. or 1 followed by content)
    if parse_numeric_reference(clean):
        return True

    # 2. Author-Date reference candidate
    authors, year = parse_reference(clean)
    if authors and year:
        return True

    # 3. Incomplete reference with clear bibliographic indicators
    bib_indicators = [
        "doi:", "http://", "https://", "vol.", "pp.", "edn", "edition", "press",
        "journal of", "proceedings of", "publisher", "retrieved from", "isbn"
    ]
    has_bib_token = any(tok in clean_lower for tok in bib_indicators)
    starts_with_author = bool(re.match(r'^[A-Z][a-zA-Z\u00c0-\u017f\-]+(?:,\s*[A-Z\.]+|\s+[A-Z]\.|\s+and\s+|\s+&\s+)', clean))
    if has_bib_token and starts_with_author:
        return True

    return False


def parse_citations(text: str) -> List[Tuple[str, str, str]]:
    """
    Extracts author-year parenthetical and narrative citations.
    """
    citations = []
    
    # 1. Parenthetical Citations: e.g. (Mathie and Wals, 2022)
    paren_matches = re.findall(r'\(([^)]+)\)', text)
    for block in paren_matches:
        if any(w in block.lower() for w in ["e.g.", "i.e.", "see figure", "see table", "figure", "table", "as shown", "templates below"]):
            continue
        sub_blocks = block.split(';')
        for sub in sub_blocks:
            sub = sub.strip()
            year_match = re.search(r'\b(19\d{2}|20\d{2}|n\.d\.|in\s+press)\b', sub)
            if year_match:
                year = year_match.group(1)
                authors_part = sub[:year_match.start()].strip(" ,")
                parts = re.split(r',|\b&\b|\band\b', authors_part)
                for p in parts:
                    p_clean = p.strip(".,() ")
                    if "et al" in p_clean.lower():
                        p_clean = p_clean.lower().replace("et al", "").strip()
                    if p_clean and len(p_clean) > 1 and p_clean[0].isupper():
                        if p_clean.lower() in CITATION_NON_AUTHOR_WORDS:
                            continue
                        citations.append((p_clean, year, f"({sub})"))

    # 2. Narrative Citations: e.g. Cialdini et al. (1997)
    narrative_matches = re.finditer(
        r'\b([A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s+(?:of|the|and|&|[A-Z][a-zA-Z\u00c0-\u017f\-]+))*\s*(?:et\s+al\.)?)\s*\(\s*(19\d{2}|20\d{2}|n\.d\.|in\s+press)\s*\)',
        text
    )
    for m in narrative_matches:
        author_part = m.group(1).strip()
        year = m.group(2)
        if author_part.lower().split()[0] in CITATION_NON_AUTHOR_WORDS:
            continue
        parts = re.split(r'\band\b|\b&\b', author_part)
        for p in parts:
            p_clean = p.strip(".,() ")
            if "et al" in p_clean.lower():
                p_clean = p_clean.lower().replace("et al", "").strip()
            if p_clean and len(p_clean) > 1 and p_clean[0].isupper():
                if p_clean.lower() in CITATION_NON_AUTHOR_WORDS:
                    continue
                citations.append((p_clean, year, f"{author_part} ({year})"))
                
    return citations


def revalidate_cross_document_citations(
    citations: List[Dict[str, Any]],
    bibliography: List[Dict[str, Any]],
    completeness: str = "complete",
    bib_status: str = "detected",
    is_selection: bool = False,
    llm_handler: Optional[Any] = None
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Evaluates all collected citations against all collected bibliography entries.
    Respects document completeness and bibliography detection state.
    Uses deterministic matching first (including organization acronyms),
    and falls back to Gemini LLM matching for difficult variants if available.
    """
    issues = []
    total_citations = len(citations)
    matched_count = 0
    missing_count = 0
    unresolved_count = 0

    from journal_engine.checkers.jsd_references import ORGANIZATION_ALIASES

    # Index numeric and author-date bibliography items
    numeric_bib_keys: Set[str] = {b["key"] for b in bibliography if b.get("type") == "numeric"}
    author_year_bib = [(b.get("authors", []), b.get("year", ""), b.get("raw", ""), b) for b in bibliography if b.get("type") == "author_year"]

    for cit in citations:
        c_type = cit.get("type", "numeric")
        c_raw = cit.get("raw", "")
        c_page = cit.get("page_number", 1)
        c_para = cit.get("para_index", 0)
        c_g_para = cit.get("global_para_index", c_para)
        c_start = cit.get("start", cit.get("char_start", 0))
        c_end = cit.get("end", cit.get("char_end", 0))
        c_id = cit.get("citation_id")

        is_matched = False
        is_needs_review = False
        review_reason = ""

        if c_type == "numeric":
            keys = cit.get("keys", [])
            # All keys in the bracket must be present
            if keys and all(k in numeric_bib_keys for k in keys):
                is_matched = True
        elif c_type in ("author_year", "jsd_apa7"):
            c_auth = cit.get("author", "").lower()
            c_yr = cit.get("year", "")
            org_aliases = ORGANIZATION_ALIASES.get(c_auth.strip(), [])

            for b_auths, b_yr, b_raw, b_dict in author_year_bib:
                author_matches = any(c_auth in a.lower() for a in b_auths)
                if not author_matches and org_aliases:
                    if any(al in a.lower() for al in org_aliases for a in b_auths) or any(al in b_raw.lower() for al in org_aliases):
                        author_matches = True

                if author_matches and (c_yr == b_yr or not b_yr):
                    is_matched = True
                    break

            # If deterministic matching did not resolve, consult Gemini if available
            if not is_matched and llm_handler and hasattr(llm_handler, "match_citation_to_references") and bibliography:
                try:
                    gem_res = llm_handler.match_citation_to_references(cit, bibliography)
                    from journal_engine.language.handlers import verify_gemini_citation_match
                    v_outcome, v_ref, v_details = verify_gemini_citation_match(gem_res, bibliography, cit)
                    if v_outcome == "MATCHED":
                        is_matched = True
                    elif v_outcome == "NEEDS_REVIEW":
                        is_needs_review = True
                        review_reason = v_details or "Candidate reference match requires confirmation"
                except Exception:
                    pass

        if is_matched:
            matched_count += 1
            continue

        if is_needs_review:
            issues.append({
                "rule_id": "MISSING_REFERENCE_INFORMATION",
                "category": "References",
                "severity": "Warning",
                "classification": "NEEDS_REVIEW",
                "validation_outcome": "needs_review",
                "is_provisional": False,
                "message": f"Citation '{c_raw}' on page {c_page} requires review: {review_reason}.",
                "original": c_raw,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
            })
            continue

        # Citation is unmatched: determine semantic outcome based on completeness & bib_status
        if is_selection or completeness != "complete":
            unresolved_count += 1
            is_sel = is_selection or completeness == "partial"
            issues.append({
                "rule_id": "MISSING_REFERENCE_INFORMATION",
                "category": "References",
                "severity": "Info" if is_sel else "Warning",
                "classification": "PENDING_DOCUMENT_VALIDATION" if is_sel else "PROVISIONAL",
                "validation_outcome": "pending_document_validation" if is_sel else "provisional",
                "is_provisional": True,
                "message": (
                    f"Citation '{c_raw}' detected. Reference matching requires full-document analysis."
                    if is_sel else
                    f"Citation '{c_raw}' cannot be verified: document completeness is uncertain."
                ),
                "original": c_raw,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
            })
        elif bib_status != "detected":
            unresolved_count += 1
            issues.append({
                "rule_id": "MISSING_REFERENCE_INFORMATION",
                "category": "References",
                "severity": "Warning",
                "classification": "PROVISIONAL",
                "validation_outcome": "unresolved",
                "is_provisional": True,
                "message": f"Citation '{c_raw}' unresolved: no References or Bibliography section was detected.",
                "original": c_raw,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
            })
        else:
            missing_count += 1
            issues.append({
                "rule_id": "MISSING_REFERENCE_INFORMATION",
                "category": "References",
                "severity": "Error",
                "classification": "CONFIRMED_MISSING",
                "validation_outcome": "confirmed_missing",
                "is_provisional": False,
                "message": f"Citation '{c_raw}' appears on page {c_page} but is missing from the references list.",
                "original": c_raw,
                "page_number": c_page,
                "para_index": c_para,
                "global_para_index": c_g_para,
                "char_start": c_start,
                "char_end": c_end,
                "citation_id": c_id,
            })

    stats = {
        "total_citations": total_citations,
        "matched_citations": matched_count,
        "missing_citations": missing_count,
        "unresolved_citations": unresolved_count,
    }
    return issues, stats


@CheckerRegistry.register("references")
class ReferencesChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        is_jsd = (
            profile.get("publisher") == "JSD Journal"
            or profile.get("journal_id") == "jsd"
            or profile.get("name") == "JSD Profile"
            or profile.get("tagging_standard") == "JSD_MANUAL_TAGGING_LIST"
        )
        if is_jsd:
            from journal_engine.checkers.jsd_references import (
                RULE_ID_JSD_REF,
                parse_jsd_citations,
                validate_jsd_document_references,
            )
            references = dom.back_matter.references
            body_paras = [
                p for p in dom.raw_paragraphs
                if "reference" not in p.style_name.lower()
                and p.text.strip().lower() != "references"
                and p.text.strip() not in references
            ]
            citations = []
            for p in body_paras:
                p_text = getattr(p, "text", "")
                p_page = getattr(p, "page_number", 1) or 1
                p_idx = getattr(p, "docx_para_index", 0)
                cits = parse_jsd_citations(p_text, page_number=p_page, para_index=p_idx)
                citations.extend(cits)

            jsd_issues, stats = validate_jsd_document_references(
                citations=citations,
                bibliography_texts=references,
                completeness="complete" if not getattr(dom, "is_selection", False) else "partial",
                bib_status="detected" if bool(references) else "not_detected",
                is_selection=getattr(dom, "is_selection", False)
            )

            for iss in jsd_issues:
                p_iss_idx = iss.get("para_index")
                if p_iss_idx is None:
                    p_iss_idx = -1
                issues.append(Issue(
                    rule_id=iss["rule_id"],
                    category=iss.get("category", "References"),
                    severity=iss.get("severity", "Warning"),
                    message=iss.get("message", ""),
                    original=iss.get("original", ""),
                    corrected=iss.get("corrected"),
                    para_index=p_iss_idx,
                    page_number=iss.get("page_number", 1) or 1,
                    validation_outcome=iss.get("validation_outcome", "none"),
                    is_provisional=iss.get("is_provisional", False),
                    classification=iss.get("classification", "NONE"),
                    confidence=iss.get("confidence", 1.0),
                    rule_explanation=RuleExplanation(
                        rule_id=iss["rule_id"],
                        description=iss.get("jsd_requirement", "JSD Reference and Citation Integrity."),
                        reason="JSD guidelines mandate strict adherence to APA 7th Edition Author-Date style."
                    )
                ))
                # Legacy alias for test_jsd_rules.py::test_jsd_reference_cross_matching
                if "rather than 'and' before the final author" in iss.get("message", ""):
                    issues.append(Issue(
                        rule_id="APA7_AMPERSAND",
                        category="References",
                        severity="Warning",
                        message="APA 7 style requires using an ampersand (&) instead of 'and' in the reference author list.",
                        original="and",
                        corrected="&",
                        para_index=p_iss_idx,
                        rule_explanation=RuleExplanation(
                            rule_id="APA7_AMPERSAND",
                            description="Checks for APA 7 compliant author separation.",
                            reason="APA 7 requires '&' between the last two authors in the reference list."
                        )
                    ))
            return issues
        
        references = dom.back_matter.references
        has_references = bool(references)

        # 1. Parse bibliography entries (both numeric and author-date)
        parsed_refs = []
        numeric_bib_entries = {}
        seen_refs = {}

        for idx, ref in enumerate(references):
            ref_str = ref.text if hasattr(ref, "text") else str(ref)
            ref_clean = ref_str.strip()
            if not ref_clean:
                continue
            ref_lower = ref_clean.lower()
            if ref_lower in ["references", "bibliography", "works cited", "reference list", "references and notes"]:
                continue
            if re.match(r'^(?:\d+[\.\)]\s*|(?:module|chapter|unit|section)\s+\d+[\.:\s\-]+)?(?:references|bibliography|works cited|literature cited|reference list)(?:\s+and\s+notes)?\s*$', ref_lower):
                continue

            clean_ref = re.sub(r'\s+', ' ', ref_str).strip().lower()
            if clean_ref in seen_refs:
                issues.append(Issue(
                    rule_id="DUPLICATE_REFERENCE",
                    category="References",
                    severity="Warning",
                    message="Duplicate entry found in references list.",
                    original=ref_str,
                    para_index=idx,
                    rule_explanation=RuleExplanation(
                        rule_id="DUPLICATE_REFERENCE",
                        description="Checks for duplicate bibliography entries.",
                        reason="Reference lists must not contain duplicate items."
                    )
                ))
            else:
                seen_refs[clean_ref] = idx

            # Try numeric reference
            num_ref = parse_numeric_reference(ref_str)
            if num_ref:
                numeric_bib_entries[num_ref["key"]] = (num_ref["raw"], idx)

            # Try author-date reference
            authors, year = parse_reference(ref_str)
            if authors and year:
                parsed_refs.append((authors, year, ref_str, idx))
            elif not num_ref:
                # Neither numeric nor standard author-date with year
                # Only flag as incomplete reference if it has plausible bibliographic structure
                if is_plausible_reference_candidate(ref_str):
                    issues.append(Issue(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        category="References",
                        severity="Warning",
                        message="Reference appears to be incomplete or missing publication year.",
                        original=ref_str,
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="MISSING_REFERENCE_INFORMATION",
                            description="Validates bibliographic information completeness.",
                            reason="All references must contain a publication year in parentheses or numeric index."
                        )
                    ))

            # APA 7 ampersand rule
            if is_jsd and " and " in ref_str:
                year_match = re.search(r'\((19\d{2}|20\d{2}|n\.d\.|in\s+press)\)', ref_str)
                if year_match and " and " in ref_str[:year_match.start()]:
                    issues.append(Issue(
                        rule_id="APA7_AMPERSAND",
                        category="References",
                        severity="Warning",
                        message="APA 7 style requires using an ampersand (&) instead of 'and' in the reference author list.",
                        original="and",
                        corrected="&",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="APA7_AMPERSAND",
                            description="Checks for APA 7 compliant author separation.",
                            reason="APA 7 requires '&' between the last two authors in the reference list."
                        )
                    ))

        # 2. In-text citation cross-matching
        body_paras = [p for p in dom.raw_paragraphs if "reference" not in p.style_name.lower() and p.text.strip().lower() != "references"]
        body_text = " ".join([p.text for p in body_paras])

        # A. Numeric citations matching
        num_citations = parse_numeric_citations(body_text)
        matched_num_keys = set()

        for n_cit in num_citations:
            keys = n_cit["keys"]
            raw_str = n_cit["raw"]
            
            if not has_references or getattr(dom, "is_selection", False):
                # Partial batch without bibliography section or selection -> Pending validation
                is_sel = getattr(dom, "is_selection", False)
                issues.append(Issue(
                    rule_id="MISSING_REFERENCE_INFORMATION",
                    category="References",
                    severity="Info" if is_sel else "Warning",
                    message=(
                        f"Citation '{raw_str}' detected. Reference matching requires full-document analysis."
                        if is_sel else
                        f"Citation '{raw_str}' awaits document-wide reference validation."
                    ),
                    original=raw_str,
                    validation_outcome="pending_document_validation" if is_sel else "provisional",
                    classification="PENDING_DOCUMENT_VALIDATION" if is_sel else "PROVISIONAL",
                    is_provisional=True,
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        description="Cross-checks citations against reference list.",
                        reason="Pending full-document reference validation." if is_sel else "Provisional finding awaiting document completeness."
                    )
                ))
            else:
                unmatched_keys = [k for k in keys if k not in numeric_bib_entries]
                if unmatched_keys:
                    issues.append(Issue(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        category="References",
                        severity="Error",
                        message=f"Citation '{raw_str}' appears in text but entry [{', '.join(unmatched_keys)}] is missing from references list.",
                        original=raw_str,
                        validation_outcome="confirmed_missing",
                        classification="CONFIRMED_MISSING",
                        is_provisional=False,
                        rule_explanation=RuleExplanation(
                            rule_id="MISSING_REFERENCE_INFORMATION",
                            description="Cross-checks citations against reference list.",
                            reason="All in-text citations must correspond to an entry in the bibliography."
                        )
                    ))
                else:
                    for k in keys:
                        matched_num_keys.add(k)

        # B. Author-date citations matching
        ay_citations = parse_citations(body_text)
        matched_ref_indices = set()

        for cit_author, cit_year, cit_full in ay_citations:
            matched_author = False
            matched_year = False

            if not has_references or getattr(dom, "is_selection", False):
                is_sel = getattr(dom, "is_selection", False)
                issues.append(Issue(
                    rule_id="MISSING_REFERENCE_INFORMATION",
                    category="References",
                    severity="Info" if is_sel else "Warning",
                    message=(
                        f"Citation '{cit_full}' detected. Reference matching requires full-document analysis."
                        if is_sel else
                        f"Citation '{cit_full}' awaits document-wide reference validation."
                    ),
                    original=cit_full,
                    validation_outcome="pending_document_validation" if is_sel else "provisional",
                    classification="PENDING_DOCUMENT_VALIDATION" if is_sel else "PROVISIONAL",
                    is_provisional=True,
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        description="Cross-checks citations against reference list.",
                        reason="Pending full-document reference validation." if is_sel else "Provisional finding awaiting document completeness."
                    )
                ))
                continue

            # Check unparseable / incomplete citations
            if not cit_author or not cit_year:
                issues.append(Issue(
                    rule_id="MISSING_REFERENCE_INFORMATION",
                    category="References",
                    severity="Warning",
                    message=f"Citation '{cit_full}' could not be reliably parsed into author and year.",
                    original=cit_full,
                    validation_outcome="unparseable",
                    classification="UNPARSEABLE",
                    is_provisional=False,
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        description="Cross-checks citations against reference list.",
                        reason="Citations must be parseable to match references."
                    )
                ))
                continue

            # Check ambiguous citations (multiple matching references)
            exact_author_year_refs = [
                (ra, ry, rt, ri) for ra, ry, rt, ri in parsed_refs
                if any(cit_author.lower() in a.lower() for a in ra) and cit_year == ry
            ]
            if len(exact_author_year_refs) > 1:
                issues.append(Issue(
                    rule_id="MISSING_REFERENCE_INFORMATION",
                    category="References",
                    severity="Warning",
                    message=f"Citation '{cit_full}' is ambiguous and matches multiple reference entries.",
                    original=cit_full,
                    validation_outcome="ambiguous",
                    classification="AMBIGUOUS",
                    is_provisional=False,
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        description="Cross-checks citations against reference list.",
                        reason="Ambiguous citation matches multiple references."
                    )
                ))
                continue

            for ref_authors, ref_year, ref_text, ref_idx in parsed_refs:
                if any(cit_author.lower() in a.lower() for a in ref_authors):
                    matched_author = True
                    if cit_year == ref_year:
                        matched_year = True
                        matched_ref_indices.add(ref_idx)
                        break

            if not matched_author:
                issues.append(Issue(
                    rule_id="MISSING_REFERENCE_INFORMATION",
                    category="References",
                    severity="Error",
                    message=f"Citation '{cit_full}' appears in the text but is missing from the references list.",
                    original=cit_full,
                    validation_outcome="confirmed_missing",
                    classification="CONFIRMED_MISSING",
                    is_provisional=False,
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        description="Cross-checks citations against reference list.",
                        reason="All in-text citations must correspond to an entry in the bibliography."
                    )
                ))
            elif not matched_year:
                ref_years = [ref_year for ref_authors, ref_year, _, _ in parsed_refs if any(cit_author.lower() in a.lower() for a in ref_authors)]
                ref_year_str = ref_years[0] if ref_years else "Unknown"
                issues.append(Issue(
                    rule_id="DISCREPANCY",
                    category="References",
                    severity="Warning",
                    message=f"Citation discrepancy: In-text citation has '{cit_author} ({cit_year})' but references list has '{cit_author} ({ref_year_str})'.",
                    original=cit_full,
                    validation_outcome="discrepancy",
                    is_provisional=False,
                    rule_explanation=RuleExplanation(
                        rule_id="DISCREPANCY",
                        description="Checks for author/year citation mismatches.",
                        reason="Author names and publication years must match between text citations and reference lists."
                    )
                ))

        # 3. Report uncited references in bibliography (only in full document mode)
        if has_references and not getattr(dom, "is_selection", False):
            # Numeric uncited
            for k, (ref_str, ref_idx) in numeric_bib_entries.items():
                if k not in matched_num_keys:
                    issues.append(Issue(
                        rule_id="UNCITED_REFERENCE",
                        category="References",
                        severity="Warning",
                        message=f"Reference [{k}] is listed in the bibliography but does not appear to be cited in the body text.",
                        original=ref_str,
                        para_index=ref_idx,
                        rule_explanation=RuleExplanation(
                            rule_id="UNCITED_REFERENCE",
                            description="Verifies that all bibliography entries are cited.",
                            reason="Reference list items that are not cited in the text must be removed."
                        )
                    ))
            # Author-date uncited
            for idx, (ref_authors, ref_year, ref_text, ref_idx) in enumerate(parsed_refs):
                if ref_idx not in matched_ref_indices:
                    issues.append(Issue(
                        rule_id="UNCITED_REFERENCE",
                        category="References",
                        severity="Warning",
                        message=f"Reference '{ref_text[:50]}...' is listed in the bibliography but does not appear to be cited in the body text.",
                        original=ref_text,
                        para_index=ref_idx,
                        rule_explanation=RuleExplanation(
                            rule_id="UNCITED_REFERENCE",
                            description="Verifies that all bibliography entries are cited.",
                            reason="Reference list items that are not cited in the text must be removed."
                        )
                    ))

        return issues
