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
    
    # 2. Structural labels: Table 1, Figure 2, Section 3, Chapter 4, Level 1, Week 2, Eq 3
    if re.search(r'\b(table|figure|fig\.|section|sec\.|chapter|chap\.|equation|eq\.|page|p\.|level|step|box|appendix)\s*$', prefix_window, re.IGNORECASE):
        return True, "structural_label"
    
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
        
    # 8. Statistics and equations: p = 0.05, N = 3, F(1, 2)
    if re.search(r'[=<>+\-*/~]\s*$', prefix_window) or re.match(r'^\s*[=<>+\-*/~]', suffix_window):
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

            # ── 2. CENTURY SPELLING (e.g. 19th century -> nineteenth century) ──
            if check_centuries:
                for m in re.finditer(r'\b(\d{1,2})(?:th|st|nd|rd)\s+(century|centuries)\b', text, re.IGNORECASE):
                    issues.append(Issue(
                        rule_id="CENTURY_SPELLING",
                        category="Numbers & Units",
                        severity="Warning",
                        message=f"Century reference '{m.group(0)}' should be spelled out in words (e.g. 'nineteenth century').",
                        original=m.group(0),
                        para_index=p_idx,
                        status="Fail",
                        rule_explanation=RuleExplanation(
                            rule_id="CENTURY_SPELLING",
                            description="Enforces century spelling.",
                            reason="JSD style requires centuries to be written as words rather than figures with ordinals."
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

        return issues

