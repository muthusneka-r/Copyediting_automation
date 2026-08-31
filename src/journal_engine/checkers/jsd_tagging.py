import re
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM, Paragraph


def is_title_case(s: str) -> bool:
    # Basic title case check: ignore small prepositions/conjunctions/articles
    words = s.split()
    if not words:
        return True
    small_words = {"a", "an", "the", "and", "but", "or", "for", "nor", "on", "in", "at", "to", "by", "of", "with"}
    for idx, w in enumerate(words):
        cleaned = re.sub(r'[^a-zA-Z]', '', w)
        if not cleaned:
            continue
        # First word or last word should be capitalized
        if idx == 0 or idx == len(words) - 1:
            if not cleaned[0].isupper():
                return False
        else:
            if cleaned.lower() not in small_words and not cleaned[0].isupper():
                return False
    return True


@CheckerRegistry.register("jsd_tagging")
class JSDTaggingChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        is_jsd = profile.get("publisher") == "JSD Journal"
        if not is_jsd:
            return issues

        # Scan paragraphs to find metadata and structure elements
        for idx, p in enumerate(dom.raw_paragraphs):
            text = p.text.strip()
            if not text:
                continue

            # 1. Article Type
            if idx == 0 or (idx == 1 and not dom.raw_paragraphs[0].text.strip()):
                text_lower = text.lower()
                if "submission" in text_lower or "journal" in text_lower:
                    # Skip intro submission lines
                    continue
                
                # Exclude figure captions, table captions, source lines, references
                if re.match(r'^(figure|table)\s+\d+', text_lower) or text_lower.startswith("source:") or text_lower.startswith("references"):
                    continue
                
                # Exclude normal body paragraphs (heuristic: very long)
                word_count = len(text.split())
                if word_count > 15:
                    continue
                    
                if not text.startswith("<AType>"):
                    # Guess if it is an actual article type
                    known_types = ["research article", "review", "editorial", "case study", "original article", "book review"]
                    is_known = any(kt in text_lower for kt in known_types)
                    
                    if is_known and word_count <= 5:
                        issues.append(Issue(
                            rule_id="TAG_ARTICLE_TYPE",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Article Type tag (<AType>).",
                            original=text,
                            corrected=f"<AType>{text}",
                            para_index=idx,
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_ARTICLE_TYPE",
                                description="Enforces Article Type tagging.",
                                reason="JSD requires the article type (e.g. Research Article) to be tagged with <AType>."
                            )
                        ))
                    else:
                        issues.append(Issue(
                            rule_id="TAG_ARTICLE_TYPE",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Article Type tag (<AType>). Cannot auto-infer article type.",
                            original=text,
                            corrected=None,
                            para_index=idx,
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_ARTICLE_TYPE",
                                description="Enforces Article Type tagging.",
                                reason="JSD requires the article type to be explicitly tagged with <AType>. Please verify and add manually."
                            )
                        ))

            # 2. Article Title (usually styled as Title or Heading 1 at the top)
            if p.style_name == "Title" or (idx < 6 and "heading 1" in p.style_name.lower()):
                if not text.startswith("<AT>"):
                    issues.append(Issue(
                        rule_id="TAG_ARTICLE_TITLE",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Article Title tag (<AT>).",
                        original=text,
                        corrected=f"<AT>{text}",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_ARTICLE_TITLE",
                            description="Enforces Article Title tagging.",
                            reason="JSD requires the article title to be tagged with <AT>."
                        )
                    ))

            # 3. Authors
            if idx in [6, 7, 8, 9, 10] and ("author" in text.lower() or (len(text) < 150 and any(n in text for n in [",", "University", "Association"]))):
                # Avoid matching email or affiliation lines
                if "@" not in text and "email" not in text.lower() and "department" not in text.lower() and "institute" not in text.lower():
                    # Clean prefix "Authors: " if any
                    clean_text = re.sub(r'^authors?:\s*', '', text, flags=re.IGNORECASE)
                    
                    if not text.startswith("<Auth>"):
                        issues.append(Issue(
                            rule_id="TAG_AUTHORS",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD Authors tag (<Auth>).",
                            original=text,
                            corrected=f"<Auth>{clean_text}",
                            para_index=idx,
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_AUTHORS",
                                description="Enforces Authors tagging.",
                                reason="JSD requires author names to be tagged with <Auth>."
                            )
                        ))

            # 4. Affiliations
            if idx in [7, 8, 9, 10, 11] and ("university" in text.lower() or "institute" in text.lower() or "department" in text.lower()) and "corresponding author" not in text.lower():
                # Avoid corresponding author lines which are parsed separately
                if not text.startswith("<Affl>"):
                    issues.append(Issue(
                        rule_id="TAG_AFFILIATIONS",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Affiliation tag (<Affl>).",
                        original=text,
                        corrected=f"<Affl>{text}",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_AFFILIATIONS",
                            description="Enforces Affiliation tagging.",
                            reason="JSD requires author affiliations to be tagged with <Affl>."
                        )
                    ))

            # 5. Corresponding Author
            if "corresponding author" in text.lower() or "correspondence" in text.lower():
                if not text.startswith("<Corresp>"):
                    issues.append(Issue(
                        rule_id="TAG_CORRESPONDENCE",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Corresponding Author tag (<Corresp>).",
                        original=text,
                        corrected=f"<Corresp>{text}",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_CORRESPONDENCE",
                            description="Enforces Corresponding Author tagging.",
                            reason="JSD requires corresponding author details to be tagged with <Corresp>."
                        )
                    ))

            # 6. Abstract
            if "abstract" in p.style_name.lower() or text.lower() == "abstract:":
                if not text.startswith("<Abs>"):
                    issues.append(Issue(
                        rule_id="TAG_ABSTRACT_HEADER",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Abstract tag (<Abs>).",
                        original=text,
                        corrected=f"<Abs>{text}",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_ABSTRACT_HEADER",
                            description="Enforces Abstract tag.",
                            reason="JSD requires abstract block to begin with <Abs>."
                        )
                    ))
            elif idx > 10 and idx < 20 and not text.startswith("<Abs>") and len(text.split()) > 80 and "whole-institution" in text.lower():
                # This is likely the abstract body paragraph
                if not text.endswith("</Abs>"):
                    issues.append(Issue(
                        rule_id="TAG_ABSTRACT_END",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Abstract closing tag (</Abs>).",
                        original=text,
                        corrected=f"{text}</Abs>",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_ABSTRACT_END",
                            description="Enforces Abstract closing tag.",
                            reason="Abstract block must end with </Abs>."
                        )
                    ))

            # 7. Keywords
            if "keyword" in text.lower() and ":" in text:
                if not text.startswith("<KW>"):
                    # Replace keywords prefix if any
                    clean_kw = re.sub(r'^keywords?:\s*', '', text, flags=re.IGNORECASE)
                    issues.append(Issue(
                        rule_id="TAG_KEYWORDS",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Keywords tag (<KW>).",
                        original=text,
                        corrected=f"<KW>{clean_kw}</KW>",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_KEYWORDS",
                            description="Enforces Keywords tagging.",
                            reason="Keywords must be tagged with <KW>...</KW>."
                        )
                    ))

            # 8. Headings Capitalization and Tags
            if "heading 1" in p.style_name.lower():
                # Exclusion for Title and References which are Heading 1 but checked separately
                if idx > 10 and text.lower() not in ["references", "acknowledgements", "acknowledgement"]:
                    clean_head = re.sub(r'^<Level A>\s*', '', text)
                    if not text.startswith("<Level A>"):
                        issues.append(Issue(
                            rule_id="TAG_LEVEL_A",
                            category="Structure",
                            severity="Warning",
                            message="Missing JSD First Level Head tag (<Level A>).",
                            original=text,
                            corrected=f"<Level A>{clean_head.upper()}",
                            para_index=idx,
                            rule_explanation=RuleExplanation(
                                rule_id="TAG_LEVEL_A",
                                description="Enforces Level A tagging and capitalization.",
                                reason="Level A headings must be in ALL CAPS and tagged with <Level A>."
                            )
                        ))
                    elif not clean_head.isupper():
                        issues.append(Issue(
                            rule_id="JSD_LEVEL_A_CAPS",
                            category="Structure",
                            severity="Warning",
                            message="JSD style requires Level A headings to be in ALL CAPS.",
                            original=text,
                            corrected=f"<Level A>{clean_head.upper()}",
                            para_index=idx,
                            rule_explanation=RuleExplanation(
                                rule_id="JSD_LEVEL_A_CAPS",
                                description="Checks Level A heading capitalization.",
                                reason="First Level Heads must be in capital letters."
                            )
                        ))

            elif "heading 2" in p.style_name.lower():
                clean_head = re.sub(r'^<Level B>\s*', '', text)
                if not text.startswith("<Level B>"):
                    issues.append(Issue(
                        rule_id="TAG_LEVEL_B",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Second Level Head tag (<Level B>).",
                        original=text,
                        corrected=f"<Level B>{clean_head}",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_LEVEL_B",
                            description="Enforces Level B tagging.",
                            reason="Level B headings must be tagged with <Level B>."
                        )
                    ))
                elif not is_title_case(clean_head):
                    issues.append(Issue(
                        rule_id="JSD_LEVEL_B_CASE",
                        category="Structure",
                        severity="Warning",
                        message="JSD style requires Level B headings to be in Title Case.",
                        original=text,
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="JSD_LEVEL_B_CASE",
                            description="Checks Level B heading casing.",
                            reason="Second Level Heads must be set in Title Case."
                        )
                    ))

            elif "heading 3" in p.style_name.lower():
                clean_head = re.sub(r'^<Level C>\s*', '', text)
                if not text.startswith("<Level C>"):
                    issues.append(Issue(
                        rule_id="TAG_LEVEL_C",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Third Level Head tag (<Level C>).",
                        original=text,
                        corrected=f"<Level C>{clean_head}",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_LEVEL_C",
                            description="Enforces Level C tagging.",
                            reason="Level C headings must be tagged with <Level C>."
                        )
                    ))

            # 9. Acknowledgement
            if text.lower() in ["acknowledgements", "acknowledgement", "acknowledgement:"]:
                if not text.startswith("<Ack>"):
                    issues.append(Issue(
                        rule_id="TAG_ACKNOWLEDGEMENT",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD Acknowledgement tag (<Ack>).",
                        original=text,
                        corrected=f"<Ack>{text}",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_ACKNOWLEDGEMENT",
                            description="Enforces Acknowledgement tagging.",
                            reason="Acknowledgements title must be tagged with <Ack>."
                        )
                    ))

            # 10. References Heading
            if text.lower() in ["references", "reference"]:
                if not text.startswith("<Ref>"):
                    issues.append(Issue(
                        rule_id="TAG_REFERENCES_HEADER",
                        category="Structure",
                        severity="Warning",
                        message="Missing JSD References tag (<Ref>).",
                        original=text,
                        corrected=f"<Ref>{text}",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TAG_REFERENCES_HEADER",
                            description="Enforces References title tagging.",
                            reason="References title must be tagged with <Ref>."
                        )
                    ))

        # Check ONLY author names detected in front matter
        if dom.front_matter.authors:
            for author in dom.front_matter.authors:
                # Remove tag prefix like <Auth> to get clean name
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
                        rule_explanation=RuleExplanation(
                            rule_id="JSD_AUTHOR_CAPS",
                            description="Checks author name capitalization.",
                            reason="JSD requires author names to be set in capital letters."
                        )
                    ))

        return issues
