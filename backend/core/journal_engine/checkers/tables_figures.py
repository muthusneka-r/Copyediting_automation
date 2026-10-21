import re
from typing import List, Dict, Any, Optional
from collections import defaultdict
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


class CaptionItem:
    def __init__(self, num_str: str, idx: int, g_idx: int, text: str, sep: str = "", body: str = ""):
        self.num_str = num_str
        self.idx = idx
        self.g_idx = g_idx
        self.text = text
        self.sep = sep
        self.body = body

    def __iter__(self):
        return iter((self.num_str, self.idx, self.g_idx, self.text))


def is_caption_complete_sentence(caption_text: str) -> bool:
    """
    Determines if a caption text is a complete grammatical sentence
    (has subject + finite verb), rather than a title phrase / noun chunk.
    UniSC §6: Full stops only after captions that are full sentences.
    """
    clean = caption_text.strip()
    clean = re.sub(r'[\.\?!]+$', '', clean).strip()

    if re.match(
        r'^(?:This\s+(?:table|figure)\s+(?:shows|compares|summarises|summarizes|illustrates|presents|outlines|describes|details)|(?:Shown|Presented|Summarised|Summarized)\s+below\s+is)\b',
        clean,
        re.IGNORECASE
    ):
        return True

    words = clean.split()
    if len(words) < 3:
        return False

    if re.match(
        r'^(?:Summary|Comparison|Overview|Parameters?|Model|List|Characteristics|Definition|Classification|Flowchart|Diagram|Architecture|Framework)\s+of\b',
        clean,
        re.IGNORECASE
    ):
        if not any(re.search(pat, clean, re.IGNORECASE) for pat in [r'\b(?:is|are|was|were)\b', r'\b(?:shows|indicates)\b']):
            return False

    verb_sentence_patterns = [
        r'\b(?:shows|summarises|summarizes|compares|illustrates|indicates|presents|outlines|depicts|provides|contains)\b',
        r'\b(?:is|are|was|were)\s+(?:shown|summarised|summarized|compared|illustrated|presented|outlined|described|detailed|listed|used)\b',
        r'\b(?:can|may|will|must|should)\s+be\s+(?:seen|found|observed|noted|used)\b'
    ]
    for pat in verb_sentence_patterns:
        if re.search(pat, clean, re.IGNORECASE):
            return True

    return False


def check_caption_sentence_case(caption_body: str) -> bool:
    """
    Checks if caption_body is written in Title Case instead of sentence case.
    UniSC §4.15: 'Use sentence case for headings and captions (e.g., Table 1: Model of reflection). Do not use title case.'
    """
    words = caption_body.strip().split()
    if len(words) < 2:
        return True

    minor_words = {
        "and", "but", "or", "nor", "for", "so", "yet", "a", "an", "the",
        "as", "at", "by", "for", "in", "of", "off", "on", "per", "to", "up", "via", "with"
    }
    proper_or_acronym = {
        "UniSC", "LMS", "APA", "APA7", "AI", "ML", "COVID-19", "US", "UK", "Australia",
        "Queensland", "Sydney", "Melbourne", "Brisbane", "Sunshine", "Coast", "I", "II", "III", "IV", "V"
    }
    capitalized_content_words = 0
    total_content_words = 0

    for idx, w in enumerate(words):
        clean_w = re.sub(r'^[^\w]+|[^\w]+$', '', w)
        if not clean_w or idx == 0:
            continue
        prev_w = words[idx - 1]
        if prev_w.endswith(':') or prev_w.endswith('—'):
            continue
        if clean_w.lower() in minor_words:
            continue
        if clean_w in proper_or_acronym or clean_w.isupper():
            continue
        total_content_words += 1
        if clean_w[0].isupper() and any(c.islower() for c in clean_w):
            capitalized_content_words += 1

    if total_content_words >= 2 and capitalized_content_words >= 2 and (capitalized_content_words / total_content_words) >= 0.5:
        return False
    return True


