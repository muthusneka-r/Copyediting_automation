import re
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM
from journal_engine.metadata.validator import MetadataValidator


@CheckerRegistry.register("front_matter")
class FrontMatterChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        validator = MetadataValidator()

        # Abstract configuration
        target_words = profile.get("abstract_target_words")
        min_words = profile.get("abstract_min_words", 150)
        max_words = profile.get("abstract_max_words", 250)
        
        # Keyword configuration
        kw_min = profile.get("keywords_min", 4)
        kw_max = profile.get("keywords_max", 8)
        kw_placement = profile.get("keywords_placement", "standard")
        author_case_pref = profile.get("author_name_case", "title_case")

        # Validate Title
        if dom.front_matter.title:
            corrected_title, title_errors = validator.validate_title(dom.front_matter.title)
            title_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text == dom.front_matter.title), -1)
            for err in title_errors:
                issues.append(Issue(
                    rule_id="TITLE_FORMAT",
                    category="Metadata",
                    severity="Warning",
                    message=err,
                    original=dom.front_matter.title,
                    corrected=corrected_title,
                    para_index=title_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="TITLE_FORMAT",
                        description="Checks if title complies with style guidelines.",
                        reason="Titles must be left-aligned, title case, bold, with no end period."
                    )
                ))

        # Validate Title Acronyms (SAGE Style Guide p. 7)
        if profile.get("check_title_acronyms", True):
            self._check_title_acronyms(dom, profile, issues)

        # Validate Authors
        if dom.front_matter.authors:
            # Filter out any standalone heading/label (e.g. "Authors:", "Author:", "Authors")
            dom.front_matter.authors = [
                a for a in dom.front_matter.authors
                if not re.match(r'^authors?\s*:?$', re.sub(r'</?[a-zA-Z]+>', '', a).strip(), flags=re.IGNORECASE)
            ]

        if dom.front_matter.authors:
            corrected_authors, author_errors = validator.validate_authors(dom.front_matter.authors)
            author_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text == dom.front_matter.authors[0]), -1)
            for err in author_errors:
                issues.append(Issue(
                    rule_id="AUTHOR_FORMAT",
                    category="Metadata",
                    severity="Warning",
                    message=err,
                    para_index=author_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="AUTHOR_FORMAT",
                        description="Checks author name formatting (e.g. salutation removal).",
                        reason="Designators like Dr, Mr, and Professor are not permitted."
                    )
                ))

            # Profile-driven author casing
            if author_case_pref == "uppercase":
                for a in dom.front_matter.authors:
                    clean_a = re.sub(r'</?[a-zA-Z]+>', '', a).strip()
                    if clean_a and not re.match(r'^authors?\s*:?$', clean_a, flags=re.IGNORECASE) and not clean_a.isupper():
                        a_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if clean_a in p.text or a in p.text), author_idx)
                        issues.append(Issue(
                            rule_id="AUTHOR_CASE_UPPER",
                            category="Metadata",
                            severity="Warning",
                            message=f"Journal style requires author names to be set in ALL CAPS: '{clean_a}'.",
                            original=clean_a,
                            corrected=clean_a.upper(),
                            para_index=a_idx,
                            rule_explanation=RuleExplanation(
                                rule_id="AUTHOR_CASE_UPPER",
                                description="Checks author name capitalization.",
                                reason="Publisher requires author names to be capitalized in ALL CAPS."
                            )
                        ))

        # Validate Affiliations
        if dom.front_matter.affiliations:
            corrected_aff, aff_errors = validator.validate_affiliations(dom.front_matter.affiliations)
            aff_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text == dom.front_matter.affiliations[0]), -1)
            for err in aff_errors:
                issues.append(Issue(
                    rule_id="AFFILIATION_FORMAT",
                    category="Metadata",
                    severity="Warning",
                    message=err,
                    para_index=aff_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="AFFILIATION_FORMAT",
                        description="Checks formatting and details in author affiliations.",
                        reason="Address elements like street, road, fax, and phone numbers must be removed."
                    )
                ))
        else:
            has_aff = False
            if getattr(dom, "document_metadata", None):
                author_meta = dom.document_metadata.get("author", "")
                if any(k in author_meta.lower() for k in ["university", "department", "college", "institute", "faculty"]):
                    has_aff = True
            if not has_aff:
                aff_kws = ["university", "department of", "faculty of", "school of", "college of", "institute of", "institute for", "laboratory", "hospital", "centre for", "center for", "polytechnic"]
                for idx, p in enumerate(dom.raw_paragraphs):
                    p_txt = p.text.strip().lower()
                    # Skip if this paragraph is part of acknowledgements or funding
                    is_ack_or_funding = (
                        any(dom.raw_paragraphs[k].text.strip().lower().startswith("acknowledgement") or "<ack>" in dom.raw_paragraphs[k].text.lower() for k in range(max(0, idx - 2), idx)) or
                        any(fk in p_txt for fk in ["funding", "grant", "supported by", "financial support", "made possible with funding"])
                    )
                    if is_ack_or_funding:
                        continue
                    if "<affl>" in p_txt or p_txt.startswith("affiliation:") or p_txt.startswith("affiliations:"):
                        has_aff = True
                        break
                    if any(ak in p_txt for ak in aff_kws) and len(p.text.split()) < 35:
                        has_aff = True
                        break

            if not has_aff:
                issues.append(Issue(
                    rule_id="MISSING_AFFILIATION",
                    category="Metadata",
                    severity="Error",
                    message="Author affiliation details are missing.",
                    para_index=-1,
                    is_document_level=True,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_AFFILIATION",
                        description="Validates presence of author affiliations.",
                        reason="Publisher requires author affiliations to be listed."
                    )
                ))

        # Validate Corresponding Author
        corr_rule = profile.get("corresponding_author_rule")
        if corr_rule == "email_after_affiliation":
            # Check if there is a separate standalone corresponding-author section/paragraph
            for idx, p in enumerate(dom.raw_paragraphs):
                p_text_lower = p.text.lower()
                clean_p = p.text.strip()
                if "corresponding author" in p_text_lower or "correspondence" in p_text_lower:
                    # If this paragraph is exclusively a separate corresponding author header/block
                    # (e.g. "Corresponding author: John Doe" or standalone "Corresponding Author:")
                    # rather than email placed with author/affiliation
                    is_standalone_corr = (
                        clean_p.lower().startswith("corresponding author:") or
                        clean_p.lower().startswith("correspondence:") or
                        clean_p.lower() in ("corresponding author", "correspondence to:") or
                        (len(clean_p.split()) < 15 and not any(aff.lower() in p_text_lower for aff in dom.front_matter.affiliations))
                    )
                    if is_standalone_corr and not profile.get("allow_separate_corresponding_section", False):
                        issues.append(Issue(
                            rule_id="CORRESPONDING_AUTHOR_PLACEMENT",
                            category="Metadata",
                            severity="Warning",
                            message="Journal requires corresponding author's email after affiliation; no separate corresponding author section should be added.",
                            original=p.text,
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="CORRESPONDING_AUTHOR_PLACEMENT",
                                description="Checks corresponding author placement.",
                                reason="Style requires corresponding author email to follow affiliation with no separate section."
                            )
                        ))

            # Case C: If multiple authors and multiple affiliations exist, verify that corresponding author affiliation mapping is clear
            if dom.front_matter.corresponding_author:
                corr_info = dom.front_matter.corresponding_author
                corr_author = corr_info.get("author", "")
                corr_raw = corr_info.get("raw", "")
                # Check if multiple affiliations exist and the raw line has no affiliation specified
                if len(dom.front_matter.affiliations) > 1:
                    has_explicit_aff = any(aff.lower() in corr_raw.lower() for aff in dom.front_matter.affiliations)
                    # Check for superscript/footnote markers like [1], (1), *, or †
                    has_symbol_marker = bool(re.search(r'[\d*†‡§#]', corr_info.get("author", "")))
                    if not has_explicit_aff and not has_symbol_marker:
                        issues.append(Issue(
                            rule_id="CORRESPONDING_AUTHOR_AFFILIATION_AMBIGUOUS",
                            category="Author Query",
                            severity="Warning",
                            message=f"Affiliation for corresponding author '{corr_author}' is ambiguous across multiple affiliations. Please confirm affiliation.",
                            original=corr_raw,
                            para_index=next((i for i, p in enumerate(dom.raw_paragraphs) if corr_raw in p.text), -1),
                            status="Query",
                            rule_explanation=RuleExplanation(
                                rule_id="CORRESPONDING_AUTHOR_AFFILIATION_AMBIGUOUS",
                                description="Verifies corresponding author affiliation link.",
                                reason="When multiple affiliations exist, author affiliation mapping must be unambiguous."
                            )
                        ))

        # Validate Abstract
        if dom.front_matter.abstract:
            word_count = len(dom.front_matter.abstract.split())
            abs_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text == dom.front_matter.abstract), -1)
            
            if target_words:
                # Target-based requirement with tolerance
                if word_count < min_words or word_count > max_words:
                    issues.append(Issue(
                        rule_id="ABSTRACT_WORD_COUNT",
                        category="Metadata",
                        severity="Warning",
                        message=f"Abstract word count ({word_count}) significantly exceeds target (~{target_words} words; acceptable range: {min_words}–{max_words} words). Editorial trimming required.",
                        original=f"Abstract: {word_count} words",
                        para_index=abs_idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="ABSTRACT_WORD_COUNT",
                            description="Validates length of abstract against target.",
                            reason=f"Journal specifies an abstract of approximately {target_words} words (tolerance range: {min_words}–{max_words} words)."
                        )
                    ))
            elif word_count < min_words or word_count > max_words:
                issues.append(Issue(
                    rule_id="ABSTRACT_WORD_COUNT",
                    category="Metadata",
                    severity="Warning",
                    message=f"Abstract word count ({word_count}) is outside the recommended range ({min_words}-{max_words}).",
                    original=f"Abstract: {word_count} words",
                    para_index=abs_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id="ABSTRACT_WORD_COUNT",
                        description="Validates length of abstract.",
                        reason=f"Word limit for abstract is recommended to be {min_words} to {max_words} words."
                    )
                ))
        else:
            has_abs = False
            if getattr(dom, "document_metadata", None):
                subj = dom.document_metadata.get("subject", "").strip()
                comm = dom.document_metadata.get("comments", "").strip()
                if (subj and len(subj.split()) >= 15) or (comm and len(comm.split()) >= 15):
                    has_abs = True
            if not has_abs:
                for p in dom.raw_paragraphs:
                    p_clean = re.sub(r'</?[a-zA-Z]+>', '', p.text).strip().lower()
                    if any(p_clean.startswith(m) for m in ["abstract", "<abs>", "executive summary", "summary:"]) or "abstract" in p.style_name.lower():
                        has_abs = True
                        break

            if not has_abs:
                issues.append(Issue(
                    rule_id="MISSING_ABSTRACT",
                    category="Metadata",
                    severity="Error",
                    message="Abstract is missing from the manuscript.",
                    para_index=-1,
                    is_document_level=True,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_ABSTRACT",
                        description="Checks if an abstract is provided.",
                        reason="Research and Original articles must include an abstract."
                    )
                ))

        # Validate Keywords
        # A style that sets no keyword count (Wiley) must not be told "at least 4".
        if dom.front_matter.keywords and profile.get("require_keywords", True):
            kw_count = len(dom.front_matter.keywords)
            kw_idx = -1
            for idx, p in enumerate(dom.raw_paragraphs):
                if any(k.lower() in p.text.lower() for k in dom.front_matter.keywords):
                    kw_idx = idx
                    break
            if kw_count > kw_max:
                issues.append(Issue(
                    rule_id="KEYWORD_COUNT",
                    category="Metadata",
                    severity="Warning",
                    message=f"Found {kw_count} keywords. Journal allows up to a maximum of {kw_max} keywords. Please reduce count.",
                    original=f"Keywords: {kw_count}",
                    para_index=kw_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id="KEYWORD_COUNT",
                        description="Validates maximum number of keywords.",
                        reason=f"Journal specifies a maximum of {kw_max} keywords."
                    )
                ))
            elif kw_count < kw_min:
                issues.append(Issue(
                    rule_id="KEYWORD_COUNT",
                    category="Metadata",
                    severity="Warning",
                    message=f"Found {kw_count} keywords. Journal requires at least {kw_min} keywords.",
                    original=f"Keywords: {kw_count}",
                    para_index=kw_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id="KEYWORD_COUNT",
                        description="Validates minimum number of keywords.",
                        reason=f"Journal requires at least {kw_min} keywords to aid indexing."
                    )
                ))

            # Validate Keyword Placement
            if kw_placement == "same_line_after_abstract":
                # Check if keywords appear on separate line from abstract
                for idx, p in enumerate(dom.raw_paragraphs):
                    p_lower = p.text.strip().lower()
                    if p_lower.startswith("keyword") or p_lower.startswith("<kw>"):
                        issues.append(Issue(
                            rule_id="KEYWORD_PLACEMENT",
                            category="Metadata",
                            severity="Warning",
                            message="Journal requires keywords to appear on the same line after the abstract.",
                            original=p.text,
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="KEYWORD_PLACEMENT",
                                description="Checks placement of keywords.",
                                reason="Style sheet specifies keywords and key terms should be set on the same line after the abstract."
                            )
                        ))
                        break
        else:
            has_kw = False
            if getattr(dom, "document_metadata", None):
                kw_meta = dom.document_metadata.get("keywords", "").strip()
                if kw_meta:
                    has_kw = True
            if not has_kw:
                for p in dom.raw_paragraphs:
                    p_clean = re.sub(r'</?[a-zA-Z]+>', '', p.text).strip().lower()
                    if p_clean.startswith("keyword") or p_clean.startswith("<kw>") or p_clean.startswith("key word") or p_clean.startswith("index terms"):
                        has_kw = True
                        break

            if not has_kw:
                issues.append(Issue(
                    rule_id="MISSING_KEYWORDS",
                    category="Metadata",
                    severity="Error",
                    message="Keywords are missing from the manuscript.",
                    para_index=-1,
                    is_document_level=True,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_KEYWORDS",
                        description="Checks if keywords are present.",
                        reason="Manuscripts must provide keywords for searchability."
                    )
                ))

        # A style that sets no abstract, keyword or affiliation rule (Wiley) gets none of their queries.
        off = set()
        if profile.get("require_abstract") is False:
            off |= {"MISSING_ABSTRACT", "ABSTRACT_WORD_COUNT"}
        if profile.get("require_keywords") is False:
            off |= {"MISSING_KEYWORDS", "KEYWORD_COUNT"}
        if profile.get("require_affiliations") is False:
            off |= {"MISSING_AFFILIATION"}
        issues = [i for i in issues if i.rule_id not in off]
        return issues

    @staticmethod
    def _is_acronym_expanded_in_text(acronym: str, text: str) -> bool:
        """
        Determines whether `acronym` is expanded locally in `text`.
        Supported patterns:
        1. Preceding parenthetical: 'Whole-Institution Approach (WIA)' or 'Whole-institution approaches (WIAs)'
        2. Following parenthetical: 'WIA (Whole-Institution Approach)'
        3. Adjacent delimiter syntax: 'Whole-Institution Approach: WIA', 'WIA: Whole-Institution Approach',
           'Whole-Institution Approach - WIA', or 'WIA - Whole-Institution Approach'.
        Distant words whose initials happen to spell the acronym are explicitly rejected.
        """
        if not text or not acronym:
            return False

        clean_text = text.replace('\u201c', '"').replace('\u201d', '"').replace('\u2018', "'").replace('\u2019', "'")
        clean_text = clean_text.replace('\u2013', '-').replace('\u2014', '-')

        stop_words = {'of', 'to', 'the', 'for', 'in', 'on', 'and', 'a', 'an', 'at', 'by', 'with', 'from'}

        # Determine base acronym (e.g. WIAs -> WIA, SDGs -> SDG)
        base_acronym = acronym
        if len(acronym) > 2 and acronym.endswith('s') and acronym[:-1].isupper():
            base_acronym = acronym[:-1]
        
        k = len(base_acronym)
        if k < 2:
            return False

        acr_pattern = re.compile(rf'\b{re.escape(base_acronym)}(?:s)?\b')

        for match in acr_pattern.finditer(clean_text):
            start, end = match.start(), match.end()

            # 1. Preceding parenthetical: "Expansion (WIA)" or "Expansion [WIA]"
            pre_text = clean_text[:start].rstrip()
            if pre_text.endswith('(') or pre_text.endswith('['):
                open_delim_idx = len(pre_text) - 1
                post_text = clean_text[end:].lstrip()
                if post_text.startswith(')') or post_text.startswith(']'):
                    before_paren = clean_text[:open_delim_idx].rstrip()
                    raw_words = re.findall(r'[a-zA-Z]+', before_paren)
                    if len(raw_words) >= k:
                        candidate_slice = raw_words[-k*2:]
                        content_words = [w for w in candidate_slice if w.lower() not in stop_words]
                        if len(content_words) >= k:
                            if ''.join(w[0].upper() for w in content_words[-k:]) == base_acronym.upper():
                                return True

            # 2. Following parenthetical: "WIA (Expansion)" or "WIA [Expansion]"
            post_match = re.match(r'^\s*[\(\[]([^\)\]]+)[\)\]]', clean_text[end:])
            if post_match:
                inside_paren = post_match.group(1).strip()
                raw_words = re.findall(r'[a-zA-Z]+', inside_paren)
                content_words = [w for w in raw_words if w.lower() not in stop_words]
                if len(content_words) >= k:
                    if ''.join(w[0].upper() for w in content_words[:k]) == base_acronym.upper():
                        return True

            # 3. Adjacent colon or dash expansion:
            # 3a. Immediately preceding delimiter: "Whole-Institution Approach: WIA"
            pre_delim_match = re.search(r'([:\-])\s*$', pre_text)
            if pre_delim_match:
                before_delim = pre_text[:pre_delim_match.start()].rstrip()
                raw_words = re.findall(r'[a-zA-Z]+', before_delim)
                if len(raw_words) >= k:
                    candidate_slice = raw_words[-k*2:]
                    content_words = [w for w in candidate_slice if w.lower() not in stop_words]
                    if len(content_words) >= k:
                        if ''.join(w[0].upper() for w in content_words[-k:]) == base_acronym.upper():
                            return True

            # 3b. Immediately following delimiter: "WIA: Whole-Institution Approach"
            post_delim_match = re.match(r'^\s*([:\-])\s*([a-zA-Z\s\-]+)', clean_text[end:])
            if post_delim_match:
                after_delim = post_delim_match.group(2).strip()
                raw_words = re.findall(r'[a-zA-Z]+', after_delim)
                content_words = [w for w in raw_words if w.lower() not in stop_words]
                if len(content_words) >= k:
                    if ''.join(w[0].upper() for w in content_words[:k]) == base_acronym.upper():
                        return True

        return False

    @staticmethod
    def _is_acronym_defined_in_abstract(acronym: str, abstract: str) -> bool:
        """
        Verifies if an acronym is genuinely defined in the abstract per SAGE Style Guide p. 7.
        Requires the acronym to be locally expanded in the abstract.
        """
        if not abstract:
            return False
        return FrontMatterChecker._is_acronym_expanded_in_text(acronym, abstract)

    def _check_title_acronyms(self, dom: DocumentDOM, profile: Dict[str, Any], issues: List[Issue]) -> None:
        title_text = (dom.front_matter.title or "").strip()
        title_idx = -1

        if title_text:
            title_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if title_text in p.text.strip()), -1)
        else:
            for i, p in enumerate(dom.raw_paragraphs):
                s_low = (p.style_name or "").lower()
                clean_p = p.text.strip()
                if clean_p and ("title" in s_low or clean_p.startswith("<AT>")):
                    title_text = re.sub(r'^<AT>\s*', '', clean_p)
                    title_idx = i
                    break

        if not title_text:
            return

        # Skip if title is entirely uppercase (e.g. ALL CAPS style heading)
        letters = [c for c in title_text if c.isalpha()]
        if len(letters) > 15 and sum(1 for c in letters if c.isupper()) / len(letters) > 0.7:
            return

        # Build abstract text
        abstract_text = (dom.front_matter.abstract or "").strip()
        if not abstract_text:
            abs_paras = []
            for p in dom.raw_paragraphs:
                clean_p = p.text.strip()
                if "<Abs>" in clean_p or "abstract" in (p.style_name or "").lower():
                    abs_paras.append(clean_p)
            abstract_text = " ".join(abs_paras)

        # 1. Permitted exceptions explicitly cited in SAGE Guide pp. 27-28:
        # p. 27: DNA (better known than full term)
        # p. 28: USA, UK, UN, WHO, NATO, UNESCO, PhD, DPhil, MSc, MA, AD, BC
        sage_cited_permitted = {
            "DNA", "USA", "UK", "UN", "WHO", "NATO", "UNESCO",
            "PHD", "DPHIL", "MSC", "MA", "AD", "BC"
        }
        # 2. Standard conventional scholarly degree initialisms and international standards:
        scholarly_initialisms = {
            "BA", "BSC", "MD", "RNA", "COVID-19", "COVID", "HIV", "AIDS", "EU", "OECD"
        }
        # 3. Common 2-letter uppercase English words
        common_words = {
            "IN", "ON", "OF", "TO", "AT", "BY", "AN", "AS", "NO", "OR", "IT", "IS", "IF", "SO", "DO", "UP"
        }
        # 4. Roman numerals
        roman_numerals = {
            "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X",
            "XI", "XII", "XIII", "XIV", "XV", "XVI", "XVII", "XVIII", "XIX", "XX"
        }

        permitted_set = set(sage_cited_permitted | scholarly_initialisms | common_words | roman_numerals)
        custom_permitted = profile.get("permitted_title_acronyms", [])
        if custom_permitted:
            permitted_set.update(p.upper() for p in custom_permitted)

        # Extract uppercase tokens >= 2 characters (e.g. WIA, ESD, WIAs)
        raw_candidates = re.findall(r'\b[A-Z]{2,}(?:s)?\b', title_text)
        candidates = []
        seen_bases = set()
        for c in raw_candidates:
            c_base = c[:-1] if (c.endswith('s') and len(c) > 2) else c
            if c.upper() not in permitted_set and c_base.upper() not in permitted_set and c_base.upper() not in seen_bases:
                seen_bases.add(c_base.upper())
                candidates.append(c)

        for acronym in candidates:
            # 1. Check if acronym is expanded locally in the title
            if self._is_acronym_expanded_in_text(acronym, title_text):
                continue
            # 2. Check if acronym is defined in the abstract per SAGE p. 7
            if self._is_acronym_defined_in_abstract(acronym, abstract_text):
                continue

            # Flag unexplained title acronym with standard SAGE author query
            issues.append(Issue(
                rule_id="TITLE_UNEXPANDED_ACRONYM",
                category="Author Query",
                severity="Warning",
                message=f"Author: As per journal style, abbreviations and acronyms in the title ('{acronym}') should be expanded unless already defined in the abstract. Please clarify or provide the full expansion.",
                original=acronym,
                para_index=title_idx,
                status="Query",
                rule_explanation=RuleExplanation(
                    rule_id="TITLE_UNEXPANDED_ACRONYM",
                    description="Checks for unexplained abbreviations or acronyms in the article title.",
                    reason="SAGE Style Guide (p. 7) specifies that abbreviations and acronyms in titles must be expanded unless defined in the abstract or explicitly permitted by journal rules."
                )
            ))

