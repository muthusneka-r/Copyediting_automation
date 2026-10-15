import re
from typing import List, Dict, Any, Optional
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM, Paragraph


RULE_ID_JSD_STRUCTURE_TAG = "JSD_ARTICLE_STRUCTURE_TAGGING_001"


def is_title_case(s: str) -> bool:
    words = s.split()
    if not words:
        return True
    small_words = {"a", "an", "the", "and", "but", "or", "for", "nor", "on", "in", "at", "to", "by", "of", "with"}
    for idx, w in enumerate(words):
        cleaned = re.sub(r'[^a-zA-Z]', '', w)
        if not cleaned:
            continue
        if idx == 0 or idx == len(words) - 1:
            if not cleaned[0].isupper():
                return False
        else:
            if cleaned.lower() not in small_words and not cleaned[0].isupper():
                return False
    return True


@CheckerRegistry.register("jsd_tagging")
class JSDTaggingChecker(Checker):
    """
    Checks and generates JSD structural tags based on semantic document structure:
    Rule ID: JSD_ARTICLE_STRUCTURE_TAGGING_001

    Required Tags:
    <AType>   Article Type (Editorial/Book Review/Case Study/etc.)
    <AT>      Article Title
    <Auth>    Authors
    <Affl>    Affiliations
    <Corresp> Corresponding Author
    <ES>      Executive Summary Begins / </ES> Ends (Optional)
    <Abs>     Abstract Begins / </Abs> Ends
    <Epigraph>Epigraph Begins / <Epigraph> Ends (Optional quotation at body start)
    <Level A> First Level Head
    <Level B> Second Level Head
    <Level C> Third Level Head
    <BQ>      Block Quote Begins / </BQ> Ends
    <Ack>     Acknowledgement Title
    <Ref>     References Title
    """

    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues: List[Issue] = []
        is_jsd = (
            profile.get("publisher") == "JSD Journal" or
            profile.get("tagging_standard") == "JSD_MANUAL_TAGGING_LIST"
        )
        if not is_jsd:
            return issues

        # Identify structural landmarks in the document
        front_matter_limit, first_heading_idx = self._find_front_matter_boundary(dom)

        # ── 1. Article Type Tag (<AType>) ──
        self._check_article_type(dom, issues)

        # ── 2. Article Title Tag (<AT>) ──
        self._check_article_title(dom, issues, front_matter_limit)

        # ── 3. Authors Tag (<Auth>) ──
        self._check_authors(dom, issues, front_matter_limit)

        # ── 4. Affiliations Tag (<Affl>) ──
        self._check_affiliations(dom, issues, front_matter_limit)

        # ── 5. Corresponding Author Tag (<Corresp>) ──
        self._check_correspondence(dom, issues, front_matter_limit)

        # ── 6. Executive Summary Tag (<ES> ... </ES>) (Optional) ──
        es_indices = self._check_executive_summary(dom, issues, front_matter_limit, first_heading_idx)

        # ── 7. Abstract Tag (<Abs> ... </Abs>) ──
        abs_indices = self._check_abstract(dom, issues, front_matter_limit, first_heading_idx)

        # ── 8. Epigraph Tag (<Epigraph>) vs Block Quotes (<BQ> ... </BQ>) ──
        epigraph_indices = self._check_epigraph(dom, issues, front_matter_limit, first_heading_idx)

        # ── 9. Block Quotes (<BQ> ... </BQ>) ──
        self._check_block_quotes(dom, profile, issues, exclude_indices=epigraph_indices.union(abs_indices).union(es_indices))

        # ── 10. Headings (<Level A>, <Level B>, <Level C>) & Back Matter (<Ack>, <Ref>) ──
        self._check_headings_and_back_matter(
            dom, issues,
            exclude_indices=epigraph_indices.union(abs_indices).union(es_indices),
            front_matter_limit=front_matter_limit
        )

        # ── 11. Author Caps Check (JSD_AUTHOR_CAPS) ──
        self._check_author_caps(dom, issues)

        return issues

    def _find_front_matter_boundary(self, dom: DocumentDOM) -> tuple:
        """
        Determines the boundary between Front Matter and the Main Body.
        Returns (front_matter_limit_idx, first_body_heading_idx).
        """
        first_heading_idx = len(dom.raw_paragraphs)
        front_matter_limit = len(dom.raw_paragraphs)

        for i, p in enumerate(dom.raw_paragraphs):
            t_low = p.text.strip().lower()
            s_low = (p.style_name or "").lower()
            is_head = getattr(p, "is_heading", False) or "heading" in s_low

            # Abstract or Executive Summary starts
            if t_low.startswith("abstract") or t_low.startswith("<abs>") or \
               t_low.startswith("executive summary") or t_low.startswith("<es>"):
                if front_matter_limit == len(dom.raw_paragraphs):
                    front_matter_limit = i

            # Skip article title
            if (dom.front_matter and dom.front_matter.title and p.text.strip() == dom.front_matter.title.strip()) or t_low.startswith("<at>") or "title" in s_low:
                continue

            # First body heading (e.g. Introduction, Background, Level A)
            if is_head and i > 0 and not t_low.startswith("abstract") and not t_low.startswith("executive summary"):
                if first_heading_idx == len(dom.raw_paragraphs):
                    first_heading_idx = i
                if front_matter_limit == len(dom.raw_paragraphs):
                    front_matter_limit = i

        if front_matter_limit == len(dom.raw_paragraphs):
            front_matter_limit = min(8, len(dom.raw_paragraphs))

        return front_matter_limit, first_heading_idx

    def _check_article_type(self, dom: DocumentDOM, issues: List[Issue]) -> None:
        """
        Validates or tags <AType> at the very beginning of the front matter.
        """
        first_para_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text.strip()), -1)
        if first_para_idx == -1:
            return

        first_p = dom.raw_paragraphs[first_para_idx]
        first_text = first_p.text.strip()
        first_lower = first_text.lower()

        # If already tagged with <AType>
        if first_text.startswith("<AType>"):
            return

        # Exclude captions, headers, footers, submission metadata
        if any(first_lower.startswith(pref) for pref in ["submission to", "via email", "figure", "table", "source:"]):
            return
        if first_p.style_name and "caption" in first_p.style_name.lower():
            return

        # If the first paragraph is the article title itself, article type is absent (do not invent content)
        if (dom.front_matter.title and first_text == dom.front_matter.title.strip()) or \
           (first_p.style_name and "title" in first_p.style_name.lower()):
            return

        word_count = len(first_text.split())
        known_types = [
            "research article", "review article", "review", "editorial",
            "case study", "case report", "original article", "book review",
            "brief report", "short communication", "perspective", "opinion", "commentary"
        ]
        is_known = any(kt in first_lower for kt in known_types)

        if is_known and word_count <= 6:
            issues.append(Issue(
                rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                category="Structure",
                severity="Warning",
                message="Missing JSD Article Type tag (<AType>).",
                original=first_text,
                corrected=f"<AType>{first_text}",
                context="<AType>",
                para_index=first_para_idx,
                status="Fail",
                rule_explanation=RuleExplanation(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    description="Enforces Article Type tagging.",
                    reason="JSD requires the article type (e.g. Editorial, Book Review, Case Study) to be tagged with <AType>."
                )
            ))
        elif word_count <= 5 and not (dom.front_matter.title and first_text in dom.front_matter.title):
            issues.append(Issue(
                rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                category="Structure",
                severity="Warning",
                message="Missing JSD Article Type tag (<AType>). Cannot auto-infer article type.",
                original=first_text,
                corrected=None,
                context="<AType>",
                para_index=first_para_idx,
                status="Fail",
                rule_explanation=RuleExplanation(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    description="Enforces Article Type tagging.",
                    reason="JSD requires the article type to be explicitly tagged with <AType>."
                )
            ))

    def _check_article_title(self, dom: DocumentDOM, issues: List[Issue], front_matter_limit: int) -> None:
        """
        Validates or tags <AT> on the article title.
        """
        title_text = (dom.front_matter.title or "").strip()
        title_idx = -1

        if title_text:
            title_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if title_text in p.text.strip()), -1)
        else:
            for i in range(min(front_matter_limit, len(dom.raw_paragraphs))):
                p = dom.raw_paragraphs[i]
                s_low = (p.style_name or "").lower()
                if "title" in s_low and p.text.strip():
                    title_text = p.text.strip()
                    title_idx = i
                    break

        if title_idx != -1 and title_text:
            clean_text = dom.raw_paragraphs[title_idx].text.strip()
            if not clean_text.startswith("<AT>"):
                issues.append(Issue(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    category="Structure",
                    severity="Warning",
                    message="Missing JSD Article Title tag (<AT>).",
                    original=clean_text,
                    corrected=f"<AT>{clean_text}",
                    context="<AT>",
                    para_index=title_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        description="Enforces Article Title tagging.",
                        reason="JSD Manual Tagging List requires the article title to be tagged with <AT>."
                    )
                ))

    def _check_authors(self, dom: DocumentDOM, issues: List[Issue], front_matter_limit: int) -> None:
        """
        Validates or tags <Auth> on author lines in the front matter.
        """
        for idx in range(min(front_matter_limit, len(dom.raw_paragraphs))):
            p = dom.raw_paragraphs[idx]
            text_strip = p.text.strip()
            if not text_strip:
                continue

            # Skip title, captions, or cover text
            if text_strip.startswith("<AT>") or text_strip.startswith("<AType>"):
                continue
            if dom.front_matter.title and (text_strip == dom.front_matter.title or text_strip in dom.front_matter.title):
                continue
            if any(text_strip.lower().startswith(pref) for pref in ["submission to", "via email"]):
                continue

            clean_text_check = re.sub(r'</?[a-zA-Z]+>', '', text_strip).strip()
            # Standalone author labels (e.g. "Authors:", "Author:", "Authors") must never be tagged as author names
            if re.match(r'^authors?\s*:?$', clean_text_check, flags=re.IGNORECASE):
                continue

            is_author_para = False
            if dom.front_matter.authors and any(auth.lower() in text_strip.lower() for auth in dom.front_matter.authors):
                is_author_para = True
            elif p.style_name and any(s in p.style_name.lower() for s in ["author", "byline"]):
                is_author_para = True
            elif re.match(r'^authors?:\s*(.+)$', text_strip, flags=re.IGNORECASE):
                is_author_para = True

            if is_author_para:
                if not text_strip.startswith("<Auth>"):
                    clean_line = re.sub(r'^authors?:\s*', '', text_strip, flags=re.IGNORECASE).strip()
                    if clean_line:
                        issues.append(Issue(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Authors tag (<Auth>).",
                            original=text_strip,
                            corrected=f"<Auth>{clean_line}",
                            context="<Auth>",
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                                description="Enforces Authors tagging.",
                                reason="JSD requires author names to be tagged with <Auth>."
                            )
                        ))

    def _check_affiliations(self, dom: DocumentDOM, issues: List[Issue], front_matter_limit: int) -> None:
        """
        Validates or tags <Affl> on affiliations in the front matter.
        """
        for idx in range(min(front_matter_limit, len(dom.raw_paragraphs))):
            p = dom.raw_paragraphs[idx]
            text_strip = p.text.strip()
            if not text_strip:
                continue
            if text_strip.startswith("<AT>") or text_strip.startswith("<AType>") or text_strip.startswith("<Auth>"):
                continue
            # If the paragraph contains an author name or is a corresponding author line, it is tagged as <Auth>/<Corresp>, not <Affl>
            if dom.front_matter.authors and any(auth.lower() in text_strip.lower() for auth in dom.front_matter.authors):
                continue
            if "corresponding author" in text_strip.lower() or "correspondence" in text_strip.lower():
                continue

            clean_text_check = re.sub(r'</?[a-zA-Z]+>', '', text_strip).strip()
            # Skip if paragraph is an acknowledgement, funding, or grant statement following an acknowledgement heading
            is_ack_or_funding = (
                any(dom.raw_paragraphs[k].text.strip().lower().startswith("acknowledgement") or "<ack>" in dom.raw_paragraphs[k].text.lower() for k in range(max(0, idx - 2), idx)) or
                any(fk in clean_text_check.lower() for fk in ["funding from", "supported by", "grant number", "financial support", "made possible with funding", "this research was funded", "funded by"]) or
                len(clean_text_check.split()) >= 35 or
                (hasattr(dom, "back_matter") and dom.back_matter.acknowledgements and clean_text_check in dom.back_matter.acknowledgements)
            )
            if is_ack_or_funding:
                continue

            is_affl_para = False
            if dom.front_matter.affiliations and any(aff.lower() in text_strip.lower() for aff in dom.front_matter.affiliations):
                is_affl_para = True
            elif p.style_name and "affiliation" in p.style_name.lower():
                is_affl_para = True
            elif re.match(r'^affiliations?:\s*', text_strip, flags=re.IGNORECASE):
                is_affl_para = True
            elif any(inst in text_strip for inst in ["Department of", "Faculty of", "School of", "University", "Hospital", "Institute"]) and \
                 not ("corresponding" in text_strip.lower() or "correspondence" in text_strip.lower()):
                # Exclude author names
                if not (dom.front_matter.authors and any(auth.lower() in text_strip.lower() for auth in dom.front_matter.authors)):
                    is_affl_para = True

            if is_affl_para:
                if not text_strip.startswith("<Affl>"):
                    clean_line = re.sub(r'^affiliations?:\s*', '', text_strip, flags=re.IGNORECASE).strip()
                    issues.append(Issue(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Affiliation tag (<Affl>).",
                        original=text_strip,
                        corrected=f"<Affl>{clean_line}",
                        context="<Affl>",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            description="Enforces Affiliation tagging.",
                            reason="JSD requires author affiliations to be tagged with <Affl>."
                        )
                    ))

    def _check_correspondence(self, dom: DocumentDOM, issues: List[Issue], front_matter_limit: int) -> None:
        """
        Validates or tags <Corresp> on corresponding author details in the front matter.
        """
        for idx in range(min(front_matter_limit, len(dom.raw_paragraphs))):
            p = dom.raw_paragraphs[idx]
            text_strip = p.text.strip()
            if not text_strip:
                continue

            is_corresp = False
            lower = text_strip.lower()
            if "corresponding author" in lower or "correspondence to" in lower or "correspondence:" in lower or lower.startswith("corresp:"):
                is_corresp = True
            elif dom.front_matter.corresponding_author:
                corr_data = dom.front_matter.corresponding_author
                if any(v and v.lower() in lower for v in corr_data.values()):
                    is_corresp = True

            if is_corresp:
                if not text_strip.startswith("<Corresp>"):
                    issues.append(Issue(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Corresponding Author tag (<Corresp>).",
                        original=text_strip,
                        corrected=f"<Corresp>{text_strip}",
                        context="<Corresp>",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            description="Enforces Corresponding Author tagging.",
                            reason="JSD requires corresponding author details to be tagged with <Corresp>."
                        )
                    ))

    def _check_executive_summary(
        self, dom: DocumentDOM, issues: List[Issue], front_matter_limit: int, first_heading_idx: int
    ) -> set:
        """
        Validates <ES> and </ES> boundaries if an Executive Summary is present.
        OPTIONAL: Does NOT require executive summary if absent.
        Returns set of paragraph indices occupied by Executive Summary.
        """
        es_paras: List[int] = []
        for idx, p in enumerate(dom.raw_paragraphs):
            text_strip = p.text.strip()
            style_low = (p.style_name or "").lower()
            if not text_strip:
                continue

            if text_strip.lower().startswith("executive summary") or \
               "executive summary" in style_low or \
               text_strip.startswith("<ES>"):
                es_paras.append(idx)
                # Check consecutive paragraphs until next section or Level A
                for next_idx in range(idx + 1, len(dom.raw_paragraphs)):
                    next_p = dom.raw_paragraphs[next_idx]
                    next_text = next_p.text.strip()
                    if not next_text:
                        continue
                    if getattr(next_p, "is_heading", False) or "heading" in (next_p.style_name or "").lower() or next_text.startswith("<Level"):
                        break
                    if "</ES>" in next_text:
                        es_paras.append(next_idx)
                        break
                    if next_text.lower() in ["introduction", "background"]:
                        break
                    if "executive summary" in (next_p.style_name or "").lower():
                        es_paras.append(next_idx)
                    else:
                        # If normal paragraph following header before any other section
                        es_paras.append(next_idx)
                        break
                break

        if not es_paras:
            return set()

        first_idx = es_paras[0]
        last_idx = es_paras[-1]
        first_p = dom.raw_paragraphs[first_idx]
        last_p = dom.raw_paragraphs[last_idx]
        first_text = first_p.text.strip()
        last_text = last_p.text.strip()

        if first_idx == last_idx:
            # Single paragraph executive summary
            needs_es_start = not first_text.startswith("<ES>")
            needs_es_end = not first_text.endswith("</ES>")
            if needs_es_start or needs_es_end:
                corrected_text = first_text
                if needs_es_start:
                    corrected_text = f"<ES>{corrected_text}"
                if needs_es_end:
                    corrected_text = f"{corrected_text}</ES>"
                issues.append(Issue(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    category="Structure",
                    severity="Warning",
                    message="Missing JSD Executive Summary boundary tag(s) (<ES>...</ES>).",
                    original=first_text,
                    corrected=corrected_text,
                    context="<ES>",
                    para_index=first_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        description="Enforces Executive Summary boundary tags.",
                        reason="JSD requires executive summary boundaries to begin with <ES> and end with </ES>."
                    )
                ))
        else:
            # Multi-paragraph executive summary
            if not first_text.startswith("<ES>"):
                issues.append(Issue(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    category="Structure",
                    severity="Warning",
                    message="Missing JSD Executive Summary opening tag (<ES>).",
                    original=first_text,
                    corrected=f"<ES>{first_text}",
                    context="<ES>",
                    para_index=first_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        description="Enforces Executive Summary opening tag.",
                        reason="JSD requires executive summary to begin with <ES>."
                    )
                ))
            if not last_text.endswith("</ES>"):
                issues.append(Issue(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    category="Structure",
                    severity="Warning",
                    message="Missing JSD Executive Summary closing tag (</ES>).",
                    original=last_text,
                    corrected=f"{last_text}</ES>",
                    context="</ES>",
                    para_index=last_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        description="Enforces Executive Summary closing tag.",
                        reason="JSD requires executive summary to end with </ES>."
                    )
                ))

        return set(es_paras)

    def _check_abstract(
        self, dom: DocumentDOM, issues: List[Issue], front_matter_limit: int, first_heading_idx: int
    ) -> set:
        """
        Validates <Abs> and </Abs> boundaries for the Abstract.
        Returns set of paragraph indices occupied by the Abstract.
        """
        abs_paras: List[int] = []
        for idx, p in enumerate(dom.raw_paragraphs):
            text_strip = p.text.strip()
            style_low = (p.style_name or "").lower()
            if not text_strip:
                continue

            if text_strip.lower() in ("abstract", "abstract:"):
                # If it's a standalone "Abstract" heading, the actual abstract body starts on the next paragraph
                for next_idx in range(idx + 1, len(dom.raw_paragraphs)):
                    next_p = dom.raw_paragraphs[next_idx]
                    next_text = next_p.text.strip()
                    if not next_text:
                        continue
                    if getattr(next_p, "is_heading", False) or next_text.lower().startswith("keywords"):
                        break
                    abs_paras.append(next_idx)
                    break
                break

            if (dom.front_matter.abstract and dom.front_matter.abstract in text_strip) or \
               "abstract" in style_low or \
               text_strip.lower().startswith("abstract") or \
               text_strip.startswith("<Abs>"):
                abs_paras.append(idx)
                for next_idx in range(idx + 1, len(dom.raw_paragraphs)):
                    next_p = dom.raw_paragraphs[next_idx]
                    next_text = next_p.text.strip()
                    if not next_text:
                        continue
                    if getattr(next_p, "is_heading", False) or "heading" in (next_p.style_name or "").lower() or \
                       next_text.startswith("<Level") or next_text.lower().startswith("keywords"):
                        break
                    if "</Abs>" in next_text:
                        abs_paras.append(next_idx)
                        break
                    if "abstract" in (next_p.style_name or "").lower():
                        abs_paras.append(next_idx)
                    else:
                        break
                break

        if not abs_paras:
            return set()

        first_idx = abs_paras[0]
        last_idx = abs_paras[-1]
        first_p = dom.raw_paragraphs[first_idx]
        last_p = dom.raw_paragraphs[last_idx]
        first_text = first_p.text.strip()
        last_text = last_p.text.strip()

        if first_idx == last_idx:
            needs_abs_start = not first_text.startswith("<Abs>")
            needs_abs_end = not first_text.endswith("</Abs>")
            if needs_abs_start or needs_abs_end:
                corrected_text = first_text
                if needs_abs_start:
                    corrected_text = f"<Abs>{corrected_text}"
                if needs_abs_end:
                    corrected_text = f"{corrected_text}</Abs>"
                issues.append(Issue(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    category="Structure",
                    severity="Warning",
                    message="Missing JSD Abstract enclosing tags (<Abs>...</Abs>).",
                    original=first_text,
                    corrected=corrected_text,
                    context="<Abs>",
                    para_index=first_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        description="Enforces Abstract enclosing tags.",
                        reason="JSD requires abstract to begin with <Abs> and conclude with </Abs>."
                    )
                ))
        else:
            if not first_text.startswith("<Abs>"):
                issues.append(Issue(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    category="Structure",
                    severity="Warning",
                    message="Missing JSD Abstract opening tag (<Abs>).",
                    original=first_text,
                    corrected=f"<Abs>{first_text}",
                    context="<Abs>",
                    para_index=first_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        description="Enforces Abstract opening tag.",
                        reason="JSD requires abstract to begin with <Abs>."
                    )
                ))
            if not last_text.endswith("</Abs>"):
                issues.append(Issue(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    category="Structure",
                    severity="Warning",
                    message="Missing JSD Abstract closing tag (</Abs>).",
                    original=last_text,
                    corrected=f"{last_text}</Abs>",
                    context="</Abs>",
                    para_index=last_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        description="Enforces Abstract closing tag.",
                        reason="JSD requires abstract to conclude with </Abs>."
                    )
                ))

        return set(abs_paras)

    def _check_epigraph(
        self, dom: DocumentDOM, issues: List[Issue], front_matter_limit: int, first_heading_idx: int
    ) -> set:
        """
        Validates <Epigraph> boundaries for an introductory quotation at the beginning of the main body.
        OPTIONAL: Does NOT require an epigraph if absent.
        Distinguishes an introductory quotation at body start from an ordinary block quote elsewhere.
        Boundary convention: <Epigraph> (begins) and <Epigraph> or </Epigraph> (ends).
        Returns set of paragraph indices identified as an Epigraph.
        """
        epigraph_candidates: List[int] = []

        # Search strictly after front matter up to first_heading_idx + 2
        search_start = max(0, front_matter_limit)
        search_end = min(len(dom.raw_paragraphs), max(search_start, first_heading_idx + 2))

        for idx in range(search_start, search_end):
            p = dom.raw_paragraphs[idx]
            text_strip = p.text.strip()
            style_low = (p.style_name or "").lower()
            if not text_strip:
                continue

            # Skip front matter, title, abstract, or headings
            if (
                text_strip.startswith("<AT>")
                or text_strip.startswith("<Abs>")
                or getattr(p, "is_heading", False)
                or getattr(p, "source", "") == "front_matter"
                or (dom.front_matter and dom.front_matter.title and text_strip == dom.front_matter.title.strip())
            ):
                continue

            is_epigraph = False
            # Explicit epigraph style or tag
            if "epigraph" in style_low or text_strip.startswith("<Epigraph>"):
                is_epigraph = True
            # Quote style located at the beginning of the main body
            elif "quote" in style_low and idx <= first_heading_idx + 1:
                is_epigraph = True
            # Quotation text with attribution (e.g. starting with quotes or ending with attribution "— Author")
            elif (re.match(r'^["“\'‘]', text_strip) or re.search(r'[\u2014\u2013]\s*[A-Z][a-z]+', text_strip) or re.search(r'--\s*[A-Z][a-z]+', text_strip)) and \
                 idx <= first_heading_idx + 1 and not getattr(p, "is_heading", False):
                is_epigraph = True

            if is_epigraph:
                epigraph_candidates.append(idx)
                # An epigraph at body start is typically 1 paragraph (or quote + attribution)
                break

        if not epigraph_candidates:
            return set()

        epi_idx = epigraph_candidates[0]
        p = dom.raw_paragraphs[epi_idx]
        text_strip = p.text.strip()

        # Check boundary tags: begins with <Epigraph>, ends with <Epigraph> or </Epigraph>
        has_start = text_strip.startswith("<Epigraph>")
        has_end = text_strip.endswith("</Epigraph>") or (text_strip.endswith("<Epigraph>") and text_strip.count("<Epigraph>") >= 2)

        if not has_start or not has_end:
            clean_text = re.sub(r'^<Epigraph>\s*', '', text_strip)
            clean_text = re.sub(r'\s*</?Epigraph>$', '', clean_text).strip()
            # JSD Manual Tagging List convention: <Epigraph>Begins ... <Epigraph>Ends
            corrected = f"<Epigraph>{clean_text}<Epigraph>"
            issues.append(Issue(
                rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                category="Structure",
                severity="Warning",
                message="Missing JSD Epigraph boundary tag(s) (<Epigraph>).",
                original=text_strip,
                corrected=corrected,
                context="<Epigraph>",
                para_index=epi_idx,
                status="Fail",
                rule_explanation=RuleExplanation(
                    rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                    description="Enforces Epigraph boundary tags.",
                    reason="JSD requires introductory quotations at the beginning of the main body to be tagged with <Epigraph> boundaries."
                )
            ))

        return set(epigraph_candidates)

    def _check_block_quotes(
        self, dom: DocumentDOM, profile: Dict[str, Any], issues: List[Issue], exclude_indices: set
    ) -> None:
        """
        Validates <BQ> and </BQ> boundaries for ordinary block quotations in body text.
        Excludes epigraphs and front matter.
        """
        threshold = profile.get("block_quote_threshold_words", 45)

        for idx, p in enumerate(dom.raw_paragraphs):
            if idx in exclude_indices:
                continue

            text_strip = p.text.strip()
            style_low = (p.style_name or "").lower()
            if not text_strip:
                continue

            # Skip headings, captions, list items
            if getattr(p, "is_heading", False) or "heading" in style_low or "caption" in style_low or p.is_list_item:
                continue

            is_block_quote = False
            if text_strip.startswith("<BQ>"):
                is_block_quote = True
            elif "block" in style_low and "quote" in style_low:
                is_block_quote = True
            elif "quote" in style_low and not "epigraph" in style_low:
                is_block_quote = True
            else:
                # Quotation marks enclosing text >= threshold words
                m = re.match(r'^["“\'‘](.+)["”\'’]$', text_strip)
                if m and len(m.group(1).split()) >= threshold:
                    is_block_quote = True

            if is_block_quote:
                has_start = text_strip.startswith("<BQ>")
                has_end = text_strip.endswith("</BQ>")

                if not has_start or not has_end:
                    clean_quote = re.sub(r'^<BQ>\s*', '', text_strip)
                    clean_quote = re.sub(r'\s*</BQ>$', '', clean_quote).strip()
                    corrected = f"<BQ>{clean_quote}</BQ>"
                    issues.append(Issue(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Block Quotation boundary tag(s) (<BQ>...</BQ>).",
                        original=text_strip,
                        corrected=corrected,
                        context="<BQ>",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            description="Enforces Block Quotation boundary tags.",
                            reason="JSD requires block quotations in body text to begin with <BQ> and end with </BQ>."
                        )
                    ))

    def _check_headings_and_back_matter(
        self, dom: DocumentDOM, issues: List[Issue], exclude_indices: set, front_matter_limit: int
    ) -> None:
        """
        Validates headings (<Level A>, <Level B>, <Level C>) and back matter titles (<Ack>, <Ref>).
        Guards against false positives on ordinary paragraphs, list items, and captions.
        """
        for idx, p in enumerate(dom.raw_paragraphs):
            if idx in exclude_indices:
                continue

            text_strip = p.text.strip()
            style_low = (p.style_name or "").lower()
            if not text_strip:
                continue

            # Guard: List items, captions, and article title must never be tagged as headings
            if (
                p.is_list_item
                or "caption" in style_low
                or text_strip.startswith("<AT>")
                or "title" in style_low
                or (dom.front_matter and dom.front_matter.title and text_strip == dom.front_matter.title.strip())
            ):
                continue

            # If already tagged with <Ack>, <Ref>, <Level A>, <Level B>, or <Level C>
            if text_strip.startswith(("<Ack>", "<Ref>", "<Level A>", "<Level B>", "<Level C>")):
                continue

            clean_head = re.sub(r'^<(?:Level [A-C]|Ack|Ref)>\s*', '', text_strip).strip()
            clean_head_lower = clean_head.lower().rstrip(':')

            # Detect if paragraph is a heading or standalone section title
            is_special_back_matter = clean_head_lower in [
                "references", "reference", "bibliography", "literature cited",
                "acknowledgements", "acknowledgement", "acknowledgments", "acknowledgment"
            ]

            if idx < front_matter_limit and not is_special_back_matter:
                continue

            is_head = getattr(p, "is_heading", False) or "heading" in style_low or is_special_back_matter
            if not is_head:
                continue

            # ── Special Back Matter: References (<Ref>) ──
            if clean_head_lower in ["references", "reference", "bibliography", "literature cited"]:
                # Ensure it's the heading itself, not a reference entry
                if not getattr(p, "is_reference", False):
                    if not text_strip.startswith("<Ref>"):
                        issues.append(Issue(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD References tag (<Ref>).",
                            original=text_strip,
                            corrected=f"<Ref>{clean_head}",
                            context="<Ref>",
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                                description="Enforces References title tagging.",
                                reason="References title must be tagged with <Ref>."
                            )
                        ))
                continue

            # ── Special Back Matter: Acknowledgements (<Ack>) ──
            if clean_head_lower in ["acknowledgements", "acknowledgement", "acknowledgments", "acknowledgment"]:
                if not text_strip.startswith("<Ack>"):
                    issues.append(Issue(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Acknowledgement tag (<Ack>).",
                        original=text_strip,
                        corrected=f"<Ack>{clean_head}",
                        context="<Ack>",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            description="Enforces Acknowledgement tagging.",
                            reason="Acknowledgements title must be tagged with <Ack>."
                        )
                    ))
                continue

            # ── Heading Levels (<Level A>, <Level B>, <Level C>) ──
            h_level = getattr(p, "heading_level", None)
            if h_level is None:
                if "heading 1" in style_low:
                    h_level = 1
                elif "heading 2" in style_low:
                    h_level = 2
                elif "heading 3" in style_low:
                    h_level = 3
                elif getattr(p, "is_heading", False):
                    h_level = 1

            if h_level == 1:
                if not text_strip.startswith("<Level A>"):
                    issues.append(Issue(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD First Level Head tag (<Level A>).",
                        original=text_strip,
                        corrected=f"<Level A>{clean_head.upper()}",
                        context="<Level A>",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            description="Enforces Level A tagging.",
                            reason="First Level Heads must be tagged with <Level A> and set in ALL CAPS."
                        )
                    ))
            elif h_level == 2:
                if not text_strip.startswith("<Level B>"):
                    issues.append(Issue(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Second Level Head tag (<Level B>).",
                        original=text_strip,
                        corrected=f"<Level B>{clean_head}",
                        context="<Level B>",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            description="Enforces Level B tagging.",
                            reason="Second Level Heads must be tagged with <Level B>."
                        )
                    ))
            elif h_level == 3:
                if not text_strip.startswith("<Level C>"):
                    issues.append(Issue(
                        rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Third Level Head tag (<Level C>).",
                        original=text_strip,
                        corrected=f"<Level C>{clean_head}",
                        context="<Level C>",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id=RULE_ID_JSD_STRUCTURE_TAG,
                            description="Enforces Level C tagging.",
                            reason="Third Level Heads must be tagged with <Level C>."
                        )
                    ))

    def _check_author_caps(self, dom: DocumentDOM, issues: List[Issue]) -> None:
        """
        Validates that author names in front matter are set in ALL CAPS as required by JSD style.
        """
        if dom.front_matter.authors:
            for author in dom.front_matter.authors:
                clean_auth = re.sub(r'</?[a-zA-Z\s]+>', '', author).strip()
                if clean_auth and not re.match(r'^authors?\s*:?$', clean_auth, flags=re.IGNORECASE) and not clean_auth.isupper():
                    para_idx = -1
                    orig_text = ""
                    for idx, p in enumerate(dom.raw_paragraphs):
                        if clean_auth in p.text or author in p.text:
                            para_idx = idx
                            orig_text = p.text
                            break
                    issues.append(Issue(
                        rule_id="JSD_AUTHOR_CAPS",
                        category="Structure",
                        severity="Warning",
                        message=f"JSD style requires author names to be set in ALL CAPS: '{clean_auth}'.",
                        original=orig_text or author,
                        corrected=orig_text.replace(clean_auth, clean_auth.upper()) if orig_text else author.upper(),
                        para_index=para_idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="JSD_AUTHOR_CAPS",
                            description="Checks author name capitalization.",
                            reason="JSD requires author names to be set in capital letters."
                        )
                    ))