@CheckerRegistry.register("tables_figures")
class TablesFiguresChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        is_unisc = profile.get("publisher") == "UniSC Risepoint" or profile.get("heading_case") == "sentence_case"

        # Scan paragraphs to find Table/Figure titles/captions
        # Captures number, separator, and caption body
        table_caption_pat = re.compile(
            r'^\s*(?:<[^>]+>\s*)*Table\s+(\d+(?:\.\d+)?)([\s:—–\-.]*)(.*)$',
            re.IGNORECASE
        )
        figure_caption_pat = re.compile(
            r'^\s*(?:<[^>]+>\s*)*Figure\s+(\d+(?:\.\d+)?)([\s:—–\-.]*)(.*)$',
            re.IGNORECASE
        )

        found_tables: List[CaptionItem] = []
        found_figures: List[CaptionItem] = []

        for idx, p in enumerate(dom.raw_paragraphs):
            p_clean = p.text.strip()
            g_idx = p.docx_para_index if p.docx_para_index is not None else idx
            if len(p_clean) < 450:
                t_match = table_caption_pat.match(p_clean)
                if t_match:
                    num_str = t_match.group(1)
                    sep = t_match.group(2)
                    body = t_match.group(3)
                    # Punctuation separator or explicit caption style confirms caption (distinguishing from running prose like "Table 6.1 shows...")
                    if any(c in sep for c in [':', '-', '—', '–', '.']) or (p.style_name and "caption" in p.style_name.lower()):
                        found_tables.append(CaptionItem(num_str, idx, g_idx, p.text, sep, body))
                        continue

                f_match = figure_caption_pat.match(p_clean)
                if f_match:
                    num_str = f_match.group(1)
                    sep = f_match.group(2)
                    body = f_match.group(3)
                    if any(c in sep for c in [':', '-', '—', '–', '.']) or (p.style_name and "caption" in p.style_name.lower()):
                        found_figures.append(CaptionItem(num_str, idx, g_idx, p.text, sep, body))
                        continue

        # Check duplicate numbering and sequential numbering
        def check_sequence(items: List[CaptionItem], label: str):
            if not items:
                return

            # 1. Duplicate number detection
            seen_numbers = set()
            for item in items:
                num_str = item.num_str
                if num_str in seen_numbers:
                    issues.append(Issue(
                        rule_id=f"{label.upper()}_DUPLICATE_NUMBER",
                        category="Structure",
                        severity="Error",
                        message=f"Duplicate {label} number detected: '{label} {num_str}' is declared more than once.",
                        original=item.text,
                        para_index=item.idx,
                        global_para_index=item.g_idx,
                        rule_explanation=RuleExplanation(
                            rule_id=f"{label.upper()}_DUPLICATE_NUMBER",
                            description=f"Ensures each {label.lower()} has a unique identifier.",
                            reason=f"Multiple {label.lower()}s sharing the same number create ambiguous citations."
                        )
                    ))
                else:
                    seen_numbers.add(num_str)

            # 2. Sequential numbering
            has_dotted = any("." in item.num_str for item in items)
            if has_dotted:
                groups = defaultdict(list)
                for item in items:
                    parts = item.num_str.split(".")
                    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                        major, minor = int(parts[0]), int(parts[1])
                        groups[major].append((minor, item.num_str, item.idx, item.g_idx, item.text))
                    else:
                        groups[0].append((0, item.num_str, item.idx, item.g_idx, item.text))

                for major, grp_items in groups.items():
                    for expected_minor, (actual_minor, num_str, idx, g_idx, text) in enumerate(grp_items, 1):
                        if actual_minor != expected_minor:
                            issues.append(Issue(
                                rule_id=f"{label.upper()}_SEQUENCE",
                                category="Structure",
                                severity="Warning",
                                message=f"{label} numbering is out of sequence. Found '{label} {num_str}' but expected '{label} {major}.{expected_minor}'.",
                                original=text,
                                para_index=idx,
                                global_para_index=g_idx,
                                rule_explanation=RuleExplanation(
                                    rule_id=f"{label.upper()}_SEQUENCE",
                                    description=f"Ensures sequential numbering of {label.lower()}s.",
                                    reason=f"All {label.lower()}s must be numbered in order of appearance without gaps."
                                )
                            ))
            else:
                for expected_num, item in enumerate(items, 1):
                    actual_num = int(item.num_str) if item.num_str.isdigit() else 0
                    if actual_num != expected_num:
                        issues.append(Issue(
                            rule_id=f"{label.upper()}_SEQUENCE",
                            category="Structure",
                            severity="Warning",
                            message=f"{label} numbering is out of sequence. Found '{label} {item.num_str}' but expected '{label} {expected_num}'.",
                            original=item.text,
                            para_index=item.idx,
                            global_para_index=item.g_idx,
                            rule_explanation=RuleExplanation(
                                rule_id=f"{label.upper()}_SEQUENCE",
                                description=f"Ensures sequential numbering of {label.lower()}s.",
                                reason=f"All {label.lower()}s must be numbered in order of appearance."
                            )
                        ))

        check_sequence(found_tables, "Table")
        check_sequence(found_figures, "Figure")

        # UniSC-specific caption formatting, casing, and punctuation checks
        def check_unisc_captions(items: List[CaptionItem], label: str):
            for item in items:
                # 1. Separator format: colon required
                sep_clean = item.sep.strip()
                if not sep_clean.startswith(":"):
                    issues.append(Issue(
                        rule_id=f"{label.upper()}_CAPTION_FORMAT",
                        category="Formatting",
                        severity="Warning",
                        message=f"{label} caption should use a colon separator after the {label.lower()} number (e.g. '{label} {item.num_str}: Title') (UniSC §4.15).",
                        original=item.text,
                        para_index=item.idx,
                        global_para_index=item.g_idx,
                        rule_explanation=RuleExplanation(
                            rule_id=f"{label.upper()}_CAPTION_FORMAT",
                            description=f"Ensures {label.lower()} captions use standard colon separator.",
                            reason=f"UniSC §4.15 requires a colon separator after the {label.lower()} label."
                        )
                    ))

                # 2. Sentence Case
                if item.body and not check_caption_sentence_case(item.body):
                    issues.append(Issue(
                        rule_id=f"{label.upper()}_CAPTION_SENTENCE_CASE",
                        category="Style",
                        severity="Warning",
                        message=f"{label} caption '{item.body.strip()}' should be in sentence case, not title case (UniSC §4.15).",
                        original=item.text,
                        para_index=item.idx,
                        global_para_index=item.g_idx,
                        rule_explanation=RuleExplanation(
                            rule_id=f"{label.upper()}_CAPTION_SENTENCE_CASE",
                            description=f"Checks that {label.lower()} captions use sentence case.",
                            reason="UniSC §4.15 requires sentence case for headings and captions."
                        )
                    ))

                # 3. Punctuation: full sentence vs title fragment
                if item.body:
                    body_clean = item.body.strip()
                    is_sent = is_caption_complete_sentence(body_clean)
                    if is_sent:
                        if not body_clean.endswith(('.', '!', '?')):
                            issues.append(Issue(
                                rule_id=f"{label.upper()}_CAPTION_PUNCTUATION",
                                category="Punctuation",
                                severity="Warning",
                                message=f"{label} caption is a full sentence and must end with a full stop (UniSC §6).",
                                original=item.text,
                                para_index=item.idx,
                                global_para_index=item.g_idx,
                                rule_explanation=RuleExplanation(
                                    rule_id=f"{label.upper()}_CAPTION_PUNCTUATION",
                                    description=f"Checks terminal punctuation of {label.lower()} captions.",
                                    reason="UniSC §6 requires full stops after captions that are full sentences."
                                )
                            ))
                    else:
                        if body_clean.endswith('.'):
                            issues.append(Issue(
                                rule_id=f"{label.upper()}_CAPTION_PUNCTUATION",
                                category="Punctuation",
                                severity="Warning",
                                message=f"{label} caption is a title phrase and should not end with a full stop (UniSC §6).",
                                original=item.text,
                                para_index=item.idx,
                                global_para_index=item.g_idx,
                                rule_explanation=RuleExplanation(
                                    rule_id=f"{label.upper()}_CAPTION_PUNCTUATION",
                                    description=f"Checks terminal punctuation of {label.lower()} captions.",
                                    reason="UniSC §6 states full stops are omitted after title phrases or fragments."
                                )
                            ))

        if is_unisc:
            check_unisc_captions(found_tables, "Table")
            check_unisc_captions(found_figures, "Figure")

            # Table Notes terminal period check (UniSC §5.2 P1197)
            for idx, p in enumerate(dom.raw_paragraphs):
                p_clean = p.text.strip()
                g_idx = p.docx_para_index if p.docx_para_index is not None else idx
                if re.match(r'^\s*(?:<[^>]+>\s*)*(?:\*+)?Notes?(?:\*+)?\s*:', p_clean, re.IGNORECASE):
                    clean_trailing = re.sub(r'</?[a-zA-Z]+>', '', p_clean).strip()
                    if clean_trailing and not clean_trailing.endswith(('.', '!', '?')):
                        issues.append(Issue(
                            rule_id="TABLE_NOTE_TERMINAL_PERIOD",
                            category="Punctuation",
                            severity="Warning",
                            message="Table note must end with a full stop, regardless of whether it is a full sentence (UniSC §5.2).",
                            original=p.text,
                            para_index=idx,
                            global_para_index=g_idx,
                            rule_explanation=RuleExplanation(
                                rule_id="TABLE_NOTE_TERMINAL_PERIOD",
                                description="Ensures table notes end with a full stop.",
                                reason="UniSC §5.2 mandates that a final full stop is included after every note or source line, regardless of whether it is a full sentence."
                            )
                        ))

        # Check if table/figure is cited in body text (caption itself, table cell contents, and instructional storyboard text must not count)
        caption_indices = {item.idx for item in found_tables} | {item.idx for item in found_figures}
        instruction_markers = ("put in-page", "single-cell table", "relates to the component", "templates below")
        body_text_to_search = " ".join(
            p.text for i, p in enumerate(dom.raw_paragraphs)
            if i not in caption_indices
            and not getattr(p, "source", "").startswith("table:")
            and not any(marker in p.text.lower() for marker in instruction_markers)
        )

        for item in found_tables:
            citation = f"Table {item.num_str}"
            if citation.lower() not in body_text_to_search.lower():
                issues.append(Issue(
                    rule_id="TABLE_UNCITED",
                    category="Structure",
                    severity="Warning",
                    message=f"Table {item.num_str} is declared but not cited/referenced in the body text.",
                    original=item.text,
                    para_index=item.idx,
                    global_para_index=item.g_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="TABLE_UNCITED",
                        description="Ensures all tables are mentioned/cited in the text.",
                        reason="Every table must have a corresponding citation in the manuscript body."
                    )
                ))

        for item in found_figures:
            citation = f"Figure {item.num_str}"
            if citation.lower() not in body_text_to_search.lower():
                issues.append(Issue(
                    rule_id="FIGURE_UNCITED",
                    category="Structure",
                    severity="Warning",
                    message=f"Figure {item.num_str} is declared but not cited/referenced in the body text.",
                    original=item.text,
                    para_index=item.idx,
                    global_para_index=item.g_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="FIGURE_UNCITED",
                        description="Ensures all figures are mentioned/cited in the text.",
                        reason="Every figure must have a corresponding citation in the manuscript body."
                    )
                ))

        return issues

