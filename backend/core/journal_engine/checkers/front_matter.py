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

        # Validate Authors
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
                    if clean_a and not clean_a.isupper():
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
                for p in dom.raw_paragraphs:
                    p_txt = p.text.strip().lower()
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
                            para_index=next((i for i, p in enumerate(dom.raw_paragraphs) if corr_raw in p.text), None),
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
        if dom.front_matter.keywords:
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

        return issues
