import re
import uuid
from typing import List, Dict, Any, Tuple, Optional, Set
import json
import time
from journal_engine.rules.engine import RuleResult
from journal_engine.dom import Paragraph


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

# Suffix-level regex rules (applied AFTER explicit word lookups)
_UK_SUFFIX_RULES: List[Tuple[re.Pattern, str, str]] = [
    # -ise → -ize  (UK → US)  — catches words not in explicit dict
    (re.compile(r'\b(\w+?)ise\b', re.IGNORECASE), r'\1ize', "ise→ize"),
    # -yse → -yze
    (re.compile(r'\b(\w+?)yse\b', re.IGNORECASE), r'\1yze', "yse→yze"),
    # -our → -or  (already covered by explicit dict but suffix catches plurals/inflections)
    # Skipped — too many false positives (your, hour, flour, pour, tour, sour, pour…)
]

_US_SUFFIX_RULES: List[Tuple[re.Pattern, str, str]] = [
    # -ize → -ise  (US → UK)
    (re.compile(r'\b(\w+?)ize\b', re.IGNORECASE), r'\1ise', "ize→ise"),
    # -yze → -yse
    (re.compile(r'\b(\w+?)yze\b', re.IGNORECASE), r'\1yse', "yze→yse"),
]


class SpellingHandler(BaseHandler):
    def __init__(
        self,
        target_language: str,
        config: Dict[str, Any],
        protected_words: List[str],
        vocabulary_config: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(target_language, config)
        self.protected_words: Set[str] = set(w.lower() for w in protected_words)

        # Explicit word mappings from spelling.json
        src_key = "us_to_uk" if self.target_language in ("uk", "au") else "uk_to_us"
        self.mappings: Dict[str, str] = self.config.get(src_key, {})

        # Vocabulary mappings from vocabulary_rules.json (dialect differences)
        voc_key = "us_to_uk" if self.target_language in ("uk", "au") else "uk_to_us"
        self.vocabulary: Dict[str, str] = (vocabulary_config or {}).get(voc_key, {})

        # Precompile one pattern per word for performance
        self._compiled: List[Tuple[re.Pattern, str, str]] = []  # (pattern, replacement, source)
        for src, tgt in {**self.mappings, **self.vocabulary}.items():
            if src.lower() not in self.protected_words:
                pat = re.compile(r'\b' + re.escape(src) + r'\b', re.IGNORECASE)
                self._compiled.append((pat, tgt, "explicit"))

        # Suffix rules — only used when explicit dict didn't already catch the word
        self._suffix_rules = _UK_SUFFIX_RULES if self.target_language == "us" else _US_SUFFIX_RULES

        # Build a quick set of known source words for suffix-rule exclusion
        self._known_sources: Set[str] = set(k.lower() for k in self.mappings)

    def _make_result(self, original: str, corrected: str, rule_id: str = "LANG_SPELLING") -> RuleResult:
        return RuleResult(
            rule_id=rule_id,
            status="Auto-fixed",
            message=f"Spelling variant corrected: '{original}' → '{corrected}'",
            original=original,
            corrected=corrected,
            fix_id=str(uuid.uuid4()),
            category="Spelling",
            severity="Warning",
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

        # ── Phase 1: Explicit word-level replacements ──────────────────────
        for pattern, replacement, _ in self._compiled:
            matches = list(pattern.finditer(new_text))
            if not matches:
                continue
            unprotected = [
                m for m in matches
                if not _span_is_protected(m.start(), m.end(), protected_spans)
            ]
            if not unprotected:
                continue

            for m in unprotected:
                corrected_word = _preserve_case(m.group(0), replacement)
                results.append(self._make_result(m.group(0), corrected_word))

            if not dry_run:
                def _replacer(m, _r=replacement):
                    if _span_is_protected(m.start(), m.end(), protected_spans):
                        return m.group(0)
                    return _preserve_case(m.group(0), _r)
                new_text = pattern.sub(_replacer, new_text)

        # ── Phase 2: Suffix-based rules (catch words not in explicit dict) ──
        # We track which surface words were already fixed in Phase 1.
        already_fixed: Set[str] = {r.original.lower() for r in results}

        for suffix_pat, suffix_repl, suffix_desc in self._suffix_rules:
            for m in suffix_pat.finditer(new_text):
                word = m.group(0)
                word_lower = word.lower()

                # Skip if already fixed explicitly
                if word_lower in already_fixed:
                    continue
                # Skip protected spans
                if _span_is_protected(m.start(), m.end(), protected_spans):
                    continue
                # Skip -ise words that are mandatory -ise in all varieties
                if word_lower in _ISE_IZE_EXCEPTIONS:
                    continue
                # Skip words that are themselves the correct target-language form
                if word_lower in self._known_sources:
                    continue

                proposed = suffix_pat.sub(suffix_repl, word)
                if proposed.lower() != word_lower:
                    corrected_word = _preserve_case(word, proposed.lower())
                    results.append(self._make_result(word, corrected_word, "LANG_SPELLING_SUFFIX"))
                    already_fixed.add(word_lower)

        # Apply suffix fixes to new_text if in live mode
        if not dry_run and any(r.rule_id == "LANG_SPELLING_SUFFIX" for r in results):
            suffix_fixes = {r.original.lower(): r.corrected for r in results if r.rule_id == "LANG_SPELLING_SUFFIX"}

            def _suffix_replacer_factory(spans):
                def _suffix_replacer(m):
                    w = m.group(0)
                    wl = w.lower()
                    if _span_is_protected(m.start(), m.end(), spans):
                        return w
                    if wl in _ISE_IZE_EXCEPTIONS:
                        return w
                    if wl in suffix_fixes:
                        return _preserve_case(w, suffix_fixes[wl])
                    return w
                return _suffix_replacer

            for suffix_pat, suffix_repl, _ in self._suffix_rules:
                new_text = suffix_pat.sub(_suffix_replacer_factory(protected_spans), new_text)

        return new_text, results


# ─────────────────────────────────────────────────────────────────────────────
# GeneralSpellChecker — catches genuine typos (recieve, teh, accomodate…)
# ─────────────────────────────────────────────────────────────────────────────

class GeneralSpellChecker(BaseHandler):
    """
    Uses pyspellchecker to find genuine misspellings that are neither UK nor US
    variants of each other — e.g. 'recieve', 'accomodate', 'occured', 'teh'.
    Falls back silently if pyspellchecker is not installed.
    """

    def __init__(self, target_language: str, protected_words: List[str]):
        super().__init__(target_language, {})
        self.protected_words: Set[str] = set(w.lower() for w in protected_words)
        lang_code = "en" if target_language == "uk" else "en"
        try:
            from spellchecker import SpellChecker
            self.checker = SpellChecker(language=lang_code, distance=1)
            # Teach the checker about valid UK/US variants so it doesn't
            # flag them as errors (they are handled by SpellingHandler).
            self.checker.word_frequency.load_words([
                "colour", "colour", "favour", "labour", "behaviour", "centre",
                "metre", "litre", "travelled", "modelled", "jewellery",
                "defence", "offence", "licence", "programme", "catalogue",
                "organise", "realise", "analyse", "emphasise", "recognise",
                "color", "favor", "labor", "behavior", "center", "meter",
                "liter", "traveled", "modeled", "jewelry", "defense",
                "offense", "license", "program", "catalog", "organize",
                "realize", "analyze", "emphasize", "recognize",
            ])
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
            w = m.group(0).lower()
            if w in self.protected_words:
                continue
            words_to_check.append(m.group(0))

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
        if self.target_language == "au":
            lang_code = "en-AU"
        elif self.target_language == "uk":
            lang_code = "en-GB"
        else:
            lang_code = "en-US"
        try:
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

    def __init__(self, target_language: str, api_key: str):
        super().__init__(target_language, {})
        self.api_key = api_key
        self.model = None
        try:
            import google.generativeai as genai
            genai.configure(api_key=self.api_key)
            # Use gemini-1.5-flash for speed and cost efficiency
            self.model = genai.GenerativeModel('gemini-1.5-flash')
        except ImportError:
            print("google-generativeai not installed. GeminiLLMHandler disabled.")
        except Exception as e:
            print(f"Failed to initialize Gemini: {e}")

    def apply_batch(
        self,
        paragraphs: List[Paragraph],
        dry_run: bool = False,
    ) -> List[Tuple[Paragraph, List[RuleResult]]]:
        if not self.model or not paragraphs:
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
        
        # Batch processing: 10 paragraphs per request
        batch_size = 10
        for i in range(0, len(to_process), batch_size):
            batch = to_process[i:i + batch_size]
            
            # Construct JSON prompt
            prompt_data = []
            for p in batch:
                prompt_data.append({
                    "id": p.id,
                    "text": p.text
                })
            
            prompt = f"""
You are an expert academic editor for the Sage India Journal.
Your task is to review the following paragraphs and correct any advanced grammar, style, tone, or flow issues.
Ensure the text adheres to standard {self.target_language.upper()} English conventions.

Input JSON:
{json.dumps(prompt_data, indent=2)}

For each paragraph, if corrections are needed, provide the revised text and a brief explanation.
If no changes are needed, omit that paragraph from the output.
Your response MUST be a valid JSON array of objects with keys: "id", "revised_text", "explanation".
"""
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    response = self.model.generate_content(
                        prompt,
                        generation_config=genai.types.GenerationConfig(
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
                            
                            if pid and revised:
                                # Find original paragraph text
                                orig_para = next((p for p in batch if p.id == pid), None)
                                if orig_para and orig_para.text != revised:
                                    results_map[pid].append(RuleResult(
                                        rule_id="LANG_GEMINI_AI",
                                        status="Auto-fixed",
                                        message=f"AI Suggestion: {explanation}",
                                        original=orig_para.text,
                                        corrected=revised,
                                        fix_id=str(uuid.uuid4()),
                                        category="AI Suggestion",
                                        severity="Warning",
                                    ))
                    break # Success, break out of retry loop
                
                except Exception as e:
                    print(f"Gemini API error during batch {i}, attempt {attempt+1}: {e}")
                    if attempt < max_retries - 1:
                        # Wait longer on each retry to handle rate limits (e.g. 15 RPM)
                        time.sleep(10 * (attempt + 1))
                    else:
                        print(f"Skipping batch {i} after {max_retries} failed attempts.")
            
            # Add a small delay between batches to respect free tier rate limits (15 RPM)
            # 15 RPM = 1 request every 4 seconds.
            if i + batch_size < len(to_process):
                time.sleep(4)

        # Return results aligned with the original input list
        return [(p, results_map.get(p.id, [])) for p in paragraphs]
