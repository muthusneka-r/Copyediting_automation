import re
import uuid
import logging
from typing import List, Dict, Any, Tuple, Optional, Set
import json
import time
from journal_engine.rules.engine import RuleResult
from journal_engine.dom import Paragraph

logger = logging.getLogger(__name__)


try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:
    genai = None
    genai_types = None


# ─────────────────────────────────────────────────────────────────────────────
# Shared helpers
# ─────────────────────────────────────────────────────────────────────────────

def _build_protected_spans(para: Optional[Paragraph]) -> List[Tuple[int, int]]:
    """Return (start, end) char spans for all protected runs."""
    if not para:
        return []
    spans: List[Tuple[int, int]] = []
    offset = 0
    for run in para.runs:
        run_len = len(run.text)
        if run.is_protected or run.is_quote or run.is_url or run.is_citation:
            spans.append((offset, offset + run_len))
        offset += run_len
    return spans


def _span_is_protected(start: int, end: int, spans: List[Tuple[int, int]]) -> bool:
    return any(ps <= start and end <= pe for ps, pe in spans)


def _preserve_case(original: str, replacement: str) -> str:
    """Apply the same casing pattern from original onto replacement."""
    if original.isupper():
        return replacement.upper()
    if original.istitle():
        return replacement.title()
    # Mixed / lower — return replacement as-is (it is already lowercase in the dict)
    return replacement


# ─────────────────────────────────────────────────────────────────────────────
# Base
# ─────────────────────────────────────────────────────────────────────────────

class BaseHandler:
    def __init__(self, target_language: str, config: Dict[str, Any]):
        self.target_language = target_language.lower()
        self.config = config

    def apply(
        self,
        text: str,
        para: Optional[Paragraph] = None,
        dry_run: bool = False,
    ) -> Tuple[str, List[RuleResult]]:
        return text, []


# ─────────────────────────────────────────────────────────────────────────────
# SpellingHandler
# ─────────────────────────────────────────────────────────────────────────────

# -ise/-ize suffix pairs that are NOT in the explicit word list and need
# the generative suffix rule (applied via regex when the word is not
# explicitly listed so we don't double-count).
_ISE_IZE_EXCEPTIONS: Set[str] = {
    # words where -ise is mandatory in ALL English varieties
    "advertise", "advise", "apprise", "arise", "chastise", "circumcise",
    "comprise", "compromise", "demise", "despise", "devise", "disguise",
    "enterprise", "excise", "exercise", "exorcise", "franchise", "improvise",
    "incise", "premise", "promise", "revise", "supervise", "surmise",
    "televise", "surprise",
}

# The complete list of validated JSD/Oxford exception stems (which must always be -ise)
_ISE_EXCEPTION_STEMS: Set[str] = {
    "advertise", "advise", "apprise", "arise", "chastise", "circumcise",
    "comprise", "compromise", "demise", "despise", "devise", "disguise",
    "enterprise", "excise", "exercise", "exorcise", "franchise", "improvise",
    "incise", "premise", "promise", "revise", "supervise", "surmise",
    "televise", "surprise", "expertise", "mortise", "treatise"
}

def get_base_ise_ize(word: str) -> str:
    w = word.lower()
    # Remove common inflections to get the base form ending in ise/ize/yse/yze
    if w.endswith("isations") or w.endswith("izations"):
        return w[:-8] + "ise"
    if w.endswith("isation") or w.endswith("ization"):
        return w[:-7] + "ise"
    if w.endswith("isements") or w.endswith("izements"):
        return w[:-8] + "ise"
    if w.endswith("isement") or w.endswith("izement"):
        return w[:-7] + "ise"
    if w.endswith("ising") or w.endswith("izing"):
        return w[:-5] + "ise"
    if w.endswith("ised") or w.endswith("ized"):
        return w[:-4] + "ise"
    if w.endswith("ises") or w.endswith("izes"):
        return w[:-4] + "ise"
    if w.endswith("ise") or w.endswith("ize"):
        return w[:-3] + "ise"
        
    if w.endswith("ysations") or w.endswith("yzations"):
        return w[:-8] + "yse"
    if w.endswith("ysation") or w.endswith("yzation"):
        return w[:-7] + "yse"
    if w.endswith("ysing") or w.endswith("yzing"):
        return w[:-5] + "yse"
    if w.endswith("ysed") or w.endswith("yzed"):
        return w[:-4] + "yse"
    if w.endswith("yses") or w.endswith("yzes"):
        return w[:-4] + "yse"
    if w.endswith("yse") or w.endswith("yze"):
        return w[:-3] + "yse"
    return w


# Suffix-level regex rules (applied AFTER explicit word lookups)
_UK_SUFFIX_RULES: List[Tuple[re.Pattern, str, str]] = [
    # -ise → -ize  (UK → US)
    (re.compile(r'\b(\w+?)ise\b', re.IGNORECASE), r'\1ize', "ise→ize"),
    # -yse → -yze
    (re.compile(r'\b(\w+?)yse\b', re.IGNORECASE), r'\1yze', "yse→yze"),
]

