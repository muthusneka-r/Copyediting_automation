import json
import re
import uuid
import os
import logging
from typing import List, Dict, Any, Callable, Optional, Tuple, Set
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)
from journal_engine.dom import DocumentDOM, Paragraph


class RuleConfig(BaseModel):
    rule_id: str
    category: str
    severity: str
    auto_fix: bool
    description: str
    pattern: str = ""       # Optional regex pattern for text replacement
    replacement: str = ""   # Optional replacement string


class RuleResult(BaseModel):
    rule_id: str
    status: str             # "Pass", "Fail", "Auto-fixed"
    message: str
    original: str = ""
    corrected: str = ""
    # Confirmation workflow fields
    para_index: int = -1    # Which paragraph this fix applies to
    fix_id: str = ""        # Unique ID for UI checkbox binding
    accepted: bool = True   # User's decision (default: accept all)
    category: str = ""      # Propagated from RuleConfig for UI grouping
    severity: str = ""      # Propagated from RuleConfig for UI badge
    char_start: int = -1
    char_end: int = -1
    nav_context: str = ""
    nav_offset: int = -1
    page_number: int = 1
    validation_outcome: str = "none"
    is_provisional: bool = False


def compute_nav_context(text: str, start: int, end: int) -> Tuple[str, int]:
    """
    Extracts a searchable context string from `text` around `[start, end]`,
    expanding to the nearest word boundaries, and returning the context string
    and the offset of `start` within it.
    """
    if start < 0 or end < 0 or start > len(text):
        return "", -1
    
    # Context window of at least 15 chars before and after
    window = 15
    ctx_start = max(0, start - window)
    ctx_end = min(len(text), end + window)
    
    # Expand ctx_start left to the nearest space or start of string
    while ctx_start > 0 and not text[ctx_start - 1].isspace():
        ctx_start -= 1
        
    # Expand ctx_end right to the nearest space or end of string
    while ctx_end < len(text) and not text[ctx_end].isspace():
        ctx_end += 1
        
    nav_context = text[ctx_start:ctx_end]
    nav_offset = start - ctx_start
    return nav_context, nav_offset


def deduplicate_issues(issues: List[RuleResult]) -> List[RuleResult]:
    """
    Deduplicates a list of RuleResults based on canonical source locations,
    retaining only the first (highest priority) result for each distinct issue.
    """
    seen = set()
    deduped = []
    
    for issue in issues:
        # Invalid source-range issues (e.g. char_start < 0) are kept if they don't
        # correspond to a valid text range, but we deduplicate based on what's available.
        key = (
            issue.para_index,
            issue.char_start,
            issue.char_end,
            issue.original,
            issue.corrected
        )
        
        if key in seen:
            logger.debug(
                "Duplicate issue suppressed: %s, %s, [%s:%s]",
                issue.category, issue.original, issue.char_start, issue.char_end
            )
            continue
            
        seen.add(key)
        deduped.append(issue)
        
    return deduped



def _get_protected_spans(para: Paragraph) -> List[Tuple[int, int]]:
    """Return (start, end) char spans for all protected runs in the paragraph."""
    spans = []
    offset = 0
    for run in para.runs:
        run_len = len(run.text)
        if run.is_protected or run.is_quote or run.is_url or run.is_citation:
            spans.append((offset, offset + run_len))
        offset += run_len
    return spans


def _is_inside_quotes(text: str, start: int, end: int) -> bool:
    """Return True if span [start, end] is enclosed within quotation marks in text."""
    for qm in re.finditer(r'[\u201c"][^\u201d"]*[\u201d"]', text):
        if qm.start() <= start and end <= qm.end():
            return True
    return False


def _match_in_protected(match: re.Match, spans: List[Tuple[int, int]]) -> bool:
    """Return True if the regex match falls entirely inside a protected span."""
    return any(ps <= match.start() and match.end() <= pe for ps, pe in spans)


def _recompute_spans_for_text(
    para: "Paragraph", updated_text: str
) -> List[Tuple[int, int]]:
    """
    Re-derive protected character spans for `updated_text` by re-walking the
    run list and adjusting offsets to match the mutated text.  This is needed
    because a regex fix may shorten or lengthen the text, making the original
    run-based spans stale.  We fall back to _get_protected_spans when the
    total run length still matches the updated text (no mutation happened yet).
    """
    original_total = sum(len(r.text) for r in para.runs)
    if original_total == len(updated_text):
        # Text length unchanged — original span positions are still valid
        return _get_protected_spans(para)
    # Text length changed — recompute by scanning updated_text for protected tokens.
    # Strategy: build protected spans based on the *relative positions* found in
    # the updated text by re-running the original run texts as literal substrings.
    spans: List[Tuple[int, int]] = []
    search_start = 0
    for run in para.runs:
        if not run.text:
            continue
        if run.is_protected or run.is_quote or run.is_url or run.is_citation:
            idx = updated_text.find(run.text, search_start)
            if idx != -1:
                spans.append((idx, idx + len(run.text)))
                search_start = idx + len(run.text)
    return spans


