import re
from typing import List, Dict, Any, Tuple
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM, Paragraph


WORD_TO_DIGIT = {
    "1": "one", "2": "two", "3": "three", "4": "four", "5": "five",
    "6": "six", "7": "seven", "8": "eight", "9": "nine"
}

DIGIT_WORDS = set(WORD_TO_DIGIT.values())


def is_number_exception_context(text: str, start: int, end: int) -> Tuple[bool, str]:
    """
    Evaluates whether a single digit (1-9) match in text is an exempted semantic context:
    - measurements (e.g. 5 cm, 3 kg, 2 m, 10 min)
    - percentages (e.g. 5%, 5 percent)
    - dates (e.g. May 3, 2024, 3rd of July)
    - ages (e.g. 5 years old, 7-year-old)
    - equations / math / statistics (e.g. p < 0.05, N = 3, F(1, 28) = 4.2)
    - table/figure/section/page numbers (e.g. Table 1, Figure 2, Section 3, Page 4, Eq. 5)
    - citations / reference identifiers (e.g. [1], [2-4])
    - decimals (e.g. 0.5, 3.14)
    - ratios (e.g. 1:1, 3:1)
    """
    prefix_window = text[max(0, start - 25):start]
    suffix_window = text[end:min(len(text), end + 25)]
    
    # 1. Decimals and ratios
    if (prefix_window.endswith(".") or prefix_window.endswith(",")) and re.match(r'^\d', suffix_window):
        return True, "decimal"
    if suffix_window.startswith(".") and re.match(r'^\.\d', suffix_window):
        return True, "decimal"
    if prefix_window.endswith(":") or suffix_window.startswith(":"):
        return True, "ratio"
    
    # 2. Structural labels and learning outcome / courseware identifiers:
    # Table 1, Figure 2, Section 3, Chapter 4, Level 1, Week 2, Eq 3, Task 1, Module 1,
    # Part 1, Step 3, Level 4, MLO 1, CLO 2, ILO 3, PLO 4, Stage 2, Phase 1, Grade 5, Item 2, WE-1, Ch 2
    if re.search(
        r'\b(?:table|figure|fig\.|section|sec\.|chapter|chap\.|ch\.|ch|equation|eq\.|page|p\.|'
        r'level|step|box|appendix|task|module|week|part|stage|phase|grade|item|activity|'
        r'topic|unit|question|option|case|type|version|v\.|model|class|sample|trial|test|'
        r'group|ex\.|example|we|we\-)\s*$',
        prefix_window,
        re.IGNORECASE
    ):
        return True, "structural_label"

    # Uppercase abbreviations / acronym identifiers: e.g. MLO 1, CLO 2, ILO 3, PLO 4, CFD 1, WE 2
    if re.search(r'\b[A-Z]{2,}[\s\-]+$', prefix_window):
        return True, "structural_identifier"

    # Quiz answer keys and question numbering: e.g. Correct: 1 (B), Answer: 2
    if re.search(r'\b(?:correct|answer|key|q|question|step|item|task|part|option)\s*:\s*(?:correct\s*:\s*)?$', prefix_window, re.IGNORECASE):
        return True, "quiz_answer_key"
    if re.match(r'^\s*\([A-Za-z0-9]\)', suffix_window):
        return True, "choice_enumeration"

    # Mathematical comparisons / thresholds: e.g. exceeds 2, greater than 2, Pe > 2
    if re.search(r'\b(?:exceeds?|greater than|less than|equals?|equal to)\s*$', prefix_window, re.IGNORECASE):
        return True, "mathematical_threshold"
    
    # 3. Citation brackets: [1], (1)
    if prefix_window.endswith("[") and suffix_window.startswith("]"):
        return True, "bracketed_citation"
    
    # 4. Percentages: 5%, 5 percent, 5 per cent
    if re.match(r'^\s*(%|percent|per cent)', suffix_window, re.IGNORECASE):
        return True, "percentage"
        
    # 5. Measurements & scientific units: cm, mm, m, km, kg, g, mg, s, ms, min, h, hr, Hz, mol, K, °C, °F
    unit_pattern = r'^\s*(?:cm|mm|m|km|kg|g|mg|s|ms|min|mins|minute|minutes|h|hr|hrs|hour|hours|Hz|kHz|MHz|mol|ml|mL|L|dB|N|W|V|°C|°F|days?|weeks?|months?)\b'
    if re.match(unit_pattern, suffix_window):
        return True, "measurement_unit"
        
    # 6. Ages: 5 years old, 7-year-old
    if re.match(r'^\s*(?:year|yr)s?[\s\-]old', suffix_window, re.IGNORECASE) or re.match(r'^\-year', suffix_window, re.IGNORECASE):
        return True, "age"
        
    # 7. Dates: 5 July, May 5, 2024
    if re.search(r'\b(january|february|march|april|may|june|july|august|september|october|november|december)\s*$', prefix_window, re.IGNORECASE):
        return True, "date"
    if re.match(r'^\s*(?:january|february|march|april|may|june|july|august|september|october|november|december)\b', suffix_window, re.IGNORECASE):
        return True, "date"
    if re.match(r'^(?:st|nd|rd|th)\b', suffix_window, re.IGNORECASE):
        return True, "ordinal_date"
        
    # 8. Statistics and equations: p = 0.05, N = 3, F(1, 2), 5×5, 3x3
    if re.search(r'(?:[=<>+\-*/~×^]|\d+\s*[x×*])\s*$', prefix_window) or re.match(r'^\s*(?:[=<>+\-*/~×^]|[x×*]\s*\d+)', suffix_window):
        return True, "equation_statistic"

    # 9. Reference citations, volumes, issues, page ranges: e.g. 15(9), 29(5), 57-69, p. 8, pp. 5–9, Vol. 3, No. 2
    if re.search(r'\d+\s*\(\s*$', prefix_window) and suffix_window.startswith(")"):
        return True, "reference_volume_issue"
    if re.search(r'\(\s*$', prefix_window) and re.match(r'^\s*\)', suffix_window):
        return True, "parenthetical_digit"
    if re.search(r'\b(?:vol\.|volume|no\.|issue|pp\.|p\.|pages?)\s*$', prefix_window, re.IGNORECASE):
        return True, "reference_volume_page"
    if (prefix_window.endswith("-") or prefix_window.endswith("–") or prefix_window.endswith("—")) and re.search(r'\d+\s*[-–—]\s*$', prefix_window):
        return True, "page_range"
    if suffix_window.startswith("-") or suffix_window.startswith("–") or suffix_window.startswith("—"):
        return True, "page_range"
        
    return False, ""