_US_SUFFIX_RULES: List[Tuple[re.Pattern, str, str]] = [
    # -ize → -ise  (US → UK)
    (re.compile(r'\b(\w+?)ize\b', re.IGNORECASE), r'\1ise', "ize→ise"),
    # -yze → -yse
    (re.compile(r'\b(\w+?)yze\b', re.IGNORECASE), r'\1yse', "yze→yse"),
]

# Oxford Spelling (UK spelling 'z') rules for JSD Journal
_OXFORD_SUFFIX_RULES: List[Tuple[re.Pattern, str, str]] = [
    # -ise → -ize (UK/US -ise → -ize)
    (re.compile(r'\b(\w+?)ise\b', re.IGNORECASE), r'\1ize', "ise→ize"),
    # -yse → -yze (JSD uses analyze, paralyze)
    (re.compile(r'\b(\w+?)yse\b', re.IGNORECASE), r'\1yze', "yse→yze"),
]


class SpellingHandler(BaseHandler):
    def __init__(
        self,
        target_language: str,
        config: Dict[str, Any],
        protected_words: List[str],
        vocabulary_config: Optional[Dict[str, Any]] = None,
        profile: Optional[Dict[str, Any]] = None,
        llm_handler: Optional['GeminiLLMHandler'] = None,
    ):
        super().__init__(target_language, config)
        self.protected_words: Set[str] = set(w.lower() for w in protected_words)
        self.llm_handler = llm_handler

        # Load semantic ambiguous words
        import os
        from journal_engine.core.rules_db import get_configs_dir
        config_dir = os.path.join(get_configs_dir(), "language")
        self.ambiguous_words = set()
        try:
            with open(os.path.join(config_dir, "semantic_ambiguous.json"), "r", encoding="utf-8") as f:
                data = json.load(f)
                self.ambiguous_words = set(data.get("ambiguous_words", []))
        except Exception:
            self.ambiguous_words = {"check", "checks", "cheque", "cheques"}

        profile_lang = (profile or {}).get("language_variant", self.target_language).lower()
        is_jsd = (profile or {}).get("publisher") == "JSD Journal"
        self.is_oxford = "oxford" in profile_lang or is_jsd
        self.is_au = "au" in profile_lang
        self.is_uk = "gb" in profile_lang or "uk" in profile_lang or self.is_oxford
        self.is_us = "us" in profile_lang

        if self.is_oxford or self.is_uk or self.is_au:
            src_key = "us_to_uk"
            voc_key = "us_to_uk"
        else:
            src_key = "uk_to_us"
            voc_key = "uk_to_us"

        # Load explicit mappings from config
        self.mappings: Dict[str, str] = {}
        for k, v in self.config.get(src_key, {}).items():
            self.mappings[k] = v

        self.vocabulary: Dict[str, str] = {}
        for k, v in (vocabulary_config or {}).get(voc_key, {}).items():
            self.vocabulary[k] = v

        # For Oxford spelling (JSD), adjust mappings to support -ize/-yze but preserve general UK spellings
        if self.is_oxford:
            def is_ize_variant(uk_word: str, us_word: str) -> bool:
                return us_word.replace('iz', 'is').replace('yz', 'ys') == uk_word

            # 1. Remove any mappings that convert -ize to -ise (like organize -> organise or organizational -> organisational)
            keys_to_remove = []
            for k, v in self.mappings.items():
                k_l = k.lower()
                v_l = v.lower()
                if is_ize_variant(v_l, k_l):
                    keys_to_remove.append(k)
            for k in keys_to_remove:
                self.mappings.pop(k, None)

            # 2. Add mappings that convert -ise to -ize and -yse to -yze (like organise -> organize or organisational -> organizational)
            for k, v in self.config.get("uk_to_us", {}).items():
                k_l = k.lower()
                v_l = v.lower()
                if is_ize_variant(k_l, v_l):
                    base_form = get_base_ise_ize(k_l)
                    if base_form not in _ISE_EXCEPTION_STEMS:
                        self.mappings[k] = v

        # Precompile one pattern per word for performance
        self._compiled: List[Tuple[re.Pattern, str, str]] = []  # (pattern, replacement, source)
        
        # Load publisher-specific vocabulary if available
        publisher_name = (profile or {}).get("publisher", "").lower()
        if "unisc" in publisher_name or "risepoint" in publisher_name:
            import os, json
            from journal_engine.core.rules_db import get_configs_dir
            config_dir = os.path.join(get_configs_dir(), "language")
            unisc_vocab_path = os.path.join(config_dir, "unisc_vocabulary.json")
            if os.path.exists(unisc_vocab_path):
                try:
                    with open(unisc_vocab_path, "r", encoding="utf-8") as f:
                        unisc_data = json.load(f)
                        unisc_mappings = unisc_data.get("unisc", {})
                        unisc_protected = unisc_data.get("protected_words", [])
                        
                        # Publisher mappings override everything
                        self.vocabulary.update(unisc_mappings)
                        # Add publisher protected words
                        for w in unisc_protected:
                            self.protected_words.add(w.lower())
                except Exception as e:
                    logger.error(f"Failed to load unisc_vocabulary.json: {e}")

        # Combine all mappings
        combined_mappings = {**self.mappings, **self.vocabulary}
        for src, tgt in combined_mappings.items():
            if src.lower() not in self.protected_words:
                pat = re.compile(r'\b' + re.escape(src) + r'\b', re.IGNORECASE)
                self._compiled.append((pat, tgt, src))

        # Suffix rules completely disabled to prevent generic suffix heuristics
        self._suffix_rules = []

        # Build a quick set of known source words for suffix-rule exclusion
        self._known_sources: Set[str] = set(k.lower() for k in self.mappings)

        try:
            from spellchecker import SpellChecker
            self.spell_checker = SpellChecker(language="en")
        except ImportError:
            self.spell_checker = None

    def _make_result(self, original: str, corrected: str, rule_id: str = "LANG_SPELLING", char_start: int = -1, char_end: int = -1) -> RuleResult:
        return RuleResult(
            rule_id=rule_id,
            status="Auto-fixed",
            message=f"Spelling variant corrected: '{original}' → '{corrected}'",
            original=original,
            corrected=corrected,
            fix_id=str(uuid.uuid4()),
            category="Spelling",
            severity="Warning",
            char_start=char_start,
            char_end=char_end
        )

    def apply(
        self,
        text: str,
        para: Optional[Paragraph] = None,
        dry_run: bool = False,
    ) -> Tuple[str, List[RuleResult]]:
        results: List[RuleResult] = []
        new_text = text
        protected_spans = _build_protected_spans(para)

        is_oxford = self.is_oxford
        is_au = self.is_au
        is_uk = self.is_uk
        is_us = self.is_us

        # ── Phase 1: Explicit word-level replacements ──────────────────────
        for pattern, replacement, src in self._compiled:
            matches = list(pattern.finditer(new_text))
            if not matches:
                continue
            unprotected = [
                m for m in matches
                if not _span_is_protected(m.start(), m.end(), protected_spans)
            ]
            if not unprotected:
                continue

            is_ambiguous = src.lower() in self.ambiguous_words

            for m in unprotected:
                original_word = m.group(0)
                corrected_word = _preserve_case(original_word, replacement)
                
                if is_ambiguous:
                    if self.llm_handler:
                        # Extract context around the match
                        ctx_start = max(0, m.start() - 100)
                        ctx_end = min(len(new_text), m.end() + 100)
                        context_sentence = new_text[ctx_start:ctx_end]
                        
                        decision_dict = self.llm_handler.validate_semantic_variant(
                            original_word, corrected_word, context_sentence
                        )
                        decision = decision_dict.get("decision", "MANUAL_REVIEW")
                        
                        if decision == "KEEP":
                            continue
                        elif decision == "MANUAL_REVIEW":
                            res = self._make_result(original_word, corrected_word, char_start=m.start(), char_end=m.end())
                            res.status = "Fail"
                            res.message = f"Ambiguous context for '{original_word}'. Manual review required before replacing with '{corrected_word}'. Reason: {decision_dict.get('reason', '')}"
                            res.accepted = False
                            results.append(res)
                            continue
                        elif decision == "SUGGEST":
                            # Only allow the suggestion if it matches our deterministic dictionary mapping
                            if decision_dict.get("replacement", corrected_word).lower() == corrected_word.lower():
                                results.append(self._make_result(original_word, corrected_word, char_start=m.start(), char_end=m.end()))
                            else:
                                continue
                    else:
                        res = self._make_result(original_word, corrected_word, char_start=m.start(), char_end=m.end())
                        res.status = "Fail"
                        res.message = f"Ambiguous context for '{original_word}'. Manual review required (Gemini API not configured)."
                        res.accepted = False
                        results.append(res)
                        continue
                else:
                    results.append(self._make_result(original_word, corrected_word, char_start=m.start(), char_end=m.end()))

            if not dry_run:
                if is_ambiguous:
                    # We replace occurrences that were marked as "Auto-fixed"
                    auto_fixed_spans = [
                        (r.char_start, r.char_end, r.corrected) 
                        for r in results 
                        if r.status == "Auto-fixed" and r.original.lower() == src.lower()
                        and r.char_start >= 0 and r.char_end >= 0
                    ]
                    # We can't safely use pattern.sub if we have mixed decisions.
                    auto_fixed_spans.sort(key=lambda x: x[0], reverse=True)
                    for start_idx, end_idx, corr in auto_fixed_spans:
                        new_text = new_text[:start_idx] + corr + new_text[end_idx:]
                else:
                    def _replacer(m, _r=replacement):
                        if _span_is_protected(m.start(), m.end(), protected_spans):
                            return m.group(0)
                        return _preserve_case(m.group(0), _r)
                    new_text = pattern.sub(_replacer, new_text)

        # ── Phase 2: Suffix-based rules — INTENTIONALLY ABSENT ──────────────
        #
        # Regional spelling corrections are determined ONLY by the explicit
        # source→target mappings loaded from spelling.json for the active
        # profile (Phase 1 above).  Generic suffix synthesis (ise↔ize,
        # yse↔yze string replacement) has been removed because it produces
        # false variants for words such as:
        #   precise  → precize   (WRONG — not a valid word)
        #   expertise → expertize (WRONG — not a valid word)
        #
        # If a word has no explicit mapping for the active profile, no
        # regional spelling suggestion is generated.  The correct fix for
        # a missing word is to add it to spelling.json, not to introduce
        # a generic heuristic.
        #
        # self._suffix_rules is kept empty (set in __init__) so that this
        # loop is a no-op even if code is added around it in future.
        for _suffix_pat, _suffix_desc in self._suffix_rules:  # always empty
            pass  # pragma: no cover

        return new_text, results