def _is_sentence_start(text: str, start_pos: int) -> bool:
    """Return True if start_pos is at the beginning of a sentence."""
    prefix = text[:start_pos].rstrip()
    if not prefix:
        return True
    cleaned = prefix
    while cleaned and cleaned[-1] in '“"‘\'':
        cleaned = cleaned[:-1].rstrip()
    if not cleaned:
        return True
    if cleaned[-1] in '.!?':
        lower_cleaned = cleaned.lower()
        if any(lower_cleaned.endswith(abbr) for abbr in ("e.g.", "i.e.", "cf.", "vs.", "etc.")):
            return False
        return True
    return False


class RuleEngine:
    def __init__(self, config_path: str):
        if not os.path.exists(config_path):
            from journal_engine.core.rules_db import get_configs_dir
            candidate = os.path.join(get_configs_dir(), os.path.basename(config_path))
            if os.path.exists(candidate):
                config_path = candidate
            else:
                candidate2 = os.path.join(get_configs_dir(), config_path)
                if os.path.exists(candidate2):
                    config_path = candidate2
        self.config_path = config_path
        self.rules: List[RuleConfig] = self._load_rules(config_path)
        # Map rule_id → RuleConfig for quick look-up
        self.rule_map: Dict[str, RuleConfig] = {r.rule_id: r for r in self.rules}
        # Load top-level config keys (e.g. abstract word count thresholds)
        self.config_meta: Dict[str, Any] = self._load_config_meta(config_path)
        self.custom_handlers: Dict[str, Callable] = {}
        if "unisc" in self.config_path.lower():
            self.custom_handlers["FIG_CITATION_FORMAT"] = self._handle_unisc_fig_citation
            self.custom_handlers["TABLE_CITATION_FORMAT"] = self._handle_unisc_table_citation
            self.custom_handlers["UNISC_WEEK_TO_MODULE_SINGULAR"] = self._handle_unisc_week_to_module
            self.custom_handlers["CONTRACTION_PERIODS"] = self._handle_unisc_contraction_periods
            self.custom_handlers["DECIMAL_LEADING_ZERO"] = self._handle_unisc_decimal_leading_zero
            self.custom_handlers["POINTS_NOT_MARKS"] = self._handle_unisc_points_not_marks

    def _load_rules(self, path: str) -> List[RuleConfig]:
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                
            rules = []
            
            # Support inheritance (e.g., JSD inheriting from SI)
            if "extends" in data:
                base_path = os.path.join(os.path.dirname(path), data["extends"])
                rules.extend(self._load_rules(base_path))
                
            # Override or add new rules
            new_rules = [RuleConfig(**r) for r in data.get("rules", [])]
            
            # Merge rules: if new rule has same rule_id as base, replace it; else append
            base_rule_dict = {r.rule_id: r for r in rules}
            for new_rule in new_rules:
                base_rule_dict[new_rule.rule_id] = new_rule
                
            return list(base_rule_dict.values())
            
        except Exception as e:
            print(f"Failed to load rules from {path}: {e}")
            return []

    def _load_config_meta(self, path: str) -> Dict[str, Any]:
        """Load top-level config keys (non-rule metadata)."""
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return {k: v for k, v in data.items() if k != "rules"}
        except Exception:
            return {}

    # _enforce_uk_spelling removed — full UK/US spelling correction is handled by
    # LanguageEngine.SpellingHandler which uses configs/language/spelling.json (500+ word pairs)
    # and suffix rules (-ize→-ise, -yze→-yse, etc.). Running a separate partial handler here
    # caused duplicate results and masked the full word-list corrections.

    def execute_regex_rule(
        self, text: str, rule: RuleConfig,
        protected_spans: Optional[List[Tuple[int, int]]] = None
    ) -> List[RuleResult]:
        protected_spans = protected_spans or []

        if not rule.pattern:
            return []

        compiled = re.compile(rule.pattern)
        all_matches = list(compiled.finditer(text))
        # Filter out matches that fall inside protected spans
        matches = [m for m in all_matches if not _match_in_protected(m, protected_spans)]

        results = []
        for m in matches:
            if rule.rule_id in ("SERIAL_COMMA", "SERIAL_COMMA_UNISC") and _is_inside_quotes(text, m.start(), m.end()):
                continue

            corrected_text = ""
            if rule.auto_fix:
                try:
                    corrected_text = m.expand(rule.replacement)
                except Exception:
                    corrected_text = rule.replacement

            results.append(RuleResult(
                rule_id=rule.rule_id, status="Auto-fixed" if rule.auto_fix else "Fail",
                message=rule.description or f"Applied regex fix for {rule.rule_id}",
                original=m.group(0),
                corrected=corrected_text,
                category=rule.category, severity=rule.severity,
                char_start=m.start(), char_end=m.end()
            ))
        return results

    def _handle_unisc_fig_citation(
        self, text: str, rule: RuleConfig,
        protected_spans: Optional[List[Tuple[int, int]]] = None
    ) -> List[RuleResult]:
        protected_spans = protected_spans or []
        if not rule.pattern:
            return []
        compiled = re.compile(rule.pattern)
        matches = [m for m in compiled.finditer(text) if not _match_in_protected(m, protected_spans)]
        results = []
        for m in matches:
            num = m.group(1)
            is_start = _is_sentence_start(text, m.start())
            target = f"Figure {num}" if is_start else f"figure {num}"
            original = m.group(0)
            if original != target:
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    status="Auto-fixed" if rule.auto_fix else "Fail",
                    message=rule.description or f"Applied citation casing fix for {rule.rule_id}",
                    original=original,
                    corrected=target if rule.auto_fix else "",
                    category=rule.category,
                    severity=rule.severity,
                    char_start=m.start(),
                    char_end=m.end()
                ))
        return results

    def _handle_unisc_table_citation(
        self, text: str, rule: RuleConfig,
        protected_spans: Optional[List[Tuple[int, int]]] = None
    ) -> List[RuleResult]:
        protected_spans = protected_spans or []
        if not rule.pattern:
            return []
        compiled = re.compile(rule.pattern)
        matches = [m for m in compiled.finditer(text) if not _match_in_protected(m, protected_spans)]
        results = []
        for m in matches:
            num = m.group(1)
            is_start = _is_sentence_start(text, m.start())
            target = f"Table {num}" if is_start else f"table {num}"
            original = m.group(0)
            if original != target:
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    status="Auto-fixed" if rule.auto_fix else "Fail",
                    message=rule.description or f"Applied citation casing fix for {rule.rule_id}",
                    original=original,
                    corrected=target if rule.auto_fix else "",
                    category=rule.category,
                    severity=rule.severity,
                    char_start=m.start(),
                    char_end=m.end()
                ))
        return results

    def _handle_unisc_contraction_periods(
        self, text: str, rule: RuleConfig,
        protected_spans: Optional[List[Tuple[int, int]]] = None
    ) -> List[RuleResult]:
        protected_spans = protected_spans or []
        pattern = re.compile(rule.pattern or r'\b(Dr|Mr|Mrs|Ms|Ltd|St)\.\s+')
        matches = [m for m in pattern.finditer(text) if not _match_in_protected(m, protected_spans)]
        results = []
        for m in matches:
            contraction = m.group(1)
            start, end = m.start(), m.end()
            prefix = text[max(0, start - 40):start]
            suffix = text[end:min(len(text), end + 40)]
            lower_prefix = prefix.lower()

            if contraction in ("Dr", "Mr", "Mrs", "Ms"):
                original = m.group(0)
                spaces = original[len(contraction) + 1:]
                target = f"{contraction}{spaces}"
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    status="Auto-fixed" if rule.auto_fix else "Fail",
                    message=rule.description or f"Applied contraction fix for {rule.rule_id}",
                    original=original,
                    corrected=target if rule.auto_fix else "",
                    category=rule.category,
                    severity=rule.severity,
                    char_start=start,
                    char_end=end
                ))
            elif contraction == "Ltd":
                # Ltd: only auto-fix mid-sentence (followed by lowercase).
                # If followed by uppercase or end of text, period is sentence terminator.
                if suffix and suffix[0].islower():
                    original = m.group(0)
                    spaces = original[len(contraction) + 1:]
                    target = f"{contraction}{spaces}"
                    results.append(RuleResult(
                        rule_id=rule.rule_id,
                        status="Auto-fixed" if rule.auto_fix else "Fail",
                        message=rule.description or f"Applied contraction fix for {rule.rule_id}",
                        original=original,
                        corrected=target if rule.auto_fix else "",
                        category=rule.category,
                        severity=rule.severity,
                        char_start=start,
                        char_end=end
                    ))
            elif contraction == "St":
                # St can mean Saint or Street.
                # Must NOT auto-fix when:
                # - Preceded by an ordinal or number (e.g., 5th St., 42nd St.)
                # - Preceded by a capitalized street name / road noun (e.g., High St., Main St., Wall St.)
                # - Followed by lowercase (e.g., Walk down 5th St. quietly.)
                # - Followed by a sentence starter (e.g., Main St. They moved in 2020.)
                # - Preceded by road prepositions (e.g., down St., along St., on St.)
                is_street = False
                if re.search(r'\b(?:\d+(?:st|nd|rd|th)?|[A-Z][a-z]+)\s+$', prefix):
                    is_street = True
                elif not suffix or suffix[0].islower():
                    is_street = True

                if is_street:
                    continue

                is_sentence_starter = bool(re.search(
                    r'^(?:The|They|Their|There|This|These|Those|It|Its|He|She|We|You|In|On|At|For|With|When|While|Where|However|Moreover|Therefore|Then|Later|Now|Next|As)\b',
                    suffix
                ))
                if is_sentence_starter:
                    continue

                if re.search(r'\b(?:down|along|on|corner\s+of)\s+$', lower_prefix):
                    continue

                if suffix and suffix[0].isupper():
                    original = m.group(0)
                    spaces = original[len(contraction) + 1:]
                    target = f"{contraction}{spaces}"
                    results.append(RuleResult(
                        rule_id=rule.rule_id,
                        status="Auto-fixed" if rule.auto_fix else "Fail",
                        message=rule.description or f"Applied contraction fix for {rule.rule_id}",
                        original=original,
                        corrected=target if rule.auto_fix else "",
                        category=rule.category,
                        severity=rule.severity,
                        char_start=start,
                        char_end=end
                    ))
        return results

    def _handle_unisc_decimal_leading_zero(
        self, text: str, rule: RuleConfig,
        protected_spans: Optional[List[Tuple[int, int]]] = None
    ) -> List[RuleResult]:
        protected_spans = protected_spans or []
        pattern = re.compile(r'(?<![\d.])\.(\d+)')
        matches = [m for m in pattern.finditer(text) if not _match_in_protected(m, protected_spans)]
        results = []
        for m in matches:
            start, end = m.start(), m.end()
            digits = m.group(1)
            prefix = text[max(0, start - 60):start]
            suffix = text[end:min(len(text), end + 60)]
            lower_prefix = prefix.lower()
            lower_suffix = suffix.lower()

            # 1. Firearm calibre exceptions (UniSC §4.7: firearm calibres: .303 rifle)
            if re.search(r'^\s*(?:calibre|caliber|rifle|revolver|pistol|cartridge|round|bullet|gun|special|magnum|ammo|ammunition)\b', lower_suffix):
                continue
            if re.search(r'\b(?:calibre|caliber|rifle|revolver|pistol|cartridge|round|bullet|gun|special)\b', lower_prefix):
                continue

            # 2. Statistical notation exceptions (UniSC §4.7: values that cannot exceed 1, p values, correlation coefficients r, alpha, beta)
            is_statistical = False
            if re.search(r'[=<>~±≤≥]\s*[-–—−]?\s*$', prefix) or re.search(r'[-–—−]\s*$', prefix):
                is_statistical = True
            elif re.search(r'\b[prtzdfb]\s*(?:[=<>~±≤≥]|is|was|were|equals?|of)\s*[-–—−]?\s*$', lower_prefix):
                is_statistical = True
            elif re.search(r'\b(?:p[- ]?values?|alpha|beta|eta|phi|rho|lambda|omega|significance(?:\s+level)?|odds\s+ratios?|hazard\s+ratios?|risk\s+ratios?|correlations?|coefficients?|confidence\s+intervals?|\bci\b|\bse\b|standard\s+errors?|effect\s+size|regression|anova|ancova|t[- ]?tests?|chi[- ]?square|z[- ]?score)\b', lower_prefix):
                is_statistical = True

            if is_statistical:
                continue

            # 3. Ordinary decimal vs ambiguous
            is_ordinary = False
            if re.search(r'^\s*(?:%|percent|per\s+cent|metres?|meters?|m\b|cm\b|mm\b|km\b|grams?|g\b|kg\b|mg\b|litres?|liters?|l\b|ml\b|seconds?|sec\b|s\b|minutes?|min\b|hours?|hr\b|h\b|days?|weeks?|months?|years?|dollars?|\$|cents?|degrees?|°|volts?|v\b|watts?|w\b|hz\b|ohms?|points?|pts?|items?|units?|participants?|respondents?|cases?|fold|times)\b', lower_suffix):
                is_ordinary = True
            elif re.search(r'\b(?:length|distance|height|width|weight|mass|volume|speed|duration|dose|dosage|amount|quantity|size|scale|rate|value|number|reading|factor|total|measured|increased|decreased|exceeded|fell|rose|dropped|averaged|weighed|lasted|is|was|were|are|be|of|to|by|at|between|around|about|approximately)\b', lower_prefix):
                is_ordinary = True

            original = m.group(0)
            corrected = f"0.{digits}"

            if is_ordinary and rule.auto_fix:
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    status="Auto-fixed",
                    message=rule.description or f"Applied leading zero fix for {rule.rule_id}",
                    original=original,
                    corrected=corrected,
                    category=rule.category,
                    severity=rule.severity,
                    char_start=start,
                    char_end=end
                ))
            else:
                # Ambiguous or non-auto-fix: emit suggestion without altering text
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    status="Fail",
                    message="Decimal values should be preceded by a zero ('0.5' not '.5'), unless statistical/calibre (UniSC §4.7).",
                    original=original,
                    corrected="",
                    category=rule.category,
                    severity="Suggestion",
                    char_start=start,
                    char_end=end
                ))
        return results

    def _handle_unisc_week_to_module(
        self, text: str, rule: RuleConfig,
        protected_spans: Optional[List[Tuple[int, int]]] = None
    ) -> List[RuleResult]:
        protected_spans = protected_spans or []
        if not rule.pattern:
            return []
        compiled = re.compile(rule.pattern)
        matches = [m for m in compiled.finditer(text) if not _match_in_protected(m, protected_spans)]
        results = []
        for m in matches:
            start, end = m.start(), m.end()
            num = m.group(1)
            prefix = text[max(0, start - 50):start]
            suffix = text[end:min(len(text), end + 50)]
            lower_prefix = prefix.lower()
            lower_suffix = suffix.lower()

            # 1. Timetable / calendar references (UniSC §1: Give 'week' an initial cap when referring to in-text)
            is_timetable = False
            if re.search(r'\b(?:due|submit|submitting|submitted|submission|closes?|closed|closing|opens?|opened|opening|finish|finishes|finished|finishing|complete|completes|completed|completing|start|starts|started|starting|deadline|census|timetable|schedule|scheduled)\b', lower_prefix):
                is_timetable = True
            elif re.search(r'\b(?:task|assignment|quiz|assessment|exam|test|session|webinar|tutorial|drop-in|workshop|class|meeting|break|holiday)\b', lower_prefix):
                is_timetable = True
            elif re.search(r'\b(?:by|before|after|until|during)\s+$', lower_prefix):
                is_timetable = True
            elif re.search(r'^\s*(?:session|live session|webinar|tutorial|drop-in|workshop|class|meeting|submission|deadline|break|holiday|census|timetable|schedule|quiz|assignment|task|assessment|exam|test|due|closes?|opens?)\b', lower_suffix):
                is_timetable = True

            if is_timetable:
                continue

            # 2. Clearly identified curriculum headings or explicit learning unit references
            is_heading_or_curriculum = False
            if re.match(r'^\s*Week\s*[-–—]?\s*\d+\s*(?:[:–—\-]|(?:overview|introduction|content|readings?|topics?|outcomes?|objectives?|materials?|summary|review|learning)\b)', text, re.IGNORECASE):
                is_heading_or_curriculum = True
            elif '-' in m.group(0):  # Week-3 compound
                is_heading_or_curriculum = True
            elif re.search(r'\b(?:examine|examined|cover|covered|explore|explored|study|studied|learn|learned|discuss|discussed|focus|presents?|introduces?|analysis|theory|form|concepts?|curriculum|syllabus)\b', lower_suffix):
                is_heading_or_curriculum = True
            elif re.search(r'\b(?:curriculum|course structure|module|unit|chapter)\b', lower_prefix):
                is_heading_or_curriculum = True

            target = f"Module {num}"
            original = m.group(0)
            if is_heading_or_curriculum and rule.auto_fix:
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    status="Auto-fixed",
                    message=rule.description or f"Applied fix for {rule.rule_id}",
                    original=original,
                    corrected=target,
                    category=rule.category,
                    severity=rule.severity,
                    char_start=start,
                    char_end=end
                ))
            else:
                # Ambiguous running prose: suggestion only, no auto-fix
                results.append(RuleResult(
                    rule_id=rule.rule_id,
                    status="Fail",
                    message=rule.description or f"Check if 'Week {num}' refers to a course Module (UniSC §1).",
                    original=original,
                    corrected="",
                    category=rule.category,
                    severity="Suggestion",
                    char_start=start,
                    char_end=end
                ))
        return results

    def _handle_unisc_points_not_marks(
        self, text: str, rule: RuleConfig,
        protected_spans: Optional[List[Tuple[int, int]]] = None
    ) -> List[RuleResult]:
        protected_spans = protected_spans or []
        if not rule.pattern:
            return []
        compiled = re.compile(rule.pattern)
        matches = [m for m in compiled.finditer(text) if not _match_in_protected(m, protected_spans)]
        results = []
        for m in matches:
            start, end = m.start(), m.end()
            prefix = text[max(0, start - 30):start]
            suffix = text[end:min(len(text), end + 30)]
            # If preceded by module/week/unit/chapter/section/part/item/step/stage/phase:
            if re.search(r'\b(?:module|week|unit|chapter|section|part|item|step|stage|phase)\s+$', prefix, re.IGNORECASE):
                continue
            # If followed by verb complements:
            if re.search(r'^\s+(?:a|an|the|this|that|their|its|our|his|her|another|new|significant|major|important|turning|clear|deliberate|milestone|shift|beginning|start|transition|departure|such)\b', suffix, re.IGNORECASE):
                continue
            results.append(RuleResult(
                rule_id=rule.rule_id,
                status="Auto-fixed" if rule.auto_fix else "Fail",
                message=rule.description or f"Applied check for {rule.rule_id}",
                original=m.group(0),
                corrected=rule.replacement if rule.auto_fix else "",
                category=rule.category,
                severity=rule.severity,
                char_start=start,
                char_end=end
            ))
        return results

    def process_paragraph(
        self, para: Paragraph, para_index: int = -1, dry_run: bool = False,
        skip_rules: Optional[Set[str]] = None
    ) -> List[RuleResult]:
        # Skip truly empty paragraphs
        if not para.text.strip():
            return []

        skip_rules = set(skip_rules or set())
        is_quote_para = (
            getattr(para, "is_quote", False) or
            getattr(para, "style_name", "").lower() in ["quote", "block quote", "blockquote", "extract", "quotation", "quotations"] or
            para.text.strip().startswith("<BQ>") or
            para.text.strip().startswith("<Extract>")
        )
        if is_quote_para:
            skip_rules.update(["SERIAL_COMMA", "SERIAL_COMMA_UNISC"])

        is_ref_para = (
            getattr(para, "is_reference", False) or
            getattr(para, "style_name", "").lower() in ["reference", "bibliography"]
        )
        if is_ref_para:
            skip_rules.update(["SERIAL_COMMA", "SERIAL_COMMA_UNISC", "JSD_NUMBER_SPELLING_1_9", "NUMBER_SPELLING_1_9"])

        results = []
        original_para_text = para.text
        current_para_text = para.text

        # Build protected spans once for this paragraph
        protected_spans = _get_protected_spans(para)

        exempt_storyboard_tables = bool(
            self.config_meta.get("exempt_storyboard_tables", False) or
            self.config_meta.get("exempt_storyboard_tables_directional", False)
        )

        for rule in self.rules:
            # Skip rules that are excluded for this pass
            if rule.rule_id in skip_rules:
                continue

            # Storyboard-table directional reference exemption (configurable, default: False)
            if exempt_storyboard_tables and getattr(para, "source", "").startswith("table:") and rule.rule_id == "UNISC_DIRECTIONAL_REFERENCE":
                continue
            # Route to custom handler if registered
            if rule.rule_id in self.custom_handlers:
                res_list = self.custom_handlers[rule.rule_id](
                    current_para_text, rule, protected_spans
                )
            else:
                res_list = self.execute_regex_rule(current_para_text, rule, protected_spans)

            for res in res_list:
                if res.status != "Pass":
                    # Validate against actual source to prevent structural boundary crossing
                    if res.char_start >= 0 and res.char_end > res.char_start:
                        is_valid, reason = para.validate_issue_against_source(
                            res.char_start, res.char_end, res.original
                        )
                        if not is_valid:
                            logger.debug("Discarding issue '%s' (Original: '%s'): %s", res.rule_id, res.original, reason)
                            continue

                    # Stamp unique fix_id and para_index for UI binding
                    res.fix_id = str(uuid.uuid4())
                    res.para_index = para_index
                    
                    if res.char_start >= 0 and not res.nav_context:
                        res.nav_context, res.nav_offset = para.compute_source_nav_context(res.char_start, res.char_end)
                        
                    results.append(res)

            if not dry_run:
                auto_fixes = [
                    r for r in res_list
                    if r.status == "Auto-fixed" and r.char_start >= 0 and r.char_end > r.char_start and r.corrected
                ]
                auto_fixes.sort(key=lambda x: x.char_start, reverse=True)
                for r in auto_fixes:
                    if current_para_text[r.char_start:r.char_end] == r.original:
                        current_para_text = (
                            current_para_text[:r.char_start] +
                            r.corrected +
                            current_para_text[r.char_end:]
                        )
                    elif r.original and r.original in current_para_text:
                        current_para_text = current_para_text.replace(r.original, r.corrected, 1)

                if auto_fixes:
                    protected_spans = _recompute_spans_for_text(para, current_para_text)

        # Remove inline structural checks from process_paragraph —
        # they are now handled by validate_document's state machine.

        # Write back only in live (non-dry-run) mode
        if not dry_run and current_para_text != original_para_text:
            if para.runs:
                para.runs[0].text = current_para_text
                for r in para.runs[1:]:
                    r.text = ""
            para.text = current_para_text

        return results

    def validate_document(
        self, dom: DocumentDOM, dry_run: bool = False, target_language: str = "uk",
        skip_rules: Optional[Set[str]] = None
    ) -> List[RuleResult]:
        """
        Iterate all paragraphs. Uses state-machine logic to detect
        abstract/keyword *content* paragraphs that follow their heading tags.
        """
        all_results = []
        active_skip_rules = set(skip_rules or set())

        if not self.config_meta.get("require_abstract", True):
            active_skip_rules.add("STRUCT_ABSTRACT_LENGTH")
        if not self.config_meta.get("require_keywords", True):
            active_skip_rules.add("STRUCT_KW_COUNT")

        # State flags for section detection
        next_is_abstract  = False
        next_is_keywords  = False
        abstract_para_idx = -1   # index of the content paragraph, not the heading
        keywords_para_idx = -1

        # Reference section detection to suppress narrative rules within bibliography
        ref_heading_idx = -1
        for i, p in enumerate(dom.raw_paragraphs):
            p_strip = p.text.strip().lower()
            if p_strip in ["references", "bibliography", "references and notes", "<ref>references"]:
                ref_heading_idx = i
                break
            if getattr(p, "is_heading", False) and "reference" in p_strip:
                ref_heading_idx = i
                break

        for idx, para in enumerate(dom.raw_paragraphs):
            text_strip = para.text.strip()

            # ── Detect headings for abstract / keywords ──────────────
            # Sage tags: "<Abs>Abstract" or just a plain "Abstract" heading
            # after which the content paragraph follows.
            is_abs_heading = (
                re.match(r'^<Abs>', text_strip, re.IGNORECASE) or
                re.match(r'^abstract$', text_strip, re.IGNORECASE)
            )
            is_kw_heading = (
                re.match(r'^<KW>', text_strip, re.IGNORECASE) or
                re.match(r'^keywords?\s*:', text_strip, re.IGNORECASE) or
                re.match(r'^keywords?$', text_strip, re.IGNORECASE)
            )

            if is_abs_heading:
                # The abstract *content* is the next non-empty paragraph
                next_is_abstract = True
                next_is_keywords = False
                # Also check: if the heading itself contains content after the tag
                # e.g. "<Abs>This paper explores..."
                inline = re.sub(r'^<Abs>', '', text_strip, flags=re.IGNORECASE).strip()
                if inline and inline.lower() not in ('abstract',):
                    # Content is inline — check it now
                    if "STRUCT_ABSTRACT_LENGTH" not in active_skip_rules:
                        word_count = len(inline.split())
                        abs_min = self.config_meta.get("abstract_min_words", 150)
                        abs_max = self.config_meta.get("abstract_max_words", 250)
                        if word_count > 0 and (word_count < abs_min or word_count > abs_max):
                            all_results.append(RuleResult(
                                rule_id="STRUCT_ABSTRACT_LENGTH",
                                status="Fail",
                                message=f"Abstract has {word_count} words (expected {abs_min}–{abs_max}).",
                                original=para.text,
                                corrected="",
                                fix_id=str(uuid.uuid4()),
                                para_index=idx,
                                category="Structure",
                                severity="Warning",
                                char_start=0,
                                char_end=len(para.text)
                            ))
                    next_is_abstract = False  # Already handled

            elif is_kw_heading:
                next_is_keywords  = True
                next_is_abstract  = False
                # Extract any inline keyword content after the tag/label.
                # Strip the opening tag, then strip the heading label word
                # (with or without colon, e.g. "Keywords:" or just "Keywords")
                inline = re.sub(r'^<KW>', '', text_strip, flags=re.IGNORECASE).strip()
                inline = re.sub(r'^keywords?\s*:?\s*', '', inline, flags=re.IGNORECASE).strip()
                # Strip closing tag if present
                inline = re.sub(r'</KW>\s*$', '', inline, flags=re.IGNORECASE).strip()
                # Only treat as inline keyword list if something meaningful remains
                # (i.e. it's not just the label word "Keywords" by itself)
                if inline:
                    self._check_keywords(inline, para, idx, all_results, skip_rules=active_skip_rules)
                    next_is_keywords = False

            elif next_is_abstract and text_strip:
                # This non-empty paragraph is the abstract body
                if "STRUCT_ABSTRACT_LENGTH" not in active_skip_rules:
                    word_count = len(text_strip.split())
                    abs_min = self.config_meta.get("abstract_min_words", 150)
                    abs_max = self.config_meta.get("abstract_max_words", 250)
                    if word_count > 0 and (word_count < abs_min or word_count > abs_max):
                        all_results.append(RuleResult(
                            rule_id="STRUCT_ABSTRACT_LENGTH",
                            status="Fail",
                            message=f"Abstract has {word_count} words (expected {abs_min}–{abs_max}).",
                            original=para.text,
                            corrected="",
                            fix_id=str(uuid.uuid4()),
                            para_index=idx,
                            category="Structure",
                            severity="Warning",
                            char_start=0,
                            char_end=len(para.text)
                        ))
                next_is_abstract = False

            elif next_is_keywords and text_strip:
                # This non-empty paragraph is the keywords body.
                # Strip any closing </KW> tag the author may have included.
                kw_content = re.sub(r'</KW>\s*$', '', text_strip, flags=re.IGNORECASE).strip()
                self._check_keywords(kw_content, para, idx, all_results, skip_rules=active_skip_rules)
                next_is_keywords = False

            # ── Run per-paragraph rules (skip SPELLING_UK for US mode) ──
            para_skips = set(active_skip_rules)
            if target_language == "us":
                para_skips.add("SPELLING_UK")
            # Suppress number spelling and serial comma rules within reference entries
            is_ref_para = (
                getattr(para, "is_reference", False) or
                (ref_heading_idx != -1 and idx > ref_heading_idx) or
                getattr(para, "style_name", "").lower() in ["reference", "bibliography"]
            )
            if is_ref_para:
                para_skips.update(["JSD_NUMBER_SPELLING_1_9", "NUMBER_SPELLING_1_9", "SERIAL_COMMA", "SERIAL_COMMA_UNISC"])
            results = self.process_paragraph(
                para, para_index=idx, dry_run=dry_run,
                skip_rules=para_skips
            )
            all_results.extend(results)

        return all_results

    def _check_keywords(
        self, kw_text: str, para: "Paragraph", idx: int, results: List[RuleResult],
        skip_rules: Optional[Set[str]] = None
    ) -> None:
        """Validate keyword list and append results."""
        # Strip closing tag and whitespace before processing
        kw_clean = re.sub(r'</KW>\s*$', '', kw_text, flags=re.IGNORECASE).strip()
        kw_list  = [k.strip() for k in kw_clean.split(',') if k.strip()]

        if kw_clean.endswith('.'):
            new_text = para.text.rstrip().rstrip('.')
            results.append(RuleResult(
                rule_id="STRUCT_KW_PERIOD",
                status="Auto-fixed",
                message="Keywords should not end with a period.",
                original=para.text,
                corrected=new_text,
                fix_id=str(uuid.uuid4()),
                para_index=idx,
                category="Formatting",
                severity="Warning",
                char_start=0,
                char_end=len(para.text)
            ))

        if "STRUCT_KW_COUNT" not in (skip_rules or set()) and (len(kw_list) < 4 or len(kw_list) > 8):
            results.append(RuleResult(
                rule_id="STRUCT_KW_COUNT",
                status="Fail",
                message=f"There are {len(kw_list)} keyword(s). Journal style requires 4–8 keywords.",
                original=para.text,
                corrected="",
                fix_id=str(uuid.uuid4()),
                para_index=idx,
                category="Formatting",
                severity="Warning",
                char_start=0,
                char_end=len(para.text)
            ))

    def apply_confirmed_fixes(
        self, dom: DocumentDOM, confirmed_results: List[RuleResult]
    ) -> None:
        """
        Apply only the user-accepted auto-fixes back into the DOM.
        Groups fixes by paragraph and applies them in rule order.
        Formatting (bold, italic, colour, etc.) is preserved because we operate
        at the run level via replace_text_in_paragraph_runs instead of
        overwriting runs[0] with the entire paragraph text.
        """
        # Import here to avoid a circular import at module load time
        from journal_engine.language.engine import replace_text_in_paragraph_runs

        fixes_by_para: Dict[int, List[RuleResult]] = {}
        for res in confirmed_results:
            if res.status == "Auto-fixed" and res.accepted and res.para_index >= 0:
                fixes_by_para.setdefault(res.para_index, []).append(res)

        for para_index, fixes in fixes_by_para.items():
            if para_index >= len(dom.raw_paragraphs):
                continue
            para = dom.raw_paragraphs[para_index]
            protected_spans = _get_protected_spans(para)

            for fix in fixes:
                # Never alter serial comma punctuation automatically without approved rule
                if fix.rule_id == "SERIAL_COMMA_UNISC":
                    continue

                rule = self.rule_map.get(fix.rule_id)
                if rule and rule.rule_id not in self.custom_handlers and rule.pattern and rule.replacement:
                    # Regex-based fix — apply at text level respecting protected spans
                    compiled = re.compile(rule.pattern)
                    new_text = _sub_unprotected(
                        compiled, rule.replacement, para.text, protected_spans
                    )
                    if new_text != para.text:
                        # Apply the text change run-by-run to preserve formatting.
                        # We find the changed substring and delegate to the run-aware helper.
                        # For simple 1:1 replacements we can determine original via the match.
                        for m in compiled.finditer(para.text):
                            if _match_in_protected(m, protected_spans):
                                continue
                            original_match = m.group(0)
                            try:
                                corrected_match = m.expand(rule.replacement)
                            except Exception:
                                corrected_match = rule.replacement
                            replace_text_in_paragraph_runs(para, original_match, corrected_match)
                            # Recompute protected spans after each mutation
                            protected_spans = _recompute_spans_for_text(para, para.text)
                elif fix.original and fix.corrected and fix.original != fix.corrected:
                    # Explicit original→corrected fix — use run-aware replacement
                    replace_text_in_paragraph_runs(para, fix.original, fix.corrected)
                    protected_spans = _recompute_spans_for_text(para, para.text)



def _sub_unprotected(
    pattern: re.Pattern,
    replacement: str,
    text: str,
    protected_spans: List[Tuple[int, int]]
) -> str:
    """
    Apply `pattern.sub(replacement)` only to matches that do NOT fall inside
    any of the protected_spans. Matches inside protected spans are left verbatim.
    """
    result = []
    last = 0
    for m in pattern.finditer(text):
        if _match_in_protected(m, protected_spans):
            # Leave protected region unchanged
            result.append(text[last:m.end()])
            last = m.end()
        else:
            result.append(text[last:m.start()])
            result.append(m.expand(replacement))
            last = m.end()
    result.append(text[last:])
    return "".join(result)