@CheckerRegistry.register("style_conventions")
class StyleConventionsChecker(Checker):
    """
    Implements JSD and generic profile conventions for:
    1. Numbers (1-9 spelled out, 10+ in figures, with semantic exception checking).
    2. Quotation marks (single quotes throughout; double quotes only nested; block quote >= 45 words).
    3. Centuries spelled out (e.g. 'nineteenth century').
    """

    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        
        check_numbers = profile.get("numbers_1_9_spelled_out", False)
        check_centuries = profile.get("centuries_spelled_out", False)
        quotation_style = profile.get("quotation_style")  # "single"
        block_threshold = profile.get("block_quote_threshold_words", 45)
        has_doc_hyperlinks = any(getattr(r, "is_url", False) for p in dom.raw_paragraphs for r in p.runs)

        # Build a set of normalized reference texts so we can skip reference
        # paragraphs even when the classifier has not set is_reference=True.
        # This happens when references use the Normal style instead of a
        # dedicated reference paragraph style.
        _ref_texts: set = set()
        for ref in dom.back_matter.references:
            # Normalize whitespace for robust matching
            _ref_texts.add(re.sub(r'\s+', ' ', ref).strip())

        ref_heading_idx = -1
        for i, p in enumerate(dom.raw_paragraphs):
            p_strip = p.text.strip().lower()
            if p_strip in ["references", "bibliography", "references and notes", "<ref>references"]:
                ref_heading_idx = i
                break
            if getattr(p, "is_heading", False) and "reference" in p_strip:
                ref_heading_idx = i
                break

        def _is_reference_para(p, idx: int) -> bool:
            if getattr(p, "is_reference", False):
                return True
            if ref_heading_idx != -1 and idx > ref_heading_idx:
                return True
            normalized = re.sub(r'\s+', ' ', p.text).strip()
            if normalized in _ref_texts:
                return True
            for ref_t in _ref_texts:
                if ref_t and (normalized.startswith(ref_t[:40]) or ref_t.startswith(normalized[:40])):
                    return True
            return False

        for idx, p in enumerate(dom.raw_paragraphs):
            # Skip tables and references for narrative style rules
            if p.source.startswith("table:") or _is_reference_para(p, idx):
                continue
            text = p.text
            if not text.strip():
                continue

            p_idx = p.docx_para_index if p.docx_para_index is not None else -1

            # ── 1. NUMBER RULES (1-9 spelled out, 10+ figures) ──
            if check_numbers:
                # Find isolated single digits 1-9
                for m in re.finditer(r'(?<![\w.\-])([1-9])(?![\w.\-])', text):
                    digit = m.group(1)
                    start, end = m.start(), m.end()
                    
                    is_exc, exc_type = is_number_exception_context(text, start, end)
                    if not is_exc:
                        word_rep = WORD_TO_DIGIT.get(digit, digit)
                        issues.append(Issue(
                            rule_id="NUMBER_SPELLING_1_9",
                            category="Numbers & Units",
                            severity="Warning",
                            message=f"Number '{digit}' should be spelled out as '{word_rep}' (1–9 in words; 10+ in figures).",
                            original=digit,
                            corrected=word_rep,
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="NUMBER_SPELLING_1_9",
                                description="Checks that numbers one to nine are spelled out in words.",
                                reason="JSD style requires numbers 1 to 9 to be spelled out in words, while 10 and above remain in figures."
                            )
                        ))

            # ── 2. CENTURY SPELLING (UniSC §4.9, JSD) ──
            if check_centuries:
                CENTURY_MAP = {
                    1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth",
                    6: "sixth", 7: "seventh", 8: "eighth", 9: "ninth", 10: "tenth",
                    11: "eleventh", 12: "twelfth", 13: "thirteenth", 14: "fourteenth",
                    15: "fifteenth", 16: "sixteenth", 17: "seventeenth", 18: "eighteenth",
                    19: "nineteenth", 20: "twentieth", 21: "twenty-first", 22: "twenty-second"
                }
                for m in re.finditer(r'\b(\d{1,2})(?:st|nd|rd|th)([\s\-])(century|centuries)\b', text, re.IGNORECASE):
                    c_num = int(m.group(1))
                    if c_num in CENTURY_MAP:
                        c_word = CENTURY_MAP[c_num]
                        sep = m.group(2)
                        c_suffix = m.group(3).lower()
                        if m.group(0)[0].isupper():
                            c_word = c_word[0].upper() + c_word[1:]
                        corrected_century = f"{c_word}{sep}{c_suffix}"
                        issues.append(Issue(
                            rule_id="CENTURY_SPELLING",
                            category="Numbers & Units",
                            severity="Warning",
                            message=f"Centuries should be spelled out in words: '{corrected_century}' (UniSC §4.9).",
                            original=m.group(0),
                            corrected=corrected_century,
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="CENTURY_SPELLING",
                                description="Checks that centuries are spelled out in words.",
                                reason="Style guides require centuries to be written as words rather than figures with ordinals (UniSC §4.9)."
                            )
                        ))

            # ── 3. QUOTATION MARKS (Single quotes throughout; double nested) ──
            if quotation_style == "single":
                # Find double quotes used as outer quotation marks (both straight and curly)
                for m in re.finditer(r'(?:\"([^\"]{2,})\"|[“]([^”]{2,})[”])', text):
                    quoted_inner = m.group(1) or m.group(2)
                    # Check if this quotation is >= 45 words (block quote candidate)
                    word_count = len(quoted_inner.split())
                    if word_count >= block_threshold:
                        issues.append(Issue(
                            rule_id="BLOCK_QUOTE_THRESHOLD",
                            category="Formatting",
                            severity="Warning",
                            message=f"Quotation of {word_count} words exceeds the {block_threshold}-word threshold and must be set as a separate block quote (<BQ>...</BQ>).",
                            original=m.group(0),
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="BLOCK_QUOTE_THRESHOLD",
                                description="Checks quotation word length for block quote conversion.",
                                reason=f"JSD style sheet specifies quotations of {block_threshold} words or more should be separated from text and set as block quotes."
                            )
                        ))
                    else:
                        issues.append(Issue(
                            rule_id="SINGLE_QUOTES",
                            category="Punctuation",
                            severity="Warning",
                            message="Journal requires single quotation marks throughout; double quotes should only be used within single quotes.",
                            original=m.group(0),
                            corrected=f"'{quoted_inner}'",
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="SINGLE_QUOTES",
                                description="Enforces single quotation marks.",
                                reason="JSD style requires single quotes throughout. Double quotes are reserved for quotations within quotations."
                            )
                        ))

                # Check for single-quoted text that meets or exceeds block quote threshold
                for m in re.finditer(r'(?<=\s)\'([^\']{150,})\'(?=[\s.,;:!?])', text):
                    quoted_inner = m.group(1)
                    word_count = len(quoted_inner.split())
                    if word_count >= block_threshold:
                        issues.append(Issue(
                            rule_id="BLOCK_QUOTE_THRESHOLD",
                            category="Formatting",
                            severity="Warning",
                            message=f"Quotation of {word_count} words exceeds {block_threshold} words and must be set as a separate block quote (<BQ>...</BQ>).",
                            original=m.group(0),
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="BLOCK_QUOTE_THRESHOLD",
                                description="Checks quotation word length for block quote conversion.",
                                reason=f"JSD style sheet specifies quotations of {block_threshold} words or more should be separated from text and set as block quotes."
                            )
                        ))

            elif quotation_style == "double":
                # UniSC style (§4.14, §6.8): Double quotes outside, single quotes inside.
                # Check for single quotes used as outer quotation marks (excluding apostrophes/contractions)
                for m in re.finditer(r"(?<!\w)'([^'\n]{2,})'(?!\w)", text):
                    quoted_inner = m.group(1).strip()
                    if len(quoted_inner) < 2 or "'" in quoted_inner:
                        continue
                    word_count = len(quoted_inner.split())
                    if word_count >= block_threshold:
                        issues.append(Issue(
                            rule_id="BLOCK_QUOTE_THRESHOLD",
                            category="Formatting",
                            severity="Warning",
                            message=f"Quotation of {word_count} words exceeds the {block_threshold}-word threshold and must be set as a separate block quote.",
                            original=m.group(0),
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="BLOCK_QUOTE_THRESHOLD",
                                description="Checks quotation word length for block quote conversion.",
                                reason=f"UniSC style specifies quotations of more than {block_threshold} words should be block quoted (UniSC §4.14)."
                            )
                        ))
                    else:
                        issues.append(Issue(
                            rule_id="DOUBLE_QUOTES",
                            category="Punctuation",
                            severity="Warning",
                            message="UniSC style requires double quotation marks for primary quotations; single quotes should only be used for nested quotations.",
                            original=m.group(0),
                            corrected=f'"{quoted_inner}"',
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="DOUBLE_QUOTES",
                                description="Enforces double quotation marks for outer quotes.",
                                reason="UniSC §4.14 and §6.8 specify double quotation marks outside and single quotation marks inside nested quotations."
                            )
                        ))

                # British style: punctuation placement outside quotes
                # e.g. The instructions read, "Do not use while operating heavy machinery."
                for m in re.finditer(r'(?:\"([^\"]+?)([.,])\"|[“]([^”]+?)([.,])[”])', text):
                    inner_body = m.group(1) or m.group(3)
                    punc = m.group(2) or m.group(4)
                    # Exclude freestanding sentences
                    is_freestanding = text.strip().startswith(('"', '“')) and text.strip().endswith(('"', '”'))
                    if not is_freestanding:
                        issues.append(Issue(
                            rule_id="PUNCTUATION_OUTSIDE_QUOTES",
                            category="Punctuation",
                            severity="Warning",
                            message=f"Place punctuation outside quotation marks according to British style: e.g. '\"{inner_body}\"{punc}'.",
                            original=m.group(0),
                            corrected=f'"{inner_body}"{punc}',
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="PUNCTUATION_OUTSIDE_QUOTES",
                                description="Enforces British punctuation placement outside quotation marks.",
                                reason="UniSC §4.14 and §6.8 specify that commas and full stops are set outside quotation marks in running text."
                            )
                        ))

            # ── 4. SENSITIVE TERMINOLOGY (World Bank / SAGE Guidelines) ──
            # Flag "developing countries", "developmental economies", "developed countries"
            if profile.get("publisher") in ("JSD Journal", "Sage India") or profile.get("sensitive_terminology_check", False):
                for m in re.finditer(r'\b(developing countries|developmental economies|developed countries)\b', text, re.IGNORECASE):
                    issues.append(Issue(
                        rule_id="AQ_SENSITIVE_TERMINOLOGY",
                        category="Author Query",
                        severity="Warning",
                        message=(
                            "Author: Terms such as 'developing countries', 'developmental economies' and 'developed countries' "
                            "are widely regarded as problematic/debatable in mainstream writing, never mind academia. "
                            "As per the recent guidelines of the World Bank, they should be described as "
                            "'lower-middle income countries', 'upper-middle income countries' and 'high-income countries', "
                            "respectively. Please confirm whether the change should be reflected in your project."
                        ),
                        original=m.group(0),
                        para_index=p_idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="AQ_SENSITIVE_TERMINOLOGY",
                            description="Queries sensitive/problematic developmental economic classifications.",
                            reason="World Bank and SAGE style guidelines advise using income-based country classifications."
                        )
                    ))

            # ── 5. READ SECTION FORMAT (UniSC §1, §4.15) ──
            # In Read sections, article, chapter and book titles should be hyperlinked without quotation marks or italics.
            if re.match(r'^[Rr]ead:\s*', text):
                read_prefix_match = re.match(r'^([Rr]ead:\s*)(.*)', text)
                if read_prefix_match:
                    title_text = read_prefix_match.group(2).strip()
                    # Check 1: Quotation marks around title
                    q_match = re.search(r'["“\'‘](.*?)["”\'’]', title_text)
                    if q_match:
                        cleaned_title = q_match.group(1).strip()
                        issues.append(Issue(
                            rule_id="READ_TITLE_QUOTES",
                            category="Formatting",
                            severity="Warning",
                            message=f"In Read sections, titles should not be enclosed in quotation marks: '{q_match.group(0)}' (UniSC §1).",
                            original=q_match.group(0),
                            corrected=cleaned_title,
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="READ_TITLE_QUOTES",
                                description="Ensures Read section titles do not use quotation marks.",
                                reason="UniSC §1 requires Read section titles to be hyperlinked directly without quotation marks."
                            )
                        ))

                    # Check 2: Italics in title runs
                    title_runs = [r for r in p.runs if not r.text.strip().lower().startswith("read:")]
                    if any(getattr(r, "is_italic", False) for r in title_runs):
                        issues.append(Issue(
                            rule_id="READ_TITLE_ITALICS",
                            category="Formatting",
                            severity="Warning",
                            message="In Read sections, article, chapter and book titles should not be italicised (UniSC §1).",
                            original=title_text,
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="READ_TITLE_ITALICS",
                                description="Ensures Read section titles do not use italics.",
                                reason="UniSC §1 requires Read section titles to be hyperlinked directly without italics."
                            )
                        ))

                    # Check 3: Hyperlink verification (only when document exposes hyperlink metadata)
                    if has_doc_hyperlinks:
                        has_link = any(getattr(r, "is_url", False) or getattr(r, "hyperlink", None) for r in title_runs)
                        if not has_link:
                            issues.append(Issue(
                                rule_id="READ_TITLE_NOT_HYPERLINKED",
                                category="Formatting",
                                severity="Warning",
                                message="In Read sections, resource titles must be hyperlinked directly to the source (UniSC §1).",
                                original=title_text,
                                para_index=p_idx,
                                status="Fail",
                                rule_explanation=RuleExplanation(
                                    rule_id="READ_TITLE_NOT_HYPERLINKED",
                                    description="Ensures Read section titles are hyperlinked.",
                                    reason="UniSC §1 specifies that Read section titles should be hyperlinked to the resource."
                                )
                            ))

            # ── 6. BULLET LIST TERMINAL PUNCTUATION (UniSC §4.5) ──
            # If each of the points in a list of bulleted points is a full sentence,
            # end each point with a full stop. Do NOT flag fragments or short labels.
            if getattr(p, "is_list_item", False):
                clean_item = text.strip()
                if clean_item and not clean_item.endswith(('.', '!', '?', ':', ';')):
                    words = clean_item.split()
                    if len(words) >= 5 and clean_item[0].isupper():
                        if not re.match(r'^(?:Option\s+[A-Z]|Step\s+\d+|[A-D]\b|\d+\b)', clean_item):
                            verb_cues = r'\b(?:is|are|was|were|has|have|had|will|can|should|must|could|would|may|' \
                                        r'ensure|review|calculate|check|use|verify|compare|apply|solve|began|solved|' \
                                        r'introduced|carried|updated|contains|provides|shows|balances)\b'
                            if re.search(verb_cues, clean_item, re.IGNORECASE):
                                issues.append(Issue(
                                    rule_id="LIST_ITEM_TERMINAL_PERIOD",
                                    category="Punctuation",
                                    severity="Warning",
                                    message=f"Bulleted list item that forms a complete sentence must end with a full stop (UniSC §4.5): '{clean_item[:60]}...'",
                                    original=clean_item,
                                    corrected=clean_item + ".",
                                    para_index=p_idx,
                                    status="Fail",
                                    rule_explanation=RuleExplanation(
                                        rule_id="LIST_ITEM_TERMINAL_PERIOD",
                                        description="Checks that complete-sentence bullet list items end with a full stop.",
                                        reason="UniSC §4.5 specifies: 'If each of the points in a list of bulleted points is a full sentence, capitalise the first word and end each point with a full stop.'"
                                    )
                                ))

        # ── 7. ACRONYM FIRST-USE CHECK (UniSC §2) ──
        # Flag undefined technical acronyms on their first appearance and query the author.
        is_unisc = profile.get("document_type") == "courseware" or "unisc" in profile.get("publisher", "").lower()
        if is_unisc:
            acronym_scope = str(profile.get("acronym_scope", "document")).lower()
            seen_acronyms = set()
            common_acronyms = {"CFD", "URL", "HTML", "PDF", "API", "CPU", "RAM", "ISBN", "ISSN", "DOI", "MLO", "CLO", "ILO", "PLO", "USC", "UNISC"}
            for idx, p in enumerate(dom.raw_paragraphs):
                p_idx = p.docx_para_index if p.docx_para_index is not None else idx
                if p.source.startswith("table:") or _is_reference_para(p, idx):
                    continue
                p_text = p.text

                # If scope is "module", reset seen acronyms upon reaching each new module boundary
                if acronym_scope == "module":
                    if getattr(p, "is_heading", False) and re.search(r'\b(?:Module|Week)\s+\d+\b', p_text, re.IGNORECASE):
                        seen_acronyms.clear()

                for m in re.finditer(r'\b([A-Z]{3,6})\b', p_text):
                    acronym = m.group(1)
                    if acronym in common_acronyms or acronym in seen_acronyms:
                        continue
                    seen_acronyms.add(acronym)

                    defn_pattern = rf'(?:[A-Za-z\-]+(?:\s+[A-Za-z\-]+){{1,5}}\s*\({acronym}\)|{acronym}\s*\([A-Za-z\s\-]+\))'
                    if not re.search(defn_pattern, p_text):
                        scope_str = "in this module" if acronym_scope == "module" else "in this document"
                        issues.append(Issue(
                            rule_id="ACRONYM_FIRST_USE",
                            category="Author Query",
                            severity="Info",
                            message=f"Author: Please spell out '{acronym}' in full at this first mention {scope_str}, in line with the style guide requirement to spell out abbreviations at first use (UniSC §2).",
                            original=acronym,
                            para_index=p_idx,
                            status="Fail",
                            rule_explanation=RuleExplanation(
                                rule_id="ACRONYM_FIRST_USE",
                                description="Queries undefined technical acronyms on first appearance.",
                                reason=f"UniSC §2 specifies: 'Spell out abbreviations and acronyms at their first appearance, followed by the abbreviation in parentheses.' Scope: {acronym_scope}."
                            )
                        ))

        return issues

