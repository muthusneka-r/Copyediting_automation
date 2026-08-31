import re
from typing import List, Dict, Any, Tuple
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


def parse_reference(ref_text: str) -> Tuple[List[str], str]:
    # Extract year: (19xx) or (20xx) or (n.d.) or (in press)
    year_match = re.search(r'\((19\d{2}|20\d{2}|n\.d\.|in\s+press)\)', ref_text)
    if not year_match:
        return [], ""
    year = year_match.group(1)
    
    # Authors are before the year
    authors_part = ref_text[:year_match.start()].strip()
    
    # Extract clean author names
    author_names = []
    if any(org in authors_part.lower() for org in ["unesco", "united nations", "organisation", "oecd", "world commission", "susedi"]):
        # Org name
        author_names = [authors_part.strip("., ")]
    else:
        # Split by commas and conjunctions
        parts = re.split(r',|\b&\b|\band\b', authors_part)
        for p in parts:
            p_clean = p.strip(".,() ")
            # Ignore single initials (e.g. "J" or "P")
            if p_clean and len(p_clean) > 1 and p_clean[0].isupper():
                author_names.append(p_clean)
                
    return author_names, year


def parse_citations(text: str) -> List[Tuple[str, str, str]]:
    citations = []
    
    # 1. Parenthetical Citations: e.g. (Mathie and Wals, 2022) or (Holst, 2022; Torsdottir et al., 2024)
    paren_matches = re.findall(r'\(([^)]+)\)', text)
    for block in paren_matches:
        # Ignore common parenthetical text that are not citations
        if any(w in block.lower() for w in ["e.g.", "i.e.", "see figure", "see table", "figure", "table"]):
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
                        citations.append((p_clean, year, f"({sub})"))

    # 2. Narrative Citations: e.g. Cialdini et al. (1997) or Boski (1983)
    narrative_matches = re.finditer(
        r'\b([A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s*(?:and|&)\s*[A-Z][a-zA-Z\u00c0-\u017f\-]+|\s+et\s+al\.)?)\s*\(\s*(19\d{2}|20\d{2}|n\.d\.|in\s+press)\s*\)',
        text
    )
    for m in narrative_matches:
        author_part = m.group(1).strip()
        year = m.group(2)
        parts = re.split(r'\band\b|\b&\b', author_part)
        for p in parts:
            p_clean = p.strip(".,() ")
            if "et al" in p_clean.lower():
                p_clean = p_clean.lower().replace("et al", "").strip()
            if p_clean and len(p_clean) > 1 and p_clean[0].isupper():
                citations.append((p_clean, year, f"{author_part} ({year})"))
                
    return citations


@CheckerRegistry.register("references")
class ReferencesChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        is_jsd = profile.get("publisher") == "JSD Journal"
        
        # References from back matter
        references = dom.back_matter.references
        
        # 1. Check for duplicates in references
        seen_refs = {}
        for idx, ref in enumerate(references):
            clean_ref = re.sub(r'\s+', ' ', ref).strip().lower()
            if clean_ref in seen_refs:
                issues.append(Issue(
                    rule_id="DUPLICATE_REFERENCE",
                    category="References",
                    severity="Warning",
                    message="Duplicate entry found in references list.",
                    original=ref,
                    para_index=idx,
                    rule_explanation=RuleExplanation(
                        rule_id="DUPLICATE_REFERENCE",
                        description="Checks for duplicate bibliography entries.",
                        reason="Reference lists must not contain duplicate items."
                    )
                ))
            else:
                seen_refs[clean_ref] = idx

        # Parse reference lists
        parsed_refs = []  # List of (ref_authors, ref_year, original_text, index)
        for idx, ref in enumerate(references):
            authors, year = parse_reference(ref)
            if not year:
                # Missing year / incomplete reference
                issues.append(Issue(
                    rule_id="MISSING_REFERENCE_INFORMATION",
                    category="References",
                    severity="Warning",
                    message="Reference appears to be incomplete or missing publication year.",
                    original=ref,
                    para_index=idx,
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        description="Validates bibliographic information completeness.",
                        reason="All references must contain a publication year in parentheses."
                    )
                ))
            else:
                parsed_refs.append((authors, year, ref, idx))

            # Check APA 7 ampersand rule
            if is_jsd and " and " in ref:
                # Verify if 'and' is in the authors section (before year)
                year_match = re.search(r'\((19\d{2}|20\d{2}|n\.d\.|in\s+press)\)', ref)
                if year_match and " and " in ref[:year_match.start()]:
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
        # Build full body text to check citations
        # Exclude references section itself from body text to prevent matching citation text in bibliography!
        body_paras = [p for p in dom.raw_paragraphs if "reference" not in p.style_name.lower() and p.text.strip().lower() != "references"]
        body_text = " ".join([p.text for p in body_paras])
        
        citations = parse_citations(body_text)
        
        # Keep track of which references were matched to citations
        matched_ref_indices = set()

        for cit_author, cit_year, cit_full in citations:
            # Look for matches in references
            matched_author = False
            matched_year = False
            
            for ref_authors, ref_year, ref_text, ref_idx in parsed_refs:
                if any(cit_author.lower() in a.lower() for a in ref_authors):
                    matched_author = True
                    if cit_year == ref_year:
                        matched_year = True
                        matched_ref_indices.add(ref_idx)
                        break
            
            if not matched_author:
                # Completely missing reference
                issues.append(Issue(
                    rule_id="MISSING_REFERENCE_INFORMATION",
                    category="References",
                    severity="Warning",
                    message=f"Citation '{cit_full}' appears in the text but is missing from the references list.",
                    original=cit_full,
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_REFERENCE_INFORMATION",
                        description="Cross-checks citations against reference list.",
                        reason="All in-text citations must correspond to an entry in the bibliography."
                    )
                ))
            elif not matched_year:
                # Discrepancy / Author/Year mismatch
                # Find mismatch year
                ref_years = [ref_year for ref_authors, ref_year, _, _ in parsed_refs if any(cit_author.lower() in a.lower() for a in ref_authors)]
                ref_year_str = ref_years[0] if ref_years else "Unknown"
                issues.append(Issue(
                    rule_id="DISCREPANCY",
                    category="References",
                    severity="Warning",
                    message=f"Citation discrepancy: In-text citation has '{cit_author} ({cit_year})' but references list has '{cit_author} ({ref_year_str})'.",
                    original=cit_full,
                    rule_explanation=RuleExplanation(
                        rule_id="DISCREPANCY",
                        description="Checks for author/year citation mismatches.",
                        reason="Author names and publication years must match between text citations and reference lists."
                    )
                ))

        # 3. Report uncited references in bibliography
        for idx, (ref_authors, ref_year, ref_text, ref_idx) in enumerate(parsed_refs):
            if ref_idx not in matched_ref_indices:
                first_author = ref_authors[0] if ref_authors else "Unknown"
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
