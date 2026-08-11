import json
import re
import uuid
import os
from typing import List, Dict, Any, Callable, Optional, Tuple
from pydantic import BaseModel, Field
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


class RuleEngine:
    def __init__(self, config_path: str):
        self.config_path = config_path
        self.rules: List[RuleConfig] = self._load_rules(config_path)
        # Map rule_id → RuleConfig for quick look-up
        self.rule_map: Dict[str, RuleConfig] = {r.rule_id: r for r in self.rules}
        # Load top-level config keys (e.g. abstract word count thresholds)
        self.config_meta: Dict[str, Any] = self._load_config_meta(config_path)
        # No custom handlers — SPELLING_UK is now handled by LanguageEngine.SpellingHandler
        # which uses the full spelling.json word list + suffix rules
        self.custom_handlers: Dict[str, Callable] = {}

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
                category=rule.category, severity=rule.severity
            ))
        return results

    def process_paragraph(
        self, para: Paragraph, para_index: int = -1, dry_run: bool = False,
        skip_rules: set = None
    ) -> List[RuleResult]:
        # Skip truly empty paragraphs
        if not para.text.strip():
            return []

        skip_rules = skip_rules or set()
        results = []
        original_para_text = para.text
        current_para_text = para.text

        # Build protected spans once for this paragraph
        protected_spans = _get_protected_spans(para)

        for rule in self.rules:
            # Skip rules that are excluded for this pass
            if rule.rule_id in skip_rules:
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
                    # Stamp unique fix_id and para_index for UI binding
                    res.fix_id = str(uuid.uuid4())
                    res.para_index = para_index
                    results.append(res)

                    if res.status == "Auto-fixed" and not dry_run:
                        # Chain fixes: subsequent rules see already-corrected text
                        if res.original and res.corrected and res.original in current_para_text:
                            current_para_text = current_para_text.replace(res.original, res.corrected, 1)
                        # Recompute protected spans from the updated text using char offsets
                        # (run boundaries may shift after mutation; we re-derive from updated offset)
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
        self, dom: DocumentDOM, dry_run: bool = False, target_language: str = "uk"
    ) -> List[RuleResult]:
        """
        Iterate all paragraphs. Uses state-machine logic to detect
        abstract/keyword *content* paragraphs that follow their heading tags.
        """
        all_results = []

        # State flags for section detection
        next_is_abstract  = False
        next_is_keywords  = False
        abstract_para_idx = -1   # index of the content paragraph, not the heading
        keywords_para_idx = -1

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
                            severity="Warning"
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
                    self._check_keywords(inline, para, idx, all_results)
                    next_is_keywords = False

            elif next_is_abstract and text_strip:
                # This non-empty paragraph is the abstract body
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
                        severity="Warning"
                    ))
                next_is_abstract = False

            elif next_is_keywords and text_strip:
                # This non-empty paragraph is the keywords body.
                # Strip any closing </KW> tag the author may have included.
                kw_content = re.sub(r'</KW>\s*$', '', text_strip, flags=re.IGNORECASE).strip()
                self._check_keywords(kw_content, para, idx, all_results)
                next_is_keywords = False

            # ── Run per-paragraph rules (skip SPELLING_UK for US mode) ──
            results = self.process_paragraph(
                para, para_index=idx, dry_run=dry_run,
                skip_rules={"SPELLING_UK"} if target_language == "us" else set()
            )
            all_results.extend(results)

        return all_results

    def _check_keywords(
        self, kw_text: str, para: "Paragraph", idx: int, results: List[RuleResult]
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
                severity="Warning"
            ))

        if len(kw_list) < 4 or len(kw_list) > 8:
            results.append(RuleResult(
                rule_id="STRUCT_KW_COUNT",
                status="Fail",
                message=f"There are {len(kw_list)} keyword(s). Journal style requires 4–8 keywords.",
                original=para.text,
                corrected="",
                fix_id=str(uuid.uuid4()),
                para_index=idx,
                category="Formatting",
                severity="Warning"
            ))

    def apply_confirmed_fixes(
        self, dom: DocumentDOM, confirmed_results: List[RuleResult]
    ) -> None:
        """
        Apply only the user-accepted auto-fixes back into the DOM.
        Groups fixes by paragraph and applies them in rule order.
        """
        fixes_by_para: Dict[int, List[RuleResult]] = {}
        for res in confirmed_results:
            if res.status == "Auto-fixed" and res.accepted and res.para_index >= 0:
                fixes_by_para.setdefault(res.para_index, []).append(res)

        for para_index, fixes in fixes_by_para.items():
            if para_index >= len(dom.raw_paragraphs):
                continue
            para = dom.raw_paragraphs[para_index]
            current_text = para.text
            protected_spans = _get_protected_spans(para)

            for fix in fixes:
                rule = self.rule_map.get(fix.rule_id)
                if rule and rule.pattern:
                    compiled = re.compile(rule.pattern)
                    current_text = _sub_unprotected(
                        compiled, rule.replacement, current_text, protected_spans
                    )
                elif fix.corrected:
                    current_text = fix.corrected

            if current_text != para.text:
                if para.runs:
                    para.runs[0].text = current_text
                    for r in para.runs[1:]:
                        r.text = ""
                para.text = current_text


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
