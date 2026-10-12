import re
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM, Paragraph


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
    <AType>   Article Type
    <AT>      Article Title
    <Auth>    Authors
    <Affl>    Affiliations
    <Corresp> Corresponding Author
    <ES>      Executive Summary Begins / </ES> Ends
    <Abs>     Abstract Begins / </Abs> Ends
    <Level A> First Level Head
    <Level B> Second Level Head
    <Level C> Third Level Head
    <BQ>      Block Quote Begins / </BQ> Ends
    <Ack>     Acknowledgement Title
    <Ref>     References Title
    """

    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        is_jsd = (
            profile.get("publisher") == "JSD Journal" or
            profile.get("tagging_standard") == "JSD_MANUAL_TAGGING_LIST"
        )
        if not is_jsd:
            return issues

        # ── 0. Article Type Tag (<AType>) ──
        # Check first non-empty paragraph for article type or title
        first_para_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text.strip()), -1)
        if first_para_idx != -1:
            first_p = dom.raw_paragraphs[first_para_idx]
            first_text = first_p.text.strip()
            first_lower = first_text.lower()
            
            # Exclude submission lines or figure/table captions
            if not any(first_lower.startswith(pref) for pref in ["submission to", "via email", "figure", "table", "source"]):
                word_count = len(first_text.split())
                if not first_text.startswith("<AType>"):
                    known_types = ["research article", "review", "editorial", "case study", "original article", "book review"]
                    is_known = any(kt in first_lower for kt in known_types)
                    if is_known and word_count <= 5:
                        issues.append(Issue(
                            rule_id="TAG_ARTICLE_TYPE",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Article Type tag (<AType>).",
                            original=first_text,
                            corrected=f"<AType>{first_text}",
                            para_index=first_para_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_ARTICLE_TYPE",
                                description="Enforces Article Type tagging.",
                                reason="JSD requires the article type (e.g. Research Article) to be tagged with <AType>."
                            )
                        ))
                    elif word_count <= 5 and not (dom.front_matter.title and first_text in dom.front_matter.title):
                        issues.append(Issue(
                            rule_id="TAG_ARTICLE_TYPE",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Article Type tag (<AType>). Cannot auto-infer article type.",
                            original=first_text,
                            corrected=None,
                            para_index=first_para_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_ARTICLE_TYPE",
                                description="Enforces Article Type tagging.",
                                reason="JSD requires the article type to be explicitly tagged with <AType>."
                            )
                        ))

        # ── 1. Article Title Tag (<AT>) ──
        title_text = (dom.front_matter.title or "").strip()
        if not title_text:
            # Fallback to paragraph with style Title
            title_p = next((p for p in dom.raw_paragraphs if p.style_name and "title" in p.style_name.lower()), None)
            if title_p:
                title_text = title_p.text.strip()
                
        if title_text:
            title_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if title_text in p.text), -1)
            if not title_text.startswith("<AT>"):
                issues.append(Issue(
                    rule_id="TAG_ARTICLE_TITLE",
                    category="Structure",
                    severity="Warning",
                    message="Missing JSD Article Title tag (<AT>).",
                    original=title_text,
                    corrected=f"<AT>{title_text}",
                    para_index=title_idx,
                    status="Fail",
                    rule_explanation=RuleExplanation(
                        rule_id="TAG_ARTICLE_TITLE",
                        description="Enforces Article Title tagging.",
                        reason="JSD Manual Tagging List requires the article title to be tagged with <AT>."
                    )
                ))

        # ── 2. Authors Tag (<Auth>), Affiliations Tag (<Affl>), Corresp (<Corresp>) ──
        # These belong exclusively in the Front Matter (before the Abstract and Body)
        # Find where abstract or body starts
        abs_or_body_idx = len(dom.raw_paragraphs)
        for i, p in enumerate(dom.raw_paragraphs):
            t_low = p.text.strip().lower()
            s_low = (p.style_name or "").lower()
            if t_low.startswith("abstract") or t_low.startswith("<abs>") or ((p.is_heading or "heading" in s_low) and i > 5):
                abs_or_body_idx = i
                break

        for idx in range(min(abs_or_body_idx, len(dom.raw_paragraphs))):
            p = dom.raw_paragraphs[idx]
            text_strip = p.text.strip()
            if not text_strip:
                continue

            # Skip article title, submission cover lines, and acknowledgements
            clean_lower = text_strip.lower()
            if any(clean_lower.startswith(pref) for pref in ["submission to", "via email", "acknowledgement"]):
                continue
            if dom.back_matter.acknowledgements and (text_strip in dom.back_matter.acknowledgements or dom.back_matter.acknowledgements in text_strip):
                continue
            if dom.front_matter.title and (text_strip == dom.front_matter.title or text_strip in dom.front_matter.title):
                continue

            # Authors line detection
            if dom.front_matter.authors and any(auth.lower() in text_strip.lower() for auth in dom.front_matter.authors):
                if not text_strip.startswith("<Auth>"):
                    clean_line = re.sub(r'^authors?:\s*', '', text_strip, flags=re.IGNORECASE)
                    issues.append(Issue(
                        rule_id="TAG_AUTHORS",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Authors tag (<Auth>).",
                        original=text_strip,
                        corrected=f"<Auth>{clean_line}",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_AUTHORS",
                            description="Enforces Authors tagging.",
                            reason="JSD requires author names to be tagged with <Auth>."
                        )
                    ))

            # Affiliations line detection (standalone affiliation paragraph, not author line)
            elif dom.front_matter.affiliations and any(aff.lower() in text_strip.lower() for aff in dom.front_matter.affiliations):
                if not text_strip.startswith("<Affl>"):
                    issues.append(Issue(
                        rule_id="TAG_AFFILIATIONS",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Affiliation tag (<Affl>).",
                        original=text_strip,
                        corrected=f"<Affl>{text_strip}",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_AFFILIATIONS",
                            description="Enforces Affiliation tagging.",
                            reason="JSD requires author affiliations to be tagged with <Affl>."
                        )
                    ))

            # ── 3. Corresponding Author Tag (<Corresp>) ──
            if "corresponding author" in text_strip.lower() or "correspondence" in text_strip.lower():
                if not text_strip.startswith("<Corresp>"):
                    issues.append(Issue(
                        rule_id="TAG_CORRESPONDENCE",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Corresponding Author tag (<Corresp>).",
                        original=text_strip,
                        corrected=f"<Corresp>{text_strip}",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_CORRESPONDENCE",
                            description="Enforces Corresponding Author tagging.",
                            reason="JSD requires corresponding author details to be tagged with <Corresp>."
                        )
                    ))

        # ── 4. Abstract Tag (<Abs> ... </Abs>) & Headings Tagging (<Level A-C>, <Ref>, <Ack>) ──
        for idx, p in enumerate(dom.raw_paragraphs):
            text_strip = p.text.strip()
            if not text_strip:
                continue

            if dom.front_matter.abstract and dom.front_matter.abstract in text_strip:
                clean_abs = text_strip
                needs_abs_start = not clean_abs.startswith("<Abs>")
                needs_abs_end = not clean_abs.endswith("</Abs>")
                if needs_abs_start or needs_abs_end:
                    corrected_abs = clean_abs
                    if needs_abs_start:
                        corrected_abs = f"<Abs>{corrected_abs}"
                    if needs_abs_end:
                        corrected_abs = f"{corrected_abs}</Abs>"
                    issues.append(Issue(
                        rule_id="TAG_ABSTRACT",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Abstract enclosing tags (<Abs>...</Abs>).",
                        original=text_strip,
                        corrected=corrected_abs,
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_ABSTRACT",
                            description="Enforces Abstract enclosing tags.",
                            reason="JSD requires abstract to begin with <Abs> and conclude with </Abs>."
                        )
                    ))

            # Check for special title headings that have their own tags anywhere in the document
            clean_text_lower = text_strip.lower().rstrip(':')
            if clean_text_lower in ["acknowledgements", "acknowledgement"]:
                if not text_strip.startswith("<Ack>"):
                    issues.append(Issue(
                        rule_id="TAG_ACKNOWLEDGEMENT",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Acknowledgement tag (<Ack>).",
                        original=text_strip,
                        corrected=f"<Ack>{text_strip}",
                        para_index=idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_ACKNOWLEDGEMENT",
                            description="Enforces Acknowledgement tagging.",
                            reason="Acknowledgements title must be tagged with <Ack>."
                        )
                    ))
                continue

            # ── 5. Headings Tagging (<Level A>, <Level B>, <Level C>) ──
            # Skip front matter paragraphs from heading tagging
            if idx < abs_or_body_idx:
                continue

            style_low = (p.style_name or "").lower()
            is_head = getattr(p, "is_heading", False) or "heading" in style_low
            if is_head:
                clean_head = re.sub(r'^<Level [A-C]>\s*', '', text_strip).strip()
                h_level = getattr(p, "heading_level", None)
                if h_level is None:
                    if "heading 1" in style_low:
                        h_level = 1
                    elif "heading 2" in style_low:
                        h_level = 2
                    elif "heading 3" in style_low:
                        h_level = 3
                    else:
                        h_level = 1
                
                # Check for special title headings that have their own tags
                if clean_head.lower() in ["references", "reference"]:
                    if not text_strip.startswith("<Ref>"):
                        issues.append(Issue(
                            rule_id="TAG_REFERENCES_HEADER",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD References tag (<Ref>).",
                            original=text_strip,
                            corrected=f"<Ref>{clean_head}",
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_REFERENCES_HEADER",
                                description="Enforces References title tagging.",
                                reason="References title must be tagged with <Ref>."
                            )
                        ))
                    continue
                elif clean_head.lower() in ["acknowledgements", "acknowledgement", "acknowledgement:"]:
                    if not text_strip.startswith("<Ack>"):
                        issues.append(Issue(
                            rule_id="TAG_ACKNOWLEDGEMENT",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Acknowledgement tag (<Ack>).",
                            original=text_strip,
                            corrected=f"<Ack>{clean_head}",
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_ACKNOWLEDGEMENT",
                                description="Enforces Acknowledgement tagging.",
                                reason="Acknowledgements title must be tagged with <Ack>."
                            )
                        ))
                    continue

                if h_level == 1:
                    if not text_strip.startswith("<Level A>"):
                        issues.append(Issue(
                            rule_id="TAG_LEVEL_A",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD First Level Head tag (<Level A>).",
                            original=text_strip,
                            corrected=f"<Level A>{clean_head.upper()}",
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_LEVEL_A",
                                description="Enforces Level A tagging.",
                                reason="First Level Heads must be tagged with <Level A> and set in ALL CAPS."
                            )
                        ))
                elif h_level == 2:
                    if not text_strip.startswith("<Level B>"):
                        issues.append(Issue(
                            rule_id="TAG_LEVEL_B",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Second Level Head tag (<Level B>).",
                            original=text_strip,
                            corrected=f"<Level B>{clean_head}",
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_LEVEL_B",
                                description="Enforces Level B tagging.",
                                reason="Second Level Heads must be tagged with <Level B>."
                            )
                        ))
                elif h_level == 3:
                    if not text_strip.startswith("<Level C>"):
                        issues.append(Issue(
                            rule_id="TAG_LEVEL_C",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Third Level Head tag (<Level C>).",
                            original=text_strip,
                            corrected=f"<Level C>{clean_head}",
                            para_index=idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_LEVEL_C",
                                description="Enforces Level C tagging.",
                                reason="Third Level Heads must be tagged with <Level C>."
                            )
                        ))

        # Check author names detected in front matter
        if dom.front_matter.authors:
            for author in dom.front_matter.authors:
                clean_auth = re.sub(r'</?[a-zA-Z]+>', '', author).strip()
                if clean_auth and not clean_auth.isupper():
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
                        para_index=para_idx if para_idx != -1 else None,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="JSD_AUTHOR_CAPS",
                            description="Checks author name capitalization.",
                            reason="JSD requires author names to be set in capital letters."
                        )
                    ))

        return issues