# ─────────────────────────────────────────────────────────────────────────────
# GeneralSpellChecker — catches genuine typos (recieve, teh, accomodate…)
# ─────────────────────────────────────────────────────────────────────────────

class GeneralSpellChecker(BaseHandler):
    """
    Uses pyspellchecker to find genuine misspellings that are neither UK nor US
    variants of each other — e.g. 'recieve', 'accomodate', 'occured', 'teh'.
    Falls back silently if pyspellchecker is not installed.

    To avoid false positives, the checker pre-loads ALL words from both sides
    of both mapping directions in spelling.json.  This means every valid UK,
    US, and AU variant is treated as a known word, preventing false flags such
    as 'organisational → organizational' or 'specialised → specialized'.
    All-uppercase tokens (acronyms such as UNESCO, WHO, NATO) are skipped
    entirely before being sent to pyspellchecker.
    """

    def __init__(
        self,
        target_language: str,
        protected_words: List[str],
        spelling_config: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(target_language, {})
        self.protected_words: Set[str] = set(w.lower() for w in protected_words)
        lang_code = "en"
        try:
            from spellchecker import SpellChecker
            self.checker = SpellChecker(language=lang_code, distance=1)

            # Build the comprehensive set of valid regional words to teach the
            # checker.  We pull every key and every value from both mapping
            # directions in spelling.json so that valid UK, US, and AU variants
            # are never marked as unknown by pyspellchecker.
            #
            # Why this is necessary: pyspellchecker ships with an American
            # English corpus.  UK/AU forms such as 'organisational', 'colour',
            # 'specialised' are absent or rare in that corpus, causing
            # pyspellchecker to flag them as misspelled and suggest their US
            # equivalents (e.g. 'organisational → organizational').  Teaching
            # the checker about these words is the correct fix; adding them as
            # individual exceptions would create an ever-growing patch list.
            regional_words: List[str] = []
            if spelling_config:
                for section in ("uk_to_us", "us_to_uk"):
                    mapping = spelling_config.get(section, {})
                    for src, tgt in mapping.items():
                        regional_words.append(src.lower())
                        regional_words.append(tgt.lower())
            else:
                # Minimal hardcoded fallback (kept for backward compatibility
                # when spelling_config is not supplied).
                regional_words = [
                    "colour", "favour", "labour", "behaviour", "centre",
                    "metre", "litre", "travelled", "modelled", "jewellery",
                    "defence", "offence", "licence", "programme", "catalogue",
                    "organise", "realise", "analyse", "emphasise", "recognise",
                    "color", "favor", "labor", "behavior", "center", "meter",
                    "liter", "traveled", "modeled", "jewelry", "defense",
                    "offense", "license", "program", "catalog", "organize",
                    "realize", "analyze", "emphasize", "recognize",
                ]

            if regional_words:
                self.checker.word_frequency.load_words(regional_words)

        except Exception as e:
            print(f"GeneralSpellChecker disabled: {e}")
            self.checker = None

    def apply(
        self,
        text: str,
        para: Optional[Paragraph] = None,
        dry_run: bool = False,
    ) -> Tuple[str, List[RuleResult]]:
        if not self.checker:
            return text, []

        protected_spans = _build_protected_spans(para)
        results: List[RuleResult] = []
        new_text = text

        # Tokenise — only alphabetic words of length ≥ 4 (avoids noise on short tokens)
        word_pattern = re.compile(r'\b[a-zA-Z]{4,}\b')

        # Collect all candidate misspelled words
        words_to_check: List[str] = []
        for m in word_pattern.finditer(text):
            if _span_is_protected(m.start(), m.end(), protected_spans):
                continue
            word_raw = m.group(0)
            # GUARD: Skip all-uppercase tokens.  These are acronyms, initialisms,
            # or abbreviations (UNESCO, WHO, NATO, UNDP, AIDS …).  pyspellchecker
            # lowercases them before lookup and will suggest wrong corrections
            # because acronyms are rarely in its corpus.  Regional spelling
            # of acronyms is not within scope of GeneralSpellChecker.
            if word_raw.isupper():
                continue
            w = word_raw.lower()
            if w in self.protected_words:
                continue
            words_to_check.append(word_raw)

        if not words_to_check:
            return text, []

        misspelled = self.checker.unknown(words_to_check)

        for m in word_pattern.finditer(text):
            if _span_is_protected(m.start(), m.end(), protected_spans):
                continue
            word = m.group(0)
            if word.lower() not in {w.lower() for w in misspelled}:
                continue

            candidates = self.checker.candidates(word.lower())
            if not candidates:
                continue
            correction = self.checker.correction(word.lower())
            if correction and correction != word.lower():
                # GUARD: Only surface the correction if it is a confirmed known
                # word in pyspellchecker's frequency dictionary.  correction()
                # can return a candidate that was chosen by edit-distance alone
                # and is not itself a real word.  Uncertain → no suggestion.
                # No frequency threshold is applied: rare but valid academic
                # words must not be rejected because of low corpus frequency.
                if correction not in self.checker.word_frequency:
                    continue
                corrected = _preserve_case(word, correction)
                results.append(RuleResult(
                    rule_id="LANG_TYPO",
                    status="Auto-fixed",
                    message=f"Likely typo detected: '{word}' → '{corrected}'",
                    original=word,
                    corrected=corrected,
                    fix_id=str(uuid.uuid4()),
                    category="Spelling",
                    severity="Error",
                    char_start=m.start(),
                    char_end=m.end()
                ))

        if not dry_run and results:
            fixed_map = {r.original.lower(): r.corrected for r in results}
            def _typo_replacer(m):
                w = m.group(0)
                if _span_is_protected(m.start(), m.end(), protected_spans):
                    return w
                return fixed_map.get(w.lower(), w)
            new_text = word_pattern.sub(_typo_replacer, new_text)

        return new_text, results


# ─────────────────────────────────────────────────────────────────────────────
# GrammarHandler
# ─────────────────────────────────────────────────────────────────────────────

class GrammarHandler(BaseHandler):
    def __init__(self, target_language: str, config: Dict[str, Any]):
        super().__init__(target_language, config)
        try:
            # Map internal engine codes to language_tool_python codes
            tl = target_language.lower()
            if "uk" in tl or "gb" in tl or "oxford" in tl:
                lang_code = "en-GB"
            elif "au" in tl or "macquarie" in tl:
                lang_code = "en-AU"
            else:
                lang_code = "en-US"
            import language_tool_python
            self.tool = language_tool_python.LanguageTool(lang_code)
        except Exception as e:
            print(f"Failed to initialize LanguageTool: {e}")
            self.tool = None

    def apply(
        self,
        text: str,
        para: Optional[Paragraph] = None,
        dry_run: bool = False,
    ) -> Tuple[str, List[RuleResult]]:
        if not self.tool:
            return text, []

        results: List[RuleResult] = []
        try:
            matches = self.tool.check(text)
            new_text = text
            protected_spans = _build_protected_spans(para)

            unprotected_matches = [
                match for match in matches
                if not _span_is_protected(
                    match.offset, match.offset + match.error_length, protected_spans
                )
            ]

            if unprotected_matches:
                if not dry_run:
                    new_text = self.tool.correct(text)

                for match in unprotected_matches:
                    corrected_word = match.replacements[0] if match.replacements else "N/A"
                    results.append(RuleResult(
                        rule_id=f"LANG_GRAMMAR_{match.rule_id}",
                        status="Auto-fixed",
                        message=match.message,
                        original=text[match.offset:match.offset + match.error_length],
                        corrected=corrected_word,
                        fix_id=str(uuid.uuid4()),
                        category="Grammar",
                        severity="Warning",
                        char_start=match.offset,
                        char_end=match.offset + match.error_length
                    ))

        except Exception as e:
            print(f"LanguageTool error during processing: {e}")
            return text, []
            
        return new_text, results

# ─────────────────────────────────────────────────────────────────────────────
# GeminiLLMHandler
# ─────────────────────────────────────────────────────────────────────────────

class GeminiLLMHandler(BaseHandler):
    """
    Uses the Gemini API to detect advanced grammar, flow, and stylistic issues.
    To respect rate limits (e.g., 15 RPM for free tier), this handler provides
    an apply_batch method to process multiple paragraphs in a single API call.
    """

    def __init__(
        self,
        target_language: str,
        api_key: str,
        profile: Optional[Dict[str, Any]] = None,
        document_id: Optional[str] = None,
        condition_version: str = "2.0-flash-clarity-v1",
    ):
        super().__init__(target_language, {})
        self.api_key = api_key
        self.profile = profile or {}
        self.client = None
        self.document_id = document_id
        self.condition_version = condition_version
        self.is_si_jsd = self.profile.get("publisher") in ("JSD Journal", "Sage India")
        if genai:
            try:
                self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                print(f"Failed to initialize Gemini client: {e}")
        else:
            print("google-genai not installed. GeminiLLMHandler disabled.")

    def validate_semantic_variant(self, word: str, target_variant: str, context_sentence: str) -> Dict[str, Any]:
        """
        Query Gemini to disambiguate semantic spelling pairs.
        Returns a dict with keys: decision (KEEP|SUGGEST|MANUAL_REVIEW), confidence, replacement, reason.
        On API failure, returns decision=MANUAL_REVIEW with reason starting with '[API_FAILURE]'
        so callers can distinguish this from a genuine Gemini ambiguity decision.
        """
        if getattr(self, 'client', None) is None:
            return {
                "decision": "MANUAL_REVIEW",
                "confidence": 0,
                "reason": "[API_FAILURE] Gemini client not initialised (no API key provided)."
            }

        _MODEL = "gemini-2.0-flash"
        condition_id = "SEMANTIC_SPELLING_VALIDATION"
        item_id = f"sem_{word}_{target_variant}"
        cached_result = None

        if self.document_id:
            try:
                from journal_engine.tracking.tracker import AnalysisTracker, compute_content_hash
                c_map, _ = AnalysisTracker.lookup_cached_records(
                    document_id=self.document_id,
                    items=[{"id": item_id, "text": context_sentence}],
                    condition_id=condition_id,
                    condition_version=self.condition_version,
                )
                if item_id in c_map and c_map[item_id]:
                    # Returns cached decision dictionary stored in result
                    cached_val = c_map[item_id]
                    if isinstance(cached_val, dict):
                        return cached_val
                    elif isinstance(cached_val, list) and len(cached_val) > 0:
                        return cached_val[0]
            except Exception as e:
                logger.debug("Semantic validation cache lookup failed: %s", e)

        prompt = f"""
You are an expert copy editor checking regional spelling variants.
The user is considering replacing the word "{word}" with its regional variant "{target_variant}".
However, these words can have different meanings in some contexts (e.g. check = verify, cheque = bank payment).

Target Profile: {json.dumps(self.profile)}
Context string: "{context_sentence}"

Decide if the replacement is semantically correct for this context.
Return JSON with:
- "decision": "KEEP" (meaning of original word does not support the variant), "SUGGEST" (meaning supports the variant), or "MANUAL_REVIEW" (ambiguous/unclear)
- "confidence": 0.0 to 1.0
- "replacement": "{target_variant}" if SUGGEST, else null
- "reason": concise explanation

JSON FORMAT ONLY. Do not invent replacements, only validate the target.
"""

        try:
            response = self.client.models.generate_content(
                model=_MODEL,
                contents=prompt,
                config=genai_types.GenerateContentConfig(
                    response_mime_type="application/json",
                )
            )
            raw_text = response.text.strip()
            # The SDK sometimes wraps JSON in a markdown block even with application/json
            if raw_text.startswith("```json"):
                raw_text = raw_text.replace("```json", "", 1).replace("```", "").strip()
            elif raw_text.startswith("```"):
                raw_text = raw_text.replace("```", "", 1).replace("```", "").strip()
            parsed = json.loads(raw_text)

            if self.document_id and parsed.get("decision") in ("KEEP", "SUGGEST", "MANUAL_REVIEW"):
                try:
                    from journal_engine.tracking.tracker import AnalysisTracker
                    AnalysisTracker.record_completed_batch(
                        document_id=self.document_id,
                        batch_items=[{"id": item_id, "text": context_sentence}],
                        results_by_id={item_id: [parsed]},
                        condition_id=condition_id,
                        condition_version=self.condition_version,
                        model_name=_MODEL,
                    )
                except Exception as e:
                    logger.debug("Failed to record semantic validation result: %s", e)

            return parsed
        except Exception as e:
            error_class = e.__class__.__name__
            status_code = getattr(e, "code", "N/A")
            api_message = getattr(e, "message", str(e))
            logger.warning(
                "Gemini semantic validation failed [%s] HTTP=%s model=%s key_set=%s: %s",
                error_class, status_code, _MODEL, bool(self.api_key), api_message
            )
            return {
                "decision": "MANUAL_REVIEW",
                "confidence": 0,
                "reason": f"[API_FAILURE] {error_class}: {api_message}"
            }

    def apply_batch(
        self,
        paragraphs: List[Paragraph],
        dry_run: bool = False,
    ) -> List[Tuple[Paragraph, List[RuleResult]]]:
        if getattr(self, 'client', None) is None or not paragraphs:
            return [(p, []) for p in paragraphs]

        # Filter out paragraphs that are entirely protected or too short to need AI review
        to_process = []
        for p in paragraphs:
            text = p.text.strip()
            if not text or len(text.split()) < 4:
                continue
            # If all runs are protected, skip
            if all(r.is_protected or r.is_quote or r.is_url or r.is_citation for r in p.runs if r.text.strip()):
                continue
            to_process.append(p)

        if not to_process:
            return [(p, []) for p in paragraphs]

        results_map: Dict[str, List[RuleResult]] = {p.id: [] for p in paragraphs}
        condition_id = "GEMINI_CLARITY_REVIEW"
        missing_paragraphs: List[Paragraph] = []

        # 1. Check cache for items if document_id is provided
        if self.document_id:
            try:
                from journal_engine.tracking.tracker import AnalysisTracker
                items = [{"id": p.id, "text": p.text} for p in to_process]
                cached_map, missing_items = AnalysisTracker.lookup_cached_records(
                    document_id=self.document_id,
                    items=items,
                    condition_id=condition_id,
                    condition_version=self.condition_version,
                )
                missing_ids = {m["id"] for m in missing_items}
                missing_paragraphs = [p for p in to_process if p.id in missing_ids]

                # Populate results_map from cached results
                for pid, cached_results_list in cached_map.items():
                    for res_data in cached_results_list:
                        results_map[pid].append(RuleResult(**res_data))
                logger.info(
                    "AnalysisTracker: Reused %d cached paragraphs, %d remaining to analyze",
                    len(cached_map), len(missing_paragraphs)
                )
            except Exception as e:
                logger.warning("AnalysisTracker lookup failed in apply_batch: %s", e)
                missing_paragraphs = to_process
        else:
            missing_paragraphs = to_process

        if not missing_paragraphs:
            return [(p, results_map.get(p.id, [])) for p in paragraphs]

        # Batch processing: 10 paragraphs per request
        batch_size = 10
        for i in range(0, len(missing_paragraphs), batch_size):
            batch = missing_paragraphs[i:i + batch_size]
            
            # Construct JSON prompt
            prompt_data = []
            for p in batch:
                prompt_data.append({
                    "id": p.id,
                    "text": p.text
                })
            
            prompt = f"""
You are an expert copy editor and academic writing advisor. Your task is to perform a Semantic & Clarity Review along with standard copy-editing corrections on the input paragraphs.

STYLE PROFILE & CONVENTIONS:
- Target Language Variant: {self.target_language}
- Publisher/Profile Details: {json.dumps(self.profile)}

CRITICAL EDITING POLICY:
1. COPY-EDITING ONLY — NO REWRITING: You must preserve the author's original voice, style, sentence order, and intent. Never paraphrase, restructure sentences/paragraphs, or rewrite for "readability" or "better flow".
2. NO DISAGREEMENT/FACT-CHECKING: Do NOT alter scientific claims simply because they appear unusual, disagree with general knowledge, or seem incorrect. Do NOT attempt to verify scientific facts.
3. UNUSUAL BUT VALID TEXT: If a sentence is unusual but grammatically and semantically understandable, DO NOT flag or edit it.
4. CONFIDENCE HANDLING:
   - High Confidence (Straightforward Grammar/Spelling Errors): Make minimal corrections (e.g., "results shows" -> "results show"). Return these as copy-editing corrections with revised text.
   - Low/Medium Confidence (Ambiguous, unclear pronoun/references, incomplete, or internally contradictory text): Do NOT guess the meaning or rewrite the text. Instead, generate an Author Query.

TYPES OF SEMANTIC/CLARITY ISSUES (Return as AUTHOR_QUERY):
- "INCOMPLETE_SENTENCE": Fragmented clauses missing a main clause (e.g., "Because the finite-volume method provides a conservative solution.").
- "UNCLEAR_REFERENCE": Ambiguous pronouns or references where the referent is unclear (e.g., "applied to this, which improved the result" where "this" is ambiguous).
- "DISCREPANCY": Internal contradictions or discrepancies within the paragraph (e.g., "The method is independent of mesh resolution. Its accuracy strongly depends on mesh resolution.").
- "UNCLEAR_MEANING": Semantically incoherent text, missing necessary context, or text impossible to interpret confidently without author clarification.

Output Format:
Your response MUST be a valid JSON array of objects.
For each paragraph, if copy-editing corrections are made:
- "id": paragraph ID
- "revised_text": revised paragraph text (containing ONLY permitted minimal corrections, preserving original sentence structure/voice)
- "explanation": brief explanation of corrections
- "author_query_type": null

If an Author Query is needed (incomplete sentence, unclear meaning, discrepancy, or unclear reference):
- "id": paragraph ID
- "revised_text": null
- "explanation": The exact query message addressed politely to the author.
- "author_query_type": One of "INCOMPLETE_SENTENCE", "UNCLEAR_REFERENCE", "DISCREPANCY", "UNCLEAR_MEANING", "MISSING_INFORMATION"

If no changes are needed, omit that paragraph from the output.

Input JSON:
{json.dumps(prompt_data, indent=2)}
"""
            max_retries = 3
            batch_success = False
            for attempt in range(max_retries):
                try:
                    response = self.client.models.generate_content(
                        model='gemini-2.0-flash',
                        contents=prompt,
                        config=genai_types.GenerateContentConfig(
                            response_mime_type="application/json",
                        )
                    )
                    
                    response_text = response.text.strip()
                    
                    if response_text:
                        corrections = json.loads(response_text)
                        for correction in corrections:
                            pid = correction.get("id")
                            revised = correction.get("revised_text")
                            explanation = correction.get("explanation")
                            aq_type = correction.get("author_query_type")
                            
                            orig_para = next((p for p in batch if p.id == pid), None)
                            if not orig_para:
                                continue
                                
                            is_aq = False
                            if aq_type:
                                aq_type_upper = str(aq_type).upper().strip()
                                valid_types = ["UNCLEAR_MEANING", "INCOMPLETE_SENTENCE", "MISSING_INFORMATION", "DISCREPANCY", "UNCLEAR_REFERENCE"]
                                if aq_type_upper in valid_types:
                                    is_aq = True
                                    aq_type = aq_type_upper
                            
                            if is_aq:
                                # Generate Author Query
                                results_map[pid].append(RuleResult(
                                    rule_id="AUTHOR_QUERY",
                                    status="Fail",
                                    message=f"[{aq_type}] {explanation}",
                                    original=orig_para.text,
                                    corrected="",
                                    fix_id=str(uuid.uuid4()),
                                    category="Author Query",
                                    severity="Warning",
                                    accepted=False,
                                    char_start=0,
                                    char_end=len(orig_para.text)
                                ))
                            elif revised and orig_para.text != revised:
                                results_map[pid].append(RuleResult(
                                    rule_id="LANG_GEMINI_AI",
                                    status="Auto-fixed",
                                    message=f"AI Suggestion: {explanation}",
                                    original=orig_para.text,
                                    corrected=revised,
                                    fix_id=str(uuid.uuid4()),
                                    category="AI Suggestion",
                                    severity="Warning",
                                    char_start=0,
                                    char_end=len(orig_para.text)
                                ))

                    # Persist completed batch immediately
                    if self.document_id:
                        try:
                            from journal_engine.tracking.tracker import AnalysisTracker
                            batch_items = [{"id": p.id, "text": p.text} for p in batch]
                            results_by_id = {
                                p.id: [r.model_dump() if hasattr(r, "model_dump") else r.dict() for r in results_map[p.id]]
                                for p in batch
                            }
                            AnalysisTracker.record_completed_batch(
                                document_id=self.document_id,
                                batch_items=batch_items,
                                results_by_id=results_by_id,
                                condition_id=condition_id,
                                condition_version=self.condition_version,
                                model_name='gemini-2.0-flash',
                            )
                        except Exception as e:
                            logger.error("Failed to record completed batch in AnalysisTracker: %s", e)

                    batch_success = True
                    break # Success, break out of retry loop
                
                except Exception as e:
                    error_class = e.__class__.__name__
                    status_code = getattr(e, "code", "N/A")
                    api_message = getattr(e, "message", str(e))
                    logger.warning(
                        "Gemini batch error (batch=%d attempt=%d/%d) [%s] HTTP=%s key_set=%s: %s",
                        i, attempt + 1, max_retries,
                        error_class, status_code, bool(self.api_key), api_message
                    )
                    if attempt < max_retries - 1:
                        # Back-off: respect free-tier 15 RPM limit
                        time.sleep(10 * (attempt + 1))
                    else:
                        logger.error(
                            "Gemini batch %d skipped after %d failed attempts.", i, max_retries
                        )
                        if self.document_id:
                            try:
                                from journal_engine.tracking.tracker import AnalysisTracker
                                for p in batch:
                                    AnalysisTracker.record_failure(
                                        document_id=self.document_id,
                                        item_id=p.id,
                                        item_text=p.text,
                                        condition_id=condition_id,
                                        condition_version=self.condition_version,
                                        error_msg=f"{error_class}: {api_message}",
                                        model_name='gemini-2.0-flash'
                                    )
                            except Exception as err:
                                logger.error("Failed to record batch failure: %s", err)
            
            # Add a small delay between batches to respect free tier rate limits (15 RPM)
            # 15 RPM = 1 request every 4 seconds.
            if i + batch_size < len(missing_paragraphs):
                time.sleep(4)

        # Return results aligned with the original input list
        return [(p, results_map.get(p.id, [])) for p in paragraphs]
