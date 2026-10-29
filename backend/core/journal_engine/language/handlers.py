import os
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


import difflib

# Module-level spell checker instance for typo vs distinct-word validation
_GLOBAL_SPELL_CHECKER = None

def _get_spell_checker():
    global _GLOBAL_SPELL_CHECKER
    if _GLOBAL_SPELL_CHECKER is None:
        try:
            from spellchecker import SpellChecker
            _GLOBAL_SPELL_CHECKER = SpellChecker(language="en", distance=1)
        except Exception:
            _GLOBAL_SPELL_CHECKER = False
    return _GLOBAL_SPELL_CHECKER


# Known high-risk homoglyphs, paronyms, and confusables with different lexical meanings.
# High string similarity (>= 0.72) between these words must NEVER be accepted as a typo fix.
CONFUSABLE_WORD_PAIRS = {
    frozenset({"patient", "patent"}),
    frozenset({"affect", "effect"}),
    frozenset({"adverse", "averse"}),
    frozenset({"casual", "causal"}),
    frozenset({"trial", "trail"}),
    frozenset({"discrete", "discreet"}),
    frozenset({"principal", "principle"}),
    frozenset({"moral", "morale"}),
    frozenset({"complement", "compliment"}),
    frozenset({"precede", "proceed"}),
    frozenset({"eligible", "illegible"}),
    frozenset({"access", "excess"}),
    frozenset({"accept", "except"}),
    frozenset({"adopt", "adapt"}),
    frozenset({"allusion", "illusion"}),
    frozenset({"elicit", "illicit"}),
    frozenset({"eminent", "imminent"}),
    frozenset({"perspective", "prospective"}),
    frozenset({"respectfully", "respectively"}),
    frozenset({"censor", "sensor"}),
    frozenset({"stationary", "stationery"}),
    frozenset({"capital", "capitol"}),
    frozenset({"assure", "ensure"}),
    frozenset({"ensure", "insure"}),
    frozenset({"counsel", "council"}),
}

# Anatomical, physiological, biochemical, and dimensional prefix oppositions.
# Substituting one for another fundamentally alters diagnoses or scientific mechanisms.
PREFIX_OPPOSITIONS = [
    ("hyper", "hypo"),
    ("micro", "macro"),
    ("intra", "inter"),
    ("intra", "extra"),
    ("endo", "exo"),
    ("pre", "post"),
    ("ante", "post"),
    ("super", "sub"),
    ("supra", "infra"),
    ("pro", "anti"),
    ("homo", "hetero"),
    ("poly", "mono"),
    ("afferent", "efferent"),
]

# Closed-class function words that carry heavy semantic / logical load.
# Substituting these alters quantifiers, inclusion/exclusion, certainty, or temporal sequence.
SEMANTIC_FUNCTION_WORDS = {
    "all", "every", "each", "both", "either", "neither", "none", "no", "some", "any", "few", "fewer",
    "many", "several", "much", "most", "with", "without", "including", "excluding", "except",
    "may", "might", "could", "can", "must", "will", "shall", "should", "would",
    "before", "after", "prior", "post", "during", "since", "until", "while",
    "more", "less", "greater", "lesser", "above", "below", "over", "under"
}

IRREGULAR_FORMS = [
    {"see", "saw", "seen", "seeing", "sees"},
    {"go", "went", "gone", "going", "goes"},
    {"be", "was", "were", "been", "being", "is", "am", "are"},
    {"have", "has", "had", "having"},
    {"do", "does", "did", "done", "doing"},
    {"show", "showed", "shown", "showing", "shows"},
    {"take", "took", "taken", "taking", "takes"},
    {"make", "made", "making", "makes"},
    {"find", "found", "finding", "finds"},
    {"give", "gave", "given", "giving", "gives"},
    {"datum", "data"},
    {"criterion", "criteria"},
    {"phenomenon", "phenomena"},
    {"analysis", "analyses"},
    {"hypothesis", "hypotheses"},
    {"stimulus", "stimuli"},
    {"index", "indices", "indexes"},
    {"formula", "formulae", "formulas"},
    {"matrix", "matrices"},
    {"appendix", "appendices"},
    {"radius", "radii"},
]

def _extract_morphological_stems(w: str) -> Set[str]:
    res = {w}
    for suff in ["ing", "ed", "es", "s", "ly", "er", "est", "tion", "sion", "ment", "able", "ible"]:
        if w.endswith(suff) and len(w) > len(suff) + 2:
            res.add(w[:-len(suff)])
            if suff in ("ing", "ed", "er", "able"):
                res.add(w[:-len(suff)] + "e")
    return res


def _damerau_levenshtein(s1: str, s2: str) -> int:
    """Compute true Damerau-Levenshtein distance (insertions, deletions, substitutions, transpositions)."""
    d = {}
    len1, len2 = len(s1), len(s2)
    for i in range(-1, len1 + 1):
        d[(i, -1)] = i + 1
    for j in range(-1, len2 + 1):
        d[(-1, j)] = j + 1
    for i in range(len1):
        for j in range(len2):
            cost = 0 if s1[i] == s2[j] else 1
            d[(i, j)] = min(
                d[(i - 1, j)] + 1,
                d[(i, j - 1)] + 1,
                d[(i - 1, j - 1)] + cost
            )
            if i > 0 and j > 0 and s1[i] == s2[j - 1] and s1[i - 1] == s2[j]:
                d[(i, j)] = min(d[(i, j)], d[(i - 2, j - 2)] + cost)
    return d[(len1 - 1, len2 - 1)]


# ─────────────────────────────────────────────────────────────────────────────
# Shared helpers
# ─────────────────────────────────────────────────────────────────────────────

def _build_protected_spans(para: Optional[Paragraph]) -> List[Tuple[int, int]]:
    """Return (start, end) char spans for all protected runs and content."""
    if not para:
        return []
    spans: List[Tuple[int, int]] = []
    p_text = para.text or ""

    # 1. Exact citation spans directly from paragraph text
    cit_pat = re.compile(
        r'\([A-Za-z\u00c0-\u017f\-]+(?:\s*(?:,|&|and|et\s+al\.?)\s*[A-Za-z\u00c0-\u017f\-]+)*\s*,?\s*(?:19\d{2}|20\d{2}|n\.d\.)[^)]*\)'
        r'|\b[A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s*(?:&|and|et\s+al\.?)\s*[A-Z][a-zA-Z\u00c0-\u017f\-]+)*\s*\(\s*(?:19\d{2}|20\d{2}|n\.d\.)[^)]*\)'
    )
    for m in cit_pat.finditer(p_text):
        spans.append((m.start(), m.end()))

    # 2. URL and email spans directly from paragraph text
    url_pat = re.compile(r'https?://(?:[-\w.]|(?:%[\da-fA-F]{2}))+|[\w\.-]+@[\w\.-]+')
    for m in url_pat.finditer(p_text):
        spans.append((m.start(), m.end()))

    # 3. Explicitly protected runs (quotes, math boundaries, reference/heading runs)
    offset = 0
    for run in para.runs:
        run_len = len(run.text)
        if run.is_quote or (run.is_protected and not (para.runs and len(para.runs) == 1 and not para.is_reference and not para.is_heading)):
            spans.append((offset, offset + run_len))
        offset += run_len
    return spans



def _span_is_protected(start: int, end: int, spans: List[Tuple[int, int]]) -> bool:
    return any(max(start, ps) < min(end, pe) for ps, pe in spans)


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

# Regex to detect mixed-case / CamelCase / PascalCase proper nouns or technical names
# e.g., UniSC, TensorFlow, OpenAI, PubMed, BioMed, SciPy, PyTorch, LaTeX, LeCun, McDowell
MIXED_CASE_PATTERN = re.compile(r'\b[A-Z][a-z]+[A-Z][a-zA-Z]*\b|\b[a-z]+[A-Z][a-zA-Z]*\b|\b(?:Mc|Mac|De|Le|Van|Von)[A-Z][a-zA-Z]*\b')
WORD_TOKEN_PATTERN = re.compile(r'\b[a-zA-Z]{4,}\b|\b[tT]eh\b|\b[aA]dn\b')


def _is_sentence_initial(text: str, start: int) -> bool:
    """Returns True if the token at `start` is at the beginning of a paragraph or sentence."""
    if start == 0:
        return True
    prefix = text[:start].rstrip()
    if not prefix:
        return True
    return bool(re.search(r'[\.\?!]\s*[\'"]?$', prefix))


def _is_author_typo(word: str, author_names: Set[str], word_frequency: Optional[Any] = None) -> Optional[str]:
    """
    Checks if `word` is a candidate misspelling of an author name (edit distance 1).
    Returns the matching author name if found, else None.
    Avoids false positives on common lowercase prose words.
    """
    w_clean = word.strip().lower()
    if len(w_clean) < 4:
        return None

    # If the word is an ordinary lowercase English word with high corpus frequency,
    # it is ordinary prose, not an author typo.
    if word.islower() and word_frequency and w_clean in word_frequency and word_frequency[w_clean] > 1000:
        return None

    for auth in author_names:
        a_clean = auth.strip().lower()
        if w_clean == a_clean:
            return None  # Exact match, not a typo
        if abs(len(w_clean) - len(a_clean)) <= 1:
            if w_clean[0] != a_clean[0]:
                continue
            if len(w_clean) == len(a_clean):
                diffs = sum(1 for c1, c2 in zip(w_clean, a_clean) if c1 != c2)
                if diffs == 1:
                    return auth
            elif len(w_clean) + 1 == len(a_clean):
                i = j = diffs = 0
                while i < len(w_clean) and j < len(a_clean):
                    if w_clean[i] == a_clean[j]:
                        i += 1
                        j += 1
                    else:
                        diffs += 1
                        j += 1
                if diffs <= 1:
                    return auth
            elif len(w_clean) == len(a_clean) + 1:
                i = j = diffs = 0
                while i < len(w_clean) and j < len(a_clean):
                    if w_clean[i] == a_clean[j]:
                        i += 1
                        j += 1
                    else:
                        diffs += 1
                        i += 1
                if diffs <= 1:
                    return auth
    return None


def is_regional_variant_pair(w1: str, w2: str, spelling_config: Optional[Dict[str, Any]] = None) -> bool:
    """
    Returns True if w1 and w2 are regional spelling variants of each other
    (e.g. UK/AU vs US English: discretisation/discretization, memorise/memorize,
    neighbouring/neighboring, colour/color, centre/center, travelled/traveled).
    """
    w1_low = w1.strip().lower()
    w2_low = w2.strip().lower()
    if not w1_low or not w2_low or w1_low == w2_low:
        return False

    # 1. Check explicit spelling config
    if spelling_config:
        uk_to_us = spelling_config.get("uk_to_us", {})
        if uk_to_us.get(w1_low) == w2_low or uk_to_us.get(w2_low) == w1_low:
            return True
        us_to_uk = spelling_config.get("us_to_uk", {})
        if us_to_uk.get(w1_low) == w2_low or us_to_uk.get(w2_low) == w1_low:
            return True

    # 2. Systematic suffix / infix alternations:
    pairs = [
        # -ise / -ize forms
        ("isations", "izations"),
        ("isation", "ization"),
        ("ational", "ational"),
        ("ised", "ized"),
        ("ising", "izing"),
        ("ises", "izes"),
        ("iser", "izer"),
        ("isers", "izers"),
        ("ise", "ize"),
        ("yse", "yze"),
        ("ysed", "yzed"),
        ("ysing", "yzing"),
        ("yses", "yzes"),
        # -our / -or forms
        ("ourings", "orings"),
        ("ouring", "oring"),
        ("oured", "ored"),
        ("ours", "ors"),
        ("ourful", "orful"),
        ("ourable", "orable"),
        ("ourhoods", "orhoods"),
        ("ourhood", "orhood"),
        ("our", "or"),
        # -re / -er forms
        ("centres", "centers"),
        ("centre", "center"),
        ("centred", "centered"),
        ("centring", "centering"),
        ("metres", "meters"),
        ("metre", "meter"),
        ("litres", "liters"),
        ("litre", "liter"),
        ("theatres", "theaters"),
        ("theatre", "theater"),
        ("fibres", "fibers"),
        ("fibre", "fiber"),
        ("calibres", "calibers"),
        ("calibre", "caliber"),
        ("lustres", "lusters"),
        ("lustre", "luster"),
        ("spectres", "specters"),
        ("spectre", "specter"),
        # -ence / -ense forms
        ("defence", "defense"),
        ("defences", "defenses"),
        ("offence", "offense"),
        ("offences", "offenses"),
        ("licence", "license"),
        ("licences", "licenses"),
        ("pretence", "pretense"),
        ("pretences", "pretenses"),
        # -ogue / -og forms
        ("logues", "logs"),
        ("logue", "log"),
        # -ll- / -l- forms
        ("lling", "ling"),
        ("lled", "led"),
        ("ller", "ler"),
        ("llers", "lers"),
        ("llment", "lment"),
    ]

    for s_uk, s_us in pairs:
        if w1_low.endswith(s_uk) and w2_low.endswith(s_us):
            prefix1 = w1_low[:-len(s_uk)]
            prefix2 = w2_low[:-len(s_us)]
            if prefix1 == prefix2 and len(prefix1) >= 2:
                return True
        if w1_low.endswith(s_us) and w2_low.endswith(s_uk):
            prefix1 = w1_low[:-len(s_us)]
            prefix2 = w2_low[:-len(s_uk)]
            if prefix1 == prefix2 and len(prefix1) >= 2:
                return True

    # Double 'l' vs single 'l' inside words (e.g. modelled / modeled, travelled / traveled)
    if w1_low.replace("ll", "l") == w2_low.replace("ll", "l") and len(w1_low) >= 4:
        return True

    # ae/oe vs e (e.g. anaemia / anemia, paediatric / pediatric, foetus / fetus)
    simplified1 = w1_low.replace("ae", "e").replace("oe", "e")
    simplified2 = w2_low.replace("ae", "e").replace("oe", "e")
    if simplified1 == simplified2 and simplified1 != w1_low:
        return True

    return False


class GeneralSpellChecker(BaseHandler):
    """
    Uses pyspellchecker to find genuine misspellings that are neither UK nor US
    variants of each other — e.g. 'recieve', 'accomodate', 'occured', 'teh'.
    Falls back silently if pyspellchecker is not installed.

    Protects:
    - Regional words from spelling.json and LanguageTool active variant (en-AU, en-GB, en-US).
    - Regional variant pairs (e.g. -ise vs -ize, -our vs -or, -re vs -er) under AU/UK/Oxford profiles.
    - Acronyms and initialisms (UNESCO, WHO, NATO, CSIRO, etc.).
    - Mixed-case / CamelCase technical terms (UniSC, TensorFlow, OpenAI, PubMed, LaTeX, LeCun).
    - Document-level proper nouns harvested from author bylines, affiliations,
      acknowledgements, citations, and reference entries.
    - Classifications returned by Gemini for uncertain capitalized words.
    - Distinguishes sentence-initial typos (e.g. Teh -> The) from mid-sentence proper nouns.
    - Detects author name typos (e.g. Vaswni -> Vaswani) and surfaces them as review
      suggestions without destructive auto-replacement.
    """

    def __init__(
        self,
        target_language: str,
        protected_words: List[str],
        spelling_config: Optional[Dict[str, Any]] = None,
        document_proper_nouns: Optional[Set[str]] = None,
        document_author_names: Optional[Set[str]] = None,
        llm_handler: Optional[Any] = None,
        profile: Optional[Dict[str, Any]] = None,
        language_tool: Optional[Any] = None,
    ):
        super().__init__(target_language, {})
        self.profile = profile or {}
        self.language_tool = language_tool
        self.spelling_config = spelling_config or {}
        self._lt_valid_words: Set[str] = set()
        self._lt_invalid_words: Set[str] = set()

        profile_lang = (self.profile.get("language_variant") or self.target_language).lower()
        is_jsd = self.profile.get("publisher") == "JSD Journal"
        self.is_oxford = "oxford" in profile_lang or is_jsd
        self.is_au = "au" in profile_lang
        self.is_uk = "gb" in profile_lang or "uk" in profile_lang or self.is_oxford
        self.is_us = "us" in profile_lang and not (self.is_au or self.is_uk or self.is_oxford)

        self.protected_words: Set[str] = set(w.lower() for w in protected_words)
        self.document_proper_nouns: Set[str] = set(w.lower() for w in (document_proper_nouns or []))
        self.document_author_names: Set[str] = set(document_author_names or [])
        if document_author_names:
            self.document_proper_nouns.update(w.lower() for w in document_author_names)
        self.llm_handler = llm_handler
        self.classification_cache: Dict[str, Dict[str, Any]] = {}
        lang_code = "en"
        try:
            base_checker = _get_spell_checker()
            if base_checker:
                import copy
                self.checker = copy.copy(base_checker)
                self.checker._word_frequency = copy.copy(base_checker._word_frequency)
                self.checker._word_frequency._dictionary = base_checker._word_frequency._dictionary.copy()
            else:
                from spellchecker import SpellChecker
                self.checker = SpellChecker(language=lang_code, distance=1)

            regional_words: List[str] = []
            if spelling_config:
                for section in ("uk_to_us", "us_to_uk"):
                    mapping = spelling_config.get(section, {})
                    for src, tgt in mapping.items():
                        regional_words.append(src.lower())
                        regional_words.append(tgt.lower())
            else:
                regional_words = [
                    "colour", "favour", "labour", "behaviour", "centre",
                    "metre", "litre", "travelled", "modelled", "jewellery",
                    "defence", "offence", "licence", "programme", "catalogue",
                    "organise", "realise", "analyse", "emphasise", "recognise",
                    "color", "favor", "labor", "behavior", "center", "meter",
                    "liter", "traveled", "modeled", "jewelry", "defense",
                    "offense", "license", "program", "catalog", "organize",
                    "realize", "analyze", "emphasize", "recognize",
                    "memorise", "memorize", "discretise", "discretize",
                    "discretisation", "discretization", "neighbour", "neighbor",
                    "neighbouring", "neighboring", "neighbourhood", "neighborhood",
                ]

            if regional_words:
                self.checker.word_frequency.load_words(regional_words)
            if self.document_proper_nouns:
                self.checker.word_frequency.load_words(list(self.document_proper_nouns))

        except Exception as e:
            print(f"GeneralSpellChecker disabled: {e}")
            self.checker = None

    def set_document_context(
        self,
        document_proper_nouns: Set[str],
        document_author_names: Set[str],
        pre_classifications: Optional[Dict[str, Dict[str, Any]]] = None,
    ):
        """
        Updates the checker with document-level proper nouns and candidate author names.
        """
        self.document_proper_nouns.update(w.lower() for w in document_proper_nouns)
        if document_author_names:
            self.document_author_names.update(document_author_names)
            self.document_proper_nouns.update(w.lower() for w in document_author_names)
        if pre_classifications:
            self.classification_cache.update(pre_classifications)
        if self.checker and self.document_proper_nouns:
            try:
                self.checker.word_frequency.load_words(list(self.document_proper_nouns))
            except Exception as e:
                logger.debug("Failed to load proper nouns into pyspellchecker: %s", e)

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

        # Batch check paragraph text via LanguageTool once if active regional variant
        lt_batch_checked = False
        lt_spelling_spans = []
        if self.language_tool and (self.is_au or self.is_uk or self.is_oxford):
            try:
                cached = getattr(para, "_lt_matches_cache", None) if para is not None else None
                if cached is not None and (cached[0] == text or (para is not None and cached[0] == para.text)):
                    all_matches = cached[1]
                else:
                    all_matches = self.language_tool.check(text)
                    if para is not None:
                        para._lt_matches_cache = (text, all_matches)
                lt_batch_checked = True
                for match in all_matches:
                    r_id = match.rule_id.upper()
                    if "SPELL" in r_id or "MORFOLOGIK" in r_id or "HUNSPELL" in r_id:
                        lt_spelling_spans.append((match.offset, match.offset + match.error_length))
            except Exception as e:
                logger.debug("LanguageTool batch check failed: %s", e)

        words_to_check: List[str] = []
        new_words_to_load: Set[str] = set()

        for m in WORD_TOKEN_PATTERN.finditer(text):
            if _span_is_protected(m.start(), m.end(), protected_spans):
                continue
            word_raw = m.group(0)

            # Skip all-uppercase tokens (acronyms: UNESCO, WHO, NATO, CSIRO)
            if word_raw.isupper():
                continue

            # Skip mixed-case tokens (UniSC, TensorFlow, OpenAI, LaTeX, LeCun)
            if MIXED_CASE_PATTERN.match(word_raw):
                continue

            clean_raw = re.sub(r"['’]s$", "", word_raw).strip(".,;:\"'()[]")
            w = clean_raw.lower()
            if w in self.protected_words or w in self.document_proper_nouns or clean_raw in self.document_author_names:
                continue

            # Fast validation via LanguageTool for active regional variants
            if self.language_tool and (self.is_au or self.is_uk or self.is_oxford):
                if w in self._lt_valid_words:
                    continue
                if w in self._lt_invalid_words:
                    words_to_check.append(word_raw)
                    continue

                if lt_batch_checked:
                    # Check whether this token overlaps any spelling error reported by LanguageTool
                    m_start, m_end = m.start(), m.end()
                    has_spelling_error = any(
                        max(m_start, sp_start) < min(m_end, sp_end)
                        for sp_start, sp_end in lt_spelling_spans
                    )
                    if not has_spelling_error:
                        self._lt_valid_words.add(w)
                        if self.checker and w not in self.checker:
                            new_words_to_load.add(w)
                        continue
                    else:
                        self._lt_invalid_words.add(w)
                        words_to_check.append(word_raw)
                        continue
                else:
                    # Fallback single-word check if batch check failed
                    try:
                        lt_matches = [
                            match for match in self.language_tool.check(clean_raw)
                            if "SPELL" in match.rule_id.upper() or "MORFOLOGIK" in match.rule_id.upper()
                        ]
                        if not lt_matches:
                            self._lt_valid_words.add(w)
                            if self.checker and w not in self.checker:
                                new_words_to_load.add(w)
                            continue
                        else:
                            self._lt_invalid_words.add(w)
                    except Exception as e:
                        logger.debug("LanguageTool check failed for %s: %s", clean_raw, e)

            words_to_check.append(word_raw)

        if new_words_to_load and self.checker:
            try:
                self.checker.word_frequency.load_words(list(new_words_to_load))
            except Exception as e:
                logger.debug("Failed to load batched valid words into checker: %s", e)

        if not words_to_check:
            return text, []

        misspelled = self.checker.unknown(words_to_check)

        for m in WORD_TOKEN_PATTERN.finditer(text):
            if _span_is_protected(m.start(), m.end(), protected_spans):
                continue
            word = m.group(0)
            clean_word = re.sub(r"['’]s$", "", word).strip(".,;:\"'()[]")
            w_lower = clean_word.lower()

            if w_lower not in {w.lower() for w in misspelled}:
                continue
            if w_lower in self.document_proper_nouns or w_lower in self.protected_words or clean_word in self.document_author_names:
                continue
            if MIXED_CASE_PATTERN.match(clean_word):
                continue

            # 1. Author Name Typo Check:
            # If word is an edit-distance-1 variation of an author name in the document
            matched_author = _is_author_typo(clean_word, self.document_author_names, self.checker.word_frequency)
            if matched_author:
                results.append(RuleResult(
                    rule_id="LANG_TYPO_AUTHOR",
                    status="Review",
                    message=f"Possible misspelling of author name: '{word}' may be '{matched_author}' (cited in manuscript)",
                    original=word,
                    corrected=matched_author,
                    fix_id=str(uuid.uuid4()),
                    category="Author Name",
                    severity="Warning",
                    accepted=False,
                    char_start=m.start(),
                    char_end=m.end()
                ))
                continue

            # 2. Check Gemini classification cache or query if available
            cls_data = self.classification_cache.get(w_lower)
            if not cls_data and self.llm_handler and hasattr(self.llm_handler, "classify_proper_nouns_batch") and word[0].isupper():
                if hasattr(self.llm_handler, "_has_budget_remaining") and self.llm_handler._has_budget_remaining("proper_nouns_ondemand", min_needed_ms=2000.0):
                    ctx_snippet = text[max(0, m.start() - 40):min(len(text), m.end() + 40)]
                    try:
                        new_cls = self.llm_handler.classify_proper_nouns_batch([{"word": word, "context": ctx_snippet}])
                        self.classification_cache.update(new_cls)
                        cls_data = self.classification_cache.get(w_lower)
                    except Exception as e:
                        logger.debug("On-demand proper noun classification failed: %s", e)

            if cls_data:
                if cls_data.get("is_proper_noun"):
                    self.document_proper_nouns.add(w_lower)
                    if self.checker and w_lower not in self.checker:
                        self.checker.word_frequency.load_words([w_lower])
                    continue
                elif cls_data.get("is_genuine_typo"):
                    suggested = cls_data.get("suggested_correction") or self.checker.correction(w_lower)
                    if suggested:
                        corrected = _preserve_case(word, suggested)
                        is_sentence_init = _is_sentence_initial(text, m.start())
                        status = "Auto-fixed" if (is_sentence_init or word.islower()) else "Review"
                        severity = "Error" if status == "Auto-fixed" else "Warning"
                        results.append(RuleResult(
                            rule_id="LANG_TYPO",
                            status=status,
                            message=f"Likely typo detected: '{word}' → '{corrected}'",
                            original=word,
                            corrected=corrected,
                            fix_id=str(uuid.uuid4()),
                            category="Spelling",
                            severity=severity,
                            accepted=(status == "Auto-fixed"),
                            char_start=m.start(),
                            char_end=m.end()
                        ))
                        continue

            # 3. Deterministic Handling (when Gemini is unavailable or not consulted)
            is_sentence_init = _is_sentence_initial(text, m.start())

            if word[0].isupper() and not is_sentence_init:
                # Mid-sentence capitalized word: in academic writing, these are proper nouns
                # (unfamiliar researcher surnames, institutions, places, methods, genes).
                # NEVER auto-replace mid-sentence capitalized words with guessed English words.
                continue

            # Ordinary lowercase prose or sentence-initial capitalized word
            candidates = self.checker.candidates(w_lower)
            if not candidates:
                continue
            correction = self.checker.correction(w_lower)
            if correction and correction != w_lower:
                if correction not in self.checker.word_frequency:
                    continue

                # Regional variant protection: under AU, UK, or Oxford profiles, never replace an AU/UK spelling with a US spelling as a typo
                if is_regional_variant_pair(w_lower, correction, self.spelling_config):
                    if self.is_au or self.is_uk or self.is_oxford:
                        if self.checker and w_lower not in self.checker:
                            self.checker.word_frequency.load_words([w_lower])
                        continue

                corrected = _preserve_case(word, correction)
                # At sentence start, verify the candidate is a standard high-frequency English word
                # (e.g. Teh -> The, Recieve -> Receive), not an author surname being corrupted
                freq = self.checker.word_frequency[correction]
                if is_sentence_init and freq < 500:
                    results.append(RuleResult(
                        rule_id="LANG_TYPO",
                        status="Review",
                        message=f"Uncertain spelling at sentence start: '{word}' → '{corrected}'? Please verify.",
                        original=word,
                        corrected=corrected,
                        fix_id=str(uuid.uuid4()),
                        category="Spelling",
                        severity="Warning",
                        accepted=False,
                        char_start=m.start(),
                        char_end=m.end()
                    ))
                else:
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
            fixed_map = {r.original.lower(): r.corrected for r in results if r.status == "Auto-fixed" and r.corrected}
            if fixed_map:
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
    def __init__(
        self,
        target_language: str,
        config: Dict[str, Any],
        protected_words: Optional[List[str]] = None,
        document_proper_nouns: Optional[Set[str]] = None,
        document_author_names: Optional[Set[str]] = None,
        llm_handler: Optional[Any] = None,
        language_tool: Optional[Any] = None,
        profile: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(target_language, config)
        self.protected_words: Set[str] = set(w.lower() for w in (protected_words or []))
        self.document_proper_nouns: Set[str] = set(w.lower() for w in (document_proper_nouns or []))
        self.document_author_names: Set[str] = set(document_author_names or [])
        if document_author_names:
            self.document_proper_nouns.update(w.lower() for w in document_author_names)
        self.llm_handler = llm_handler
        self.profile = profile or {}
        profile_lang = (self.profile.get("language_variant") or self.target_language).lower()
        is_jsd = self.profile.get("publisher") == "JSD Journal"
        self.is_oxford = "oxford" in profile_lang or is_jsd

        publisher_name = (self.profile.get("publisher") or "").lower()
        journal_name = (self.profile.get("journal_name") or "").lower()
        doc_type = (self.profile.get("document_type") or "").lower()
        tl = self.target_language.lower()
        self.is_unisc = (
            "unisc" in publisher_name
            or "risepoint" in publisher_name
            or "unisc" in journal_name
            or "unisc" in tl
            or doc_type == "courseware"
        )

        if language_tool is not None:
            self.tool = language_tool
        else:
            self.tool = None

    def set_document_context(
        self,
        document_proper_nouns: Set[str],
        document_author_names: Optional[Set[str]] = None,
        pre_classifications: Optional[Dict[str, Dict[str, Any]]] = None,
    ):
        """Updates GrammarHandler with document-level proper nouns and candidate author names."""
        self.document_proper_nouns.update(w.lower() for w in document_proper_nouns)
        if document_author_names:
            self.document_author_names.update(document_author_names)
            self.document_proper_nouns.update(w.lower() for w in document_author_names)
        if pre_classifications:
            for w_low, entry in pre_classifications.items():
                if entry.get("is_proper_noun"):
                    self.document_proper_nouns.add(w_low)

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
            cached = getattr(para, "_lt_matches_cache", None) if para is not None else None
            if cached is not None and (cached[0] == text or (para is not None and cached[0] == para.text)):
                matches = cached[1]
            else:
                matches = self.tool.check(text)
                if para is not None:
                    para._lt_matches_cache = (text, matches)
            new_text = text
            protected_spans = _build_protected_spans(para)

            unprotected_matches = []
            for match in matches:
                # Check protected run spans
                if _span_is_protected(match.offset, match.offset + match.error_length, protected_spans):
                    continue

                if match.rule_id == "OXFORD_SPELLING_Z_NOT_S" and not self.is_oxford:
                    continue

                # UniSC style guide intentionally excludes multiple-spaces / whitespace rules
                if self.is_unisc and (
                    match.rule_id in (
                        "CONSECUTIVE_SPACES",
                        "WHITESPACE_RULE",
                        "MULTIPLE_SPACES",
                        "SPACING_MULTIPLE",
                    )
                    or match.rule_id.endswith("_CONSECUTIVE_SPACES")
                    or match.rule_id.endswith("_WHITESPACE_RULE")
                ):
                    continue

                matched_text = text[match.offset:match.offset + match.error_length]
                clean_token = re.sub(r"['’]s$", "", matched_text).strip(".,;:\"'()[]")
                w_low = clean_token.lower()

                # Guard: if LanguageTool flags a dictionary spelling or typo rule
                is_spelling_rule = (
                    "MORFOLOGIK" in match.rule_id
                    or "SPELL" in match.rule_id
                    or "HUNSPELL" in match.rule_id
                    or "TYPO" in match.rule_id
                    or getattr(match, "rule_issue_type", "") in ("misspelling", "typographical")
                    or getattr(match, "category", "") in ("TYPOS", "CASING")
                )

                if is_spelling_rule:
                    if (
                        w_low in self.document_proper_nouns
                        or clean_token in self.document_author_names
                        or w_low in self.protected_words
                        or clean_token.isupper()
                        or MIXED_CASE_PATTERN.match(clean_token)
                        or _is_author_typo(clean_token, self.document_author_names)
                    ):
                        continue
                    if clean_token and clean_token[0].isupper() and not _is_sentence_initial(text, match.offset):
                        continue

                unprotected_matches.append((match, matched_text))


            if unprotected_matches:
                for match, matched_text in unprotected_matches:
                    corrected_word = match.replacements[0] if match.replacements else "N/A"
                    results.append(RuleResult(
                        rule_id=f"LANG_GRAMMAR_{match.rule_id}",
                        status="Auto-fixed",
                        message=match.message,
                        original=matched_text,
                        corrected=corrected_word,
                        fix_id=str(uuid.uuid4()),
                        category="Grammar",
                        severity="Warning",
                        char_start=match.offset,
                        char_end=match.offset + match.error_length
                    ))

                if not dry_run:
                    # Apply only validated corrections from right to left to preserve offsets
                    sorted_matches = sorted(unprotected_matches, key=lambda x: x[0].offset, reverse=True)
                    for match, matched_text in sorted_matches:
                        if match.replacements:
                            rep = match.replacements[0]
                            start = match.offset
                            end = match.offset + match.error_length
                            new_text = new_text[:start] + rep + new_text[end:]

        except Exception as e:
            print(f"LanguageTool error during processing: {e}")
            return text, []
            
        return new_text, results


# ─────────────────────────────────────────────────────────────────────────────
# GeminiLLMHandler
# ─────────────────────────────────────────────────────────────────────────────

# Import from the shared lightweight config module so that Django settings.py
# and models.py can use it without pulling in the full language-engine stack.
from journal_engine.gemini_config import (  # noqa: F401
    DEFAULT_GEMINI_MODEL,
    get_gemini_model,
    get_gemini_request_timeout_ms,
    get_gemini_total_budget_ms,
    get_gemini_thinking_level,
    get_max_gemini_calls_per_request,
    get_gemini_max_retries,
)



def _sanitize_error_message(msg: Any, key: Optional[str] = None) -> str:
    if not msg:
        return ""
    clean = re.sub(r"[\r\n]+", " ", str(msg)).strip()
    if key and str(key).strip() and str(key).strip() in clean:
        clean = clean.replace(str(key).strip(), "[REDACTED_KEY]")
    clean = re.sub(r"(AIza[0-9A-Za-z-_]{35})", "[REDACTED_API_KEY]", clean)
    clean = re.sub(r"(Bearer\s+[A-Za-z0-9\-_\.]+)", "Bearer [REDACTED_TOKEN]", clean)
    return clean[:200]

def _inspect_error_quota_info(e: Exception) -> Dict[str, Any]:
    """
    Safely inspects structured error details and headers from google-genai APIError.
    Extracts status, reason, quota limits, metric, and retryDelay without exposing secrets.
    """
    info: Dict[str, Any] = {
        "status_code": getattr(e, "code", getattr(e, "status_code", None)),
        "status": getattr(e, "status", None),
        "reason": None,
        "quota_limit": None,
        "quota_metric": None,
        "quota_id": None,
        "retry_delay": None,
        "is_daily_or_billing_exhausted": False,
        "is_transient_rate_limit": False,
    }
    raw_details = getattr(e, "details", None)
    if isinstance(raw_details, dict):
        err_obj = raw_details.get("error", raw_details)
        if isinstance(err_obj, dict):
            info["status"] = info["status"] or err_obj.get("status")
            details_list = err_obj.get("details", [])
            if isinstance(details_list, list):
                for d in details_list:
                    if not isinstance(d, dict):
                        continue
                    dtype = str(d.get("@type", ""))
                    if "ErrorInfo" in dtype:
                        info["reason"] = d.get("reason")
                        meta = d.get("metadata", {})
                        if isinstance(meta, dict):
                            info["quota_limit"] = meta.get("quota_limit")
                            info["quota_metric"] = meta.get("quota_metric")
                            info["quota_id"] = meta.get("quota_id")
                    elif "RetryInfo" in dtype:
                        info["retry_delay"] = d.get("retryDelay")
                    elif "QuotaFailure" in dtype:
                        violations = d.get("violations", [])
                        if violations and isinstance(violations, list) and isinstance(violations[0], dict):
                            info["quota_metric"] = info["quota_metric"] or violations[0].get("subject")

    # Inspect HTTP response headers if available
    resp = getattr(e, "response", None)
    if resp is not None and hasattr(resp, "headers"):
        retry_hdr = resp.headers.get("retry-after")
        if retry_hdr and not info["retry_delay"]:
            info["retry_delay"] = f"{retry_hdr}s"

    delay_sec = None
    if info.get("retry_delay"):
        try:
            delay_sec = float(str(info["retry_delay"]).rstrip("s"))
        except (ValueError, TypeError):
            pass

    quota_limit_str = str(info.get("quota_limit") or "").lower()
    msg = str(getattr(e, "message", e)).lower()
    err_str = str(e).lower()

    if "perday" in quota_limit_str or "day" in quota_limit_str:
        info["is_daily_or_billing_exhausted"] = True
    elif "perminute" in quota_limit_str or "minute" in quota_limit_str:
        info["is_transient_rate_limit"] = True
    elif delay_sec is not None:
        if delay_sec > 60.0:
            info["is_daily_or_billing_exhausted"] = True
        else:
            info["is_transient_rate_limit"] = True
    elif any(k in msg or k in err_str for k in ("exceeded your current quota", "check your plan and billing", "quota exceeded")):
        info["is_daily_or_billing_exhausted"] = True
    elif info.get("reason") == "QUOTA_EXCEEDED":
        info["is_daily_or_billing_exhausted"] = True

    return info


def _is_non_retryable_error(e: Exception) -> bool:
    status_code = getattr(e, "code", getattr(e, "status_code", None))
    msg = str(getattr(e, "message", e)).lower()
    err_str = str(e).lower()
    if status_code in (400, 401, 403, 404):
        return True
    if any(k in msg or k in err_str for k in ("401", "403", "404", "api key not valid", "not found", "unauthorized", "invalid argument", "permission_denied")):
        return True
    if status_code == 429:
        quota_info = _inspect_error_quota_info(e)
        if quota_info.get("is_daily_or_billing_exhausted"):
            return True
        retry_delay = quota_info.get("retry_delay")
        if retry_delay:
            try:
                sec = float(str(retry_delay).rstrip("s"))
                if sec > 2.0:
                    return True
            except (ValueError, TypeError):
                pass
    return False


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
        model_name: Optional[str] = None,
    ):
        super().__init__(target_language, {})
        self.api_key = api_key
        self.profile = profile or {}
        self.client = None
        self.document_id = document_id
        self.model_name = (model_name or "").strip() or get_gemini_model()
        self.condition_version = condition_version
        self.is_si_jsd = self.profile.get("publisher") in ("JSD Journal", "Sage India")
        self.request_timeout_ms = get_gemini_request_timeout_ms()
        self.total_budget_ms = get_gemini_total_budget_ms()
        self.thinking_level = get_gemini_thinking_level()
        self.max_calls_per_request = get_max_gemini_calls_per_request()
        self.max_retries = get_gemini_max_retries()
        self.timing_stats: Dict[str, Any] = {
            "total_gemini_api_wait_ms": 0.0,
            "total_gemini_sleep_ms": 0.0,
            "total_gemini_local_ms": 0.0,
            "total_gemini_calls": 0,
            "calls_succeeded": 0,
            "calls_failed": 0,
            "calls_retried": 0,
            "call_details": [],
        }
        if genai and bool((self.api_key or "").strip()):
            try:
                http_options = None
                if genai_types and hasattr(genai_types, "HttpOptions"):
                    http_options = genai_types.HttpOptions(timeout=self.request_timeout_ms)
                if http_options:
                    self.client = genai.Client(api_key=self.api_key, http_options=http_options)
                else:
                    self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                logger.error("Failed to initialize Gemini client: %s", e)
        elif not genai:
            logger.info("google-genai not installed. GeminiLLMHandler disabled.")

    def _record_gemini_timing(
        self,
        stage: str,
        model: str,
        api_wait_ms: float,
        local_ms: float = 0.0,
        sleep_ms: float = 0.0,
        outcome: str = "SUCCESS",
        attempt: int = 1,
        max_retries: int = 1,
        batch_index: Optional[int] = None,
        http_status: Any = None,
        error_category: Optional[str] = None,
        used_fallback: bool = False,
    ) -> None:
        self.timing_stats["total_gemini_api_wait_ms"] = round(self.timing_stats["total_gemini_api_wait_ms"] + api_wait_ms, 1)
        self.timing_stats["total_gemini_local_ms"] = round(self.timing_stats["total_gemini_local_ms"] + local_ms, 1)
        self.timing_stats["total_gemini_sleep_ms"] = round(self.timing_stats["total_gemini_sleep_ms"] + sleep_ms, 1)
        self.timing_stats["total_gemini_calls"] += 1
        if outcome == "SUCCESS":
            self.timing_stats["calls_succeeded"] += 1
        else:
            self.timing_stats["calls_failed"] += 1
        if attempt > 1:
            self.timing_stats["calls_retried"] += 1

        rec = {
            "stage": stage,
            "model": model,
            "attempt": attempt,
            "max_retries": max_retries,
            "api_wait_ms": round(api_wait_ms, 1),
            "local_ms": round(local_ms, 1),
            "sleep_ms": round(sleep_ms, 1),
            "outcome": outcome,
            "http_status": http_status,
            "error_category": error_category,
            "used_fallback": used_fallback,
        }
        if batch_index is not None:
            rec["batch_index"] = batch_index
        self.timing_stats["call_details"].append(rec)

        logger.info(
            "[GEMINI_TIMING] stage=%s model=%s attempt=%d/%d outcome=%s api_wait_ms=%.1f local_ms=%.1f sleep_ms=%.1f http_status=%s error=%s",
            stage, model, attempt, max_retries, outcome, api_wait_ms, local_ms, sleep_ms, http_status or "none", error_category or "none"
        )

    def get_timing_summary(self) -> Dict[str, Any]:
        return {
            "total_api_wait_ms": self.timing_stats["total_gemini_api_wait_ms"],
            "total_local_ms": self.timing_stats["total_gemini_local_ms"],
            "total_sleep_ms": self.timing_stats["total_gemini_sleep_ms"],
            "total_calls": self.timing_stats["total_gemini_calls"],
            "succeeded": self.timing_stats["calls_succeeded"],
            "failed": self.timing_stats["calls_failed"],
            "retried": self.timing_stats["calls_retried"],
        }

    def _has_budget_remaining(self, stage: str = "unknown", min_needed_ms: float = 2000.0) -> bool:
        """
        Check whether accumulated Gemini time (API wait + sleep) is within self.total_budget_ms.
        If budget is exhausted, records a timing entry with outcome='FAILED' and error_category='BudgetExceeded',
        and returns False so callers immediately invoke their deterministic fallback.
        """
        if self.timing_stats.get("total_gemini_calls", 0) >= getattr(self, "max_calls_per_request", 3):
            logger.info(
                "[GEMINI_TIMING] Max Gemini calls reached (%d/%d). Skipping stage %s to protect Free Tier quota.",
                self.timing_stats.get("total_gemini_calls", 0), getattr(self, "max_calls_per_request", 3), stage
            )
            self._record_gemini_timing(
                stage=stage,
                model=self.model_name,
                api_wait_ms=0.0,
                local_ms=0.0,
                sleep_ms=0.0,
                outcome="FAILED",
                error_category="MaxCallsReached",
                used_fallback=True,
            )
            return False

        spent_ms = (
            self.timing_stats.get("total_gemini_api_wait_ms", 0.0)
            + self.timing_stats.get("total_gemini_sleep_ms", 0.0)
        )
        if spent_ms + min_needed_ms > self.total_budget_ms:
            logger.warning(
                "[GEMINI_TIMING] Gemini budget exceeded (spent=%.1fms, budget=%.1fms, needed=%.1fms). Skipping stage %s.",
                spent_ms, self.total_budget_ms, min_needed_ms, stage
            )
            self._record_gemini_timing(
                stage=stage,
                model=self.model_name,
                api_wait_ms=0.0,
                local_ms=0.0,
                sleep_ms=0.0,
                outcome="FAILED",
                error_category="BudgetExceeded",
                used_fallback=True,
            )
            return False
        return True

    def _build_generate_content_config(self, response_mime_type: Optional[str] = "application/json") -> Any:
        """
        Constructs GenerateContentConfig with thinking_config set to thinking_level='low'
        (or configured level) for gemini-3.8-flash, and response_mime_type.
        """
        if not genai_types:
            return None
        cfg_kwargs: Dict[str, Any] = {}
        if response_mime_type:
            cfg_kwargs["response_mime_type"] = response_mime_type
        if hasattr(genai_types, "ThinkingConfig") and self.thinking_level:
            try:
                cfg_kwargs["thinking_config"] = genai_types.ThinkingConfig(thinking_level=self.thinking_level)
            except Exception as e:
                logger.debug("Could not initialize ThinkingConfig: %s", e)
        return genai_types.GenerateContentConfig(**cfg_kwargs)

    def validate_semantic_variant(self, word: str, target_variant: str, context_sentence: str) -> Dict[str, Any]:
        """
        Query Gemini to disambiguate semantic spelling pairs.
        Returns a dict with keys: decision (KEEP|SUGGEST|MANUAL_REVIEW), confidence, replacement, reason.
        On API failure, returns decision=MANUAL_REVIEW with reason starting with '[API_FAILURE]'
        so callers can distinguish this from a genuine Gemini ambiguity decision.
        """
        if self.client is None or genai_types is None:
            return {
                "decision": "MANUAL_REVIEW",
                "confidence": 0,
                "reason": "[API_FAILURE] Gemini client not initialised (no API key provided)."
            }

        if not self._has_budget_remaining("semantic_variant"):
            return {
                "decision": "MANUAL_REVIEW",
                "confidence": 0,
                "reason": "[API_FAILURE] Gemini request skipped: total budget exceeded."
            }

        _MODEL = self.model_name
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

        _t_api = time.perf_counter()
        try:
            config = self._build_generate_content_config(response_mime_type="application/json")
            response = self.client.models.generate_content(
                model=_MODEL,
                contents=prompt,
                config=config,
            )
            api_wait_ms = (time.perf_counter() - _t_api) * 1000
            _t_local = time.perf_counter()
            raw_text = (response.text or "").strip()
            if not raw_text:
                self._record_gemini_timing(
                    stage="semantic_variant", model=_MODEL,
                    api_wait_ms=api_wait_ms, local_ms=(time.perf_counter() - _t_local) * 1000,
                    sleep_ms=0.0, outcome="FAILED", error_category="EMPTY_RESPONSE", used_fallback=True
                )
                return {
                    "decision": "MANUAL_REVIEW",
                    "confidence": 0,
                    "reason": "[API_FAILURE] Empty response from Gemini model."
                }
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

            local_ms = (time.perf_counter() - _t_local) * 1000
            self._record_gemini_timing(
                stage="semantic_variant", model=_MODEL,
                api_wait_ms=api_wait_ms, local_ms=local_ms,
                sleep_ms=0.0, outcome="SUCCESS"
            )
            return parsed
        except Exception as e:
            api_wait_ms = (time.perf_counter() - _t_api) * 1000
            error_class = e.__class__.__name__
            status_code = getattr(e, "code", "N/A")
            api_message = _sanitize_error_message(getattr(e, "message", str(e)), getattr(self, "api_key", None))
            is_timeout = "Timeout" in error_class or "timed out" in api_message.lower()
            err_category = "TimeoutException" if is_timeout else error_class
            self._record_gemini_timing(
                stage="semantic_variant", model=_MODEL,
                api_wait_ms=api_wait_ms, local_ms=0.0,
                sleep_ms=0.0, outcome="FAILED", http_status=status_code,
                error_category=err_category, used_fallback=True
            )
            q_info = _inspect_error_quota_info(e)
            if q_info.get("status") or q_info.get("reason") or q_info.get("quota_limit") or q_info.get("is_daily_or_billing_exhausted"):
                logger.info(
                    "[GEMINI_QUOTA_DIAGNOSTIC] status=%s reason=%s limit=%s metric=%s id=%s retry_delay=%s exhausted=%s",
                    q_info.get("status"), q_info.get("reason"), q_info.get("quota_limit"),
                    q_info.get("quota_metric"), q_info.get("quota_id"), q_info.get("retry_delay"),
                    q_info.get("is_daily_or_billing_exhausted")
                )
            logger.warning(
                "Gemini semantic validation failed [%s] HTTP=%s model=%s key_set=%s: %s (api_wait_ms=%.1f)",
                error_class, status_code, _MODEL, bool(self.api_key), api_message, api_wait_ms
            )
            return {
                "decision": "MANUAL_REVIEW",
                "confidence": 0,
                "reason": f"[API_FAILURE] {error_class}: {api_message}"
            }

    def match_citation_to_references(
        self,
        citation: Dict[str, Any],
        references: List[Dict[str, Any]],
        context_sentence: str = ""
    ) -> Dict[str, Any]:
        """
        Uses Gemini to suggest candidate matches for difficult citation-to-reference cases,
        including organization-name variants, author-name variations, and formatting differences.
        Requires evidence from an actual extracted reference entry before resolving a citation.

        Returns a dict:
        {
            "decision": "MATCHED" | "NO_MATCH" | "AMBIGUOUS" | "NEEDS_REVIEW",
            "matched_index": int or None,
            "confidence": float,
            "evidence": str or None,
            "reason": str
        }
        """
        if not references:
            return {
                "decision": "NO_MATCH",
                "matched_index": None,
                "confidence": 0.0,
                "evidence": None,
                "reason": "No extracted reference entries available."
            }

        if self.client is None or genai_types is None:
            return {
                "decision": "NO_MATCH",
                "matched_index": None,
                "confidence": 0.0,
                "evidence": None,
                "reason": "[API_FAILURE] Gemini client not initialised (no API key provided)."
            }

        if not self._has_budget_remaining("citation_matching"):
            return {
                "decision": "NO_MATCH",
                "matched_index": None,
                "confidence": 0.0,
                "evidence": None,
                "reason": "Gemini budget exceeded"
            }

        _MODEL = self.model_name
        condition_id = "AI_CITATION_MATCH"
        cit_raw = citation.get("raw", "")
        cit_author = citation.get("author", "")
        cit_year = citation.get("year", "")
        item_id = f"cit_match_{cit_author}_{cit_year}_{len(references)}"

        # Check cached decision if document_id is present
        if self.document_id:
            try:
                from journal_engine.tracking.tracker import AnalysisTracker
                c_map, _ = AnalysisTracker.lookup_cached_records(
                    document_id=self.document_id,
                    items=[{"id": item_id, "text": cit_raw}],
                    condition_id=condition_id,
                    condition_version=self.condition_version,
                )
                if item_id in c_map and c_map[item_id]:
                    cached_val = c_map[item_id]
                    if isinstance(cached_val, dict):
                        return cached_val
                    elif isinstance(cached_val, list) and len(cached_val) > 0:
                        return cached_val[0]
            except Exception as e:
                logger.debug("Citation match cache lookup failed: %s", e)

        # Build candidate reference summaries for prompt (index, raw text, author, year)
        refs_for_prompt = []
        for idx, r in enumerate(references):
            refs_for_prompt.append({
                "index": idx,
                "raw": r.get("raw", "") if isinstance(r, dict) else str(r),
                "author": r.get("first_author", "") if isinstance(r, dict) else "",
                "year": r.get("year", "") if isinstance(r, dict) else ""
            })

        prompt = f"""
You are an expert academic editor matching in-text citations to reference list entries.
Analyze the following in-text citation and list of candidate reference entries from a manuscript.
Consider:
1. Organization name variants or acronyms (e.g. "UNESCO" vs "United Nations Educational, Scientific and Cultural Organization", "WHO" vs "World Health Organization").
2. Author name variations (e.g. particles like "de la", "van der", compound surnames, abbreviation differences).
3. Formatting variations or year discrepancies.

In-text Citation:
- Raw citation text: "{cit_raw}"
- Extracted Author/Org: "{cit_author}"
- Extracted Year: "{cit_year}"
- Context: "{context_sentence}"

Candidate Reference Entries:
{json.dumps(refs_for_prompt, indent=2)}

Rules:
1. Require concrete evidence from the reference entry text itself linking it to the citation.
2. If the citation is for an organization (e.g. UNESCO), do NOT match a different organization (e.g. UNICEF, World Bank).
3. If multiple entries could match or the match is ambiguous, return "decision": "AMBIGUOUS".
4. If no candidate matches, return "decision": "NO_MATCH".
5. If exactly one candidate matches with high confidence, return "decision": "MATCHED", specifying "matched_index", "confidence" (0.0 to 1.0), and the exact "evidence" snippet extracted from that reference entry.

JSON FORMAT ONLY:
{{
  "decision": "MATCHED" | "NO_MATCH" | "AMBIGUOUS" | "NEEDS_REVIEW",
  "matched_index": <integer index or null>,
  "confidence": <float between 0.0 and 1.0>,
  "evidence": "<exact excerpt from the matched reference entry or null>",
  "reason": "<concise explanation>"
}}
"""
        _t_api = time.perf_counter()
        try:
            config = self._build_generate_content_config(response_mime_type="application/json")
            response = self.client.models.generate_content(
                model=_MODEL,
                contents=prompt,
                config=config,
            )
            api_wait_ms = (time.perf_counter() - _t_api) * 1000
            _t_local = time.perf_counter()
            raw_text = (response.text or "").strip()
            if not raw_text:
                self._record_gemini_timing(
                    stage="citation_matching", model=_MODEL,
                    api_wait_ms=api_wait_ms, local_ms=(time.perf_counter() - _t_local) * 1000,
                    sleep_ms=0.0, outcome="FAILED", error_category="EMPTY_RESPONSE", used_fallback=True
                )
                return {
                    "decision": "NO_MATCH",
                    "matched_index": None,
                    "confidence": 0.0,
                    "evidence": None,
                    "reason": "Empty response from Gemini."
                }
            if raw_text.startswith("```json"):
                raw_text = raw_text.replace("```json", "", 1).replace("```", "").strip()
            elif raw_text.startswith("```"):
                raw_text = raw_text.replace("```", "", 1).replace("```", "").strip()
            parsed = json.loads(raw_text)

            if self.document_id and parsed.get("decision") in ("MATCHED", "NO_MATCH", "AMBIGUOUS", "NEEDS_REVIEW"):
                try:
                    from journal_engine.tracking.tracker import AnalysisTracker
                    AnalysisTracker.record_completed_batch(
                        document_id=self.document_id,
                        batch_items=[{"id": item_id, "text": cit_raw}],
                        results_by_id={item_id: [parsed]},
                        condition_id=condition_id,
                        condition_version=self.condition_version,
                        model_name=_MODEL,
                    )
                except Exception as e:
                    logger.debug("Failed to record citation match result: %s", e)

            local_ms = (time.perf_counter() - _t_local) * 1000
            self._record_gemini_timing(
                stage="citation_matching", model=_MODEL,
                api_wait_ms=api_wait_ms, local_ms=local_ms,
                sleep_ms=0.0, outcome="SUCCESS"
            )
            return parsed
        except Exception as e:
            api_wait_ms = (time.perf_counter() - _t_api) * 1000
            error_class = e.__class__.__name__
            status_code = getattr(e, "code", "N/A")
            api_message = _sanitize_error_message(getattr(e, "message", str(e)), getattr(self, "api_key", None))
            is_timeout = "Timeout" in error_class or "timed out" in api_message.lower()
            err_category = "TimeoutException" if is_timeout else error_class
            self._record_gemini_timing(
                stage="citation_matching", model=_MODEL,
                api_wait_ms=api_wait_ms, local_ms=0.0,
                sleep_ms=0.0, outcome="FAILED", http_status=status_code,
                error_category=err_category, used_fallback=True
            )
            logger.warning(
                "Gemini citation matching failed [%s] HTTP=%s model=%s: %s (api_wait_ms=%.1f)",
                error_class, status_code, _MODEL, api_message, api_wait_ms
            )
            return {
                "decision": "NO_MATCH",
                "matched_index": None,
                "confidence": 0.0,
                "evidence": None,
                "reason": f"[API_FAILURE] {error_class}: {api_message}"
            }

    def classify_proper_nouns_batch(
        self,
        candidates: List[Dict[str, str]]
    ) -> Dict[str, Dict[str, Any]]:
        """
        Batched classification of uncertain words using Gemini in their surrounding context.
        Each candidate item: {"word": str, "context": str}
        Returns mapping:
        {
            word.lower(): {
                "word": str,
                "is_proper_noun": bool,
                "is_genuine_typo": bool,
                "suggested_correction": Optional[str],
                "confidence": float,
                "reason": str
            }
        }
        """
        if not candidates:
            return {}

        results: Dict[str, Dict[str, Any]] = {}
        missing_candidates: List[Dict[str, str]] = []

        condition_id = "PROPER_NOUN_CLASSIFICATION"
        _MODEL = self.model_name

        # 1. Lookup in AnalysisTracker cache if document_id is present
        if self.document_id:
            try:
                from journal_engine.tracking.tracker import AnalysisTracker
                cache_items = [
                    {"id": f"pn_{c['word'].lower()}", "text": c.get("context", c["word"])}
                    for c in candidates
                ]
                cached_map, missing_items = AnalysisTracker.lookup_cached_records(
                    document_id=self.document_id,
                    items=cache_items,
                    condition_id=condition_id,
                    condition_version=self.condition_version,
                )
                missing_keys = {m["id"] for m in missing_items}
                for c in candidates:
                    cid = f"pn_{c['word'].lower()}"
                    if cid in cached_map and cached_map[cid]:
                        cached_entry = cached_map[cid]
                        if isinstance(cached_entry, list) and len(cached_entry) > 0:
                            cached_entry = cached_entry[0]
                        if isinstance(cached_entry, dict):
                            results[c["word"].lower()] = cached_entry
                    else:
                        missing_candidates.append(c)
            except Exception as e:
                logger.debug("Proper noun cache lookup failed: %s", e)
                missing_candidates = candidates
        else:
            missing_candidates = candidates

        if not missing_candidates or self.client is None or genai_types is None:
            return results

        # Deduplicate missing candidates by word.lower()
        unique_missing: Dict[str, Dict[str, str]] = {}
        for c in missing_candidates:
            w_low = c["word"].lower()
            if w_low not in unique_missing:
                unique_missing[w_low] = c

        missing_list = list(unique_missing.values())
        batch_size = 20

        for i in range(0, len(missing_list), batch_size):
            chunk = missing_list[i:i + batch_size]
            prompt_items = [
                {"id": f"pn_{item['word'].lower()}", "word": item["word"], "context": item.get("context", "")}
                for item in chunk
            ]

            prompt = f"""
You are an expert academic copy editor and linguistic validator.
Your task is to classify whether each candidate word from a scholarly manuscript is:
1. A valid PROPER NOUN (researcher/author surname, person name, institution, geographical location, software tool, product, organism genus/species, or technical eponym like Navier, Markov, Lyapunov, Buderim, UniSC, Swinburne).
OR
2. A GENUINE TYPO (misspelling of a regular English word, e.g. "recieve" -> "receive", "teh" -> "the", "accomodate" -> "accommodate", or an obvious typographical error in an author name).

Input Candidate Words and Context:
{json.dumps(prompt_items, indent=2)}

Guidelines:
- If a word is an author surname (e.g. Harish, Patankar, Vaswani, Szymanski), an institution (e.g. UniSC, Buderim), a location, or specialized academic terminology, classify as:
  "is_proper_noun": true, "is_genuine_typo": false, "suggested_correction": null
- If a word is an ordinary prose typo (even if capitalized at the beginning of a sentence, like "Teh" or "Recieve"), classify as:
  "is_proper_noun": false, "is_genuine_typo": true, "suggested_correction": "<correct word>"
- If uncertain, set "confidence" lower and provide a concise reason.

Output Format: JSON array of objects only:
[
  {{
    "id": "pn_<word>",
    "word": "<original word>",
    "is_proper_noun": true,
    "is_genuine_typo": false,
    "suggested_correction": null,
    "confidence": 0.95,
    "reason": "<concise explanation>"
  }}
]
"""
            max_retries = getattr(self, "max_retries", 1)
            for attempt in range(max_retries):
                if not self._has_budget_remaining("proper_nouns", min_needed_ms=2000.0):
                    break
                _t_api = time.perf_counter()
                try:
                    config = self._build_generate_content_config(response_mime_type="application/json")
                    response = self.client.models.generate_content(
                        model=_MODEL,
                        contents=prompt,
                        config=config,
                    )
                    api_wait_ms = (time.perf_counter() - _t_api) * 1000
                    _t_local = time.perf_counter()
                    raw_text = (response.text or "").strip()
                    if raw_text.startswith("```json"):
                        raw_text = raw_text.replace("```json", "", 1).replace("```", "").strip()
                    elif raw_text.startswith("```"):
                        raw_text = raw_text.replace("```", "", 1).replace("```", "").strip()

                    parsed_list = json.loads(raw_text)
                    if isinstance(parsed_list, list):
                        records_to_cache: Dict[str, List[Dict[str, Any]]] = {}
                        batch_items_for_tracker = []

                        for entry in parsed_list:
                            w = entry.get("word", "")
                            w_low = w.lower() if w else ""
                            if not w_low:
                                eid = entry.get("id", "")
                                if eid.startswith("pn_"):
                                    w_low = eid[3:]
                            if w_low:
                                results[w_low] = entry
                                cid = f"pn_{w_low}"
                                records_to_cache[cid] = [entry]
                                ctx = next((it["context"] for it in chunk if it["word"].lower() == w_low), w)
                                batch_items_for_tracker.append({"id": cid, "text": ctx})

                        if self.document_id and records_to_cache:
                            try:
                                from journal_engine.tracking.tracker import AnalysisTracker
                                AnalysisTracker.record_completed_batch(
                                    document_id=self.document_id,
                                    batch_items=batch_items_for_tracker,
                                    results_by_id=records_to_cache,
                                    condition_id=condition_id,
                                    condition_version=self.condition_version,
                                    model_name=_MODEL,
                                )
                            except Exception as e:
                                logger.debug("Failed to cache proper noun classification: %s", e)

                        local_ms = (time.perf_counter() - _t_local) * 1000
                        self._record_gemini_timing(
                            stage="proper_nouns", model=_MODEL,
                            attempt=attempt + 1, max_retries=max_retries,
                            api_wait_ms=api_wait_ms, local_ms=local_ms,
                            sleep_ms=0.0, outcome="SUCCESS"
                        )
                        break

                except Exception as e:
                    api_wait_ms = (time.perf_counter() - _t_api) * 1000
                    error_class = e.__class__.__name__
                    status_code = getattr(e, "code", "N/A")
                    api_message = _sanitize_error_message(getattr(e, "message", str(e)), getattr(self, "api_key", None))
                    is_non_retry = _is_non_retryable_error(e)
                    is_timeout = "Timeout" in error_class or "timed out" in api_message.lower()
                    err_category = "TimeoutException" if is_timeout else error_class
                    sleep_ms = 500.0 if (not is_non_retry and not is_timeout and attempt < max_retries - 1) else 0.0
                    self._record_gemini_timing(
                        stage="proper_nouns", model=_MODEL,
                        attempt=attempt + 1, max_retries=max_retries,
                        api_wait_ms=api_wait_ms, local_ms=0.0,
                        sleep_ms=sleep_ms, outcome="FAILED",
                        http_status=status_code, error_category=err_category,
                        used_fallback=True
                    )
                    logger.warning(
                        "Gemini proper noun classification failed [%s] HTTP=%s model=%s: %s (attempt=%d/%d, api_wait_ms=%.1f)",
                        error_class, status_code, _MODEL, api_message, attempt + 1, max_retries, api_wait_ms
                    )
                    if is_non_retry:
                        logger.warning("Gemini proper noun classification non-retryable; disabling Gemini client.")
                        self.client = None
                        break
                    if is_timeout:
                        break
                    if attempt < max_retries - 1:
                        if not self._has_budget_remaining("proper_nouns", min_needed_ms=2500.0):
                            break
                        time.sleep(0.5)
                    else:
                        break

        return results

    @staticmethod
    def validate_copy_editing_scope(

        original: str, revised: str, explanation: Optional[str] = None
    ) -> Tuple[bool, str, Optional[str]]:
        """
        Validates that an LLM revision complies with strict copy-editing rules:
        - No paraphrasing or sentence rewriting
        - No sentence or paragraph reordering
        - No stylistic polishing or smoothing transitions
        - Only minimal, meaning-preserving fixes (grammar, spelling, articles, prepositions, punctuation)
        - Guard against polarity/negation reversals, statistical/directional antonyms,
          temporal sequence changes, quantifier scope alterations, and certainty inflation.
        - Support legitimate multi-token grammar, spelling, and function-word fixes.

        Returns:
            (is_permitted, reason, query_fallback)
        """
        if not original or not revised or original.strip() == revised.strip():
            return True, "No meaningful change", None

        import difflib

        # Helper to construct context-aware snippet
        def _get_snippet(s: str) -> str:
            return s[:80] + ("..." if len(s) > 80 else "")

        def _split_sentences(s: str) -> List[str]:
            protected = re.sub(r'\b(Dr|Mr|Mrs|Ms|Prof|et al|i\.e|e\.g|Fig|Figs|Eq|Eqs|Ref|Refs|No|Vol|vs|etc)\.', r'\1<DOT>', s, flags=re.IGNORECASE)
            return [p.replace('<DOT>', '.').strip() for p in re.split(r'(?<=[.!?])\s+', protected) if p.strip()]

        orig_sentences = _split_sentences(original.strip())
        rev_sentences = _split_sentences(revised.strip())

        orig_words = re.findall(r'\b\w+\b', original.lower())
        rev_words = re.findall(r'\b\w+\b', revised.lower())

        if not orig_words or not rev_words:
            return True, "No alphabetic tokens to compare", None

        # ── 1. POLARITY & NEGATION INVERSION CHECK ──
        # A copy editor must never invert a claim by adding/removing negation
        negation_tokens = {"not", "no", "never", "none", "neither", "nor", "cannot", "without", "hardly", "scarcely", "barely"}
        orig_negs = [w for w in orig_words if w in negation_tokens]
        rev_negs = [w for w in rev_words if w in negation_tokens]
        if orig_negs != rev_negs:
            snippet = _get_snippet(original)
            query = (
                f"Author: In the sentence '{snippet}', please confirm whether the statement should be "
                "positive or negative, as the proposed edit alters the polarity of your claim."
            )
            return False, "Meaning alteration: Negation/polarity token added or removed", query

        # ── 2. CORE STATISTICAL / DIRECTIONAL / DOMAIN MEANING CHECKS ──
        # Prevent subtle meaning changes that retain high token similarity
        meaning_checks = [
            (
                "Core directional or statistical antonym swapped",
                {"increase", "increased", "increases", "increasing"},
                {"decrease", "decreased", "decreases", "decreasing"},
                "Author: In the sentence '{snippet}', please confirm whether '{w_orig}' or '{w_rev}' reflects your intended finding, as the edit alters key directional terminology."
            ),
            (
                "Core comparative terminology swapped",
                {"higher", "highest"},
                {"lower", "lowest"},
                "Author: In the sentence '{snippet}', please confirm whether '{w_orig}' or '{w_rev}' reflects your intended finding, as the edit alters key comparative terminology."
            ),
            (
                "Outcome polarity swapped",
                {"positive", "positively"},
                {"negative", "negatively"},
                "Author: In the sentence '{snippet}', please confirm whether the finding is '{w_orig}' or '{w_rev}', as the edit alters the reported outcome."
            ),
            (
                "Statistical hypothesis outcome swapped",
                {"accept", "accepted", "acceptance"},
                {"reject", "rejected", "rejection"},
                "Author: In the sentence '{snippet}', please confirm whether the hypothesis was '{w_orig}' or '{w_rev}'."
            ),
            (
                "Statistical significance swapped",
                {"significant", "significantly"},
                {"insignificant", "insignificantly"},
                "Author: In the sentence '{snippet}', please confirm whether the result was '{w_orig}' or '{w_rev}'."
            ),
            (
                "Presence/absence outcome swapped",
                {"present", "presence"},
                {"absent", "absence"},
                "Author: In the sentence '{snippet}', please confirm whether the factor was '{w_orig}' or '{w_rev}'."
            ),
            (
                "Efficacy / treatment outcome swapped",
                {"effective", "effectively", "efficacy"},
                {"ineffective", "ineffectively", "inefficacy"},
                "Author: In the sentence '{snippet}', please confirm whether the treatment was '{w_orig}' or '{w_rev}'."
            ),
            (
                "Validity outcome swapped",
                {"valid", "validity"},
                {"invalid", "invalidity"},
                "Author: In the sentence '{snippet}', please confirm whether the findings are '{w_orig}' or '{w_rev}'."
            ),
            (
                "Temporal sequence or clinical stage inverted",
                {"before", "prior"},
                {"after", "post", "subsequent"},
                "Author: In the sentence '{snippet}', please confirm whether the stage is '{w_orig}' or '{w_rev}', as the proposed edit alters the chronological sequence."
            ),
            (
                "Clinical procedure timing inverted",
                {"preoperative", "preoperatively", "pre-operative"},
                {"postoperative", "postoperatively", "post-operative"},
                "Author: In the sentence '{snippet}', please confirm whether the intervention is '{w_orig}' or '{w_rev}'."
            ),
            (
                "Quantifier scope altered",
                {"all", "every"},
                {"some", "few", "minority"},
                "Author: In the sentence '{snippet}', please confirm whether your finding applies to '{w_orig}' or '{w_rev}', as the edit alters the scope of your claim."
            ),
            (
                "Quantifier majority/minority altered",
                {"majority", "most"},
                {"minority", "few"},
                "Author: In the sentence '{snippet}', please confirm whether your finding applies to '{w_orig}' or '{w_rev}', as the edit alters the proportion reported."
            ),
            (
                "Inclusion / exclusion criteria swapped",
                {"include", "includes", "included", "including", "inclusive"},
                {"exclude", "excludes", "excluded", "excluding", "exclusive"},
                "Author: In the sentence '{snippet}', please confirm whether the criteria '{w_orig}' or '{w_rev}', as the edit alters the study criteria."
            ),
            (
                "Epistemic certainty of scientific claim altered",
                {"suggest", "suggests", "suggested", "suggesting", "may", "might", "could", "indicate", "indicates", "indicated"},
                {"prove", "proves", "proved", "proving"},
                "Author: In the sentence '{snippet}', please confirm whether you intend to state '{w_orig}' or '{w_rev}', as this alters the epistemic certainty of your claim."
            ),
            (
                "Scientific mechanism or biological effect swapped",
                {"stimulate", "stimulates", "stimulated", "stimulating"},
                {"inhibit", "inhibits", "inhibited", "inhibiting", "inhibition"},
                "Author: In the sentence '{snippet}', please confirm whether the mechanism is '{w_orig}' or '{w_rev}', as the edit alters key scientific findings."
            ),
            (
                "Gene or protein regulation direction swapped",
                {"upregulate", "upregulates", "upregulated", "upregulation"},
                {"downregulate", "downregulates", "downregulated", "downregulation"},
                "Author: In the sentence '{snippet}', please confirm whether the regulation is '{w_orig}' or '{w_rev}', as the edit alters reported expression levels."
            ),
            (
                "Biological proliferation or response direction swapped",
                {"promote", "promotes", "promoted", "promoting"},
                {"suppress", "suppresses", "suppressed", "suppressing", "suppression"},
                "Author: In the sentence '{snippet}', please confirm whether the factor '{w_orig}' or '{w_rev}' the response."
            ),
            (
                "Kinetic or metabolic rate direction swapped",
                {"accelerate", "accelerates", "accelerated", "accelerating"},
                {"decelerate", "decelerates", "decelerated", "decelerating"},
                "Author: In the sentence '{snippet}', please confirm whether the rate was '{w_orig}' or '{w_rev}'."
            ),
            (
                "Receptor pharmacodynamics swapped",
                {"agonist", "agonists"},
                {"antagonist", "antagonists"},
                "Author: In the sentence '{snippet}', please confirm whether the compound functions as an '{w_orig}' or '{w_rev}'."
            ),
            (
                "Activation state swapped",
                {"activate", "activates", "activated", "activation"},
                {"inactivate", "inactivates", "inactivated", "inactivation", "deactivate", "deactivates"},
                "Author: In the sentence '{snippet}', please confirm whether the pathway was '{w_orig}' or '{w_rev}'."
            ),
            (
                "Comparative relationship or inequality swapped",
                {"more", "greater", "higher", "above", "over", ">", "≥", ">="},
                {"less", "fewer", "lower", "below", "under", "<", "≤", "<="},
                "Author: In the sentence '{snippet}', please confirm whether '{w_orig}' or '{w_rev}' reflects your intended finding, as the edit alters comparative direction or inequality."
            ),
            (
                "Inclusion or exclusion relationship swapped",
                {"with", "including", "inclusive"},
                {"without", "excluding", "exclusive", "except"},
                "Author: In the sentence '{snippet}', please confirm whether '{w_orig}' or '{w_rev}' applies, as the edit alters study criteria or condition."
            ),
            (
                "Physiological or anatomical condition polarity swapped",
                {"hypertension", "hyperglycemia", "hyperthyroidism", "hypercalcemia", "hyperkalemia", "hypernatremia", "hyperthermia", "hyperoxia", "hyperplasia", "hypertrophy", "hyperactive", "hypervolemia"},
                {"hypotension", "hypoglycemia", "hypothyroidism", "hypocalcemia", "hypokalemia", "hyponatremia", "hypothermia", "hypoxia", "hypoplasia", "hypotrophy", "hypoactive", "hypovolemia"},
                "Author: In the sentence '{snippet}', please confirm whether '{w_orig}' or '{w_rev}' reflects your intended clinical diagnosis or finding."
            ),
        ]
        for label, set_a, set_b, q_tpl in meaning_checks:
            w_a_orig = next((w for w in orig_words if w in set_a), None)
            w_b_orig = next((w for w in orig_words if w in set_b), None)
            w_a_rev = next((w for w in rev_words if w in set_a), None)
            w_b_rev = next((w for w in rev_words if w in set_b), None)
            if (w_a_orig and w_b_rev and not w_b_orig) or (w_b_orig and w_a_rev and not w_a_orig):
                w_orig = w_a_orig or w_b_orig
                w_rev = w_b_rev or w_a_rev
                snippet = _get_snippet(original)
                query = q_tpl.format(snippet=snippet, w_orig=w_orig, w_rev=w_rev)
                return False, f"Meaning alteration: {label}", query

        # ── 2b. NUMERICAL & QUANTITATIVE DATA INVARIANCE CHECK ──
        # Quantitative data (dosages, sample sizes, p-values, temperatures, measurements, units, percentages)
        # must never be altered or swapped.
        # Journal style conversion between digits and words (e.g., '4' <-> 'four' for numbers 1-9,
        # or '19th' <-> 'nineteenth' for centuries) is permitted, but the numerical value and unit must match in order.
        num_word_map = {
            "zero": 0.0, "one": 1.0, "two": 2.0, "three": 3.0, "four": 4.0,
            "five": 5.0, "six": 6.0, "seven": 7.0, "eight": 8.0, "nine": 9.0, "ten": 10.0,
            "eleven": 11.0, "twelve": 12.0, "thirteen": 13.0, "fourteen": 14.0, "fifteen": 15.0,
            "sixteen": 16.0, "seventeen": 17.0, "eighteen": 18.0, "nineteen": 19.0, "twenty": 20.0,
            "first": 1.0, "second": 2.0, "third": 3.0, "fourth": 4.0, "fifth": 5.0,
            "sixth": 6.0, "seventh": 7.0, "eighth": 8.0, "ninth": 9.0, "tenth": 10.0,
            "eleventh": 11.0, "twelfth": 12.0, "thirteenth": 13.0, "fourteenth": 14.0,
            "fifteenth": 15.0, "sixteenth": 16.0, "seventeenth": 17.0, "eighteenth": 18.0,
            "nineteenth": 19.0, "twentieth": 20.0, "twenty-first": 21.0
        }
        standard_units = {
            "cm", "mm", "m", "km", "kg", "g", "mg", "ug", "μg", "ng", "l", "ml", "ul", "μl",
            "mol", "mmol", "umol", "μmol", "nmol", "pmol", "hz", "khz", "mhz", "ghz",
            "v", "mv", "pa", "kpa", "mpa", "sec", "min", "hr", "day", "days", "week", "weeks",
            "month", "months", "year", "years", "percent", "%", "bpm", "mmhg", "c", "f"
        }
        sorted_units = sorted([u for u in standard_units if u != "%"], key=len, reverse=True)
        unit_alt = "|".join(sorted_units)
        num_pat = rf'(?<![A-Za-z0-9_])([+\-\u2212\u2013]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?)(?:th|st|nd|rd)?(?:\s*([%°]?(?:{unit_alt})\b|%|°c|°f))?'
        sorted_words = sorted(num_word_map.keys(), key=len, reverse=True)
        word_pat = rf'\b(' + '|'.join(sorted_words) + rf')(?:\s*([%°]?(?:{unit_alt})\b|%|°c|°f))?\b'

        def _extract_numeric_tokens(text: str) -> List[Tuple[float, str]]:
            tokens = []
            for m in re.finditer(num_pat, text, re.IGNORECASE):
                try:
                    val_str = m.group(1).replace('\u2212', '-').replace('\u2013', '-')
                    val = float(val_str)
                    u = (m.group(2) or "").lower().lstrip("°")
                    if u in ("percent", "%"):
                        u = "%"
                    elif u not in standard_units:
                        u = ""
                    end_pos = m.end(2) if m.group(2) else m.end(1)
                    tokens.append({"start": m.start(), "end": end_pos, "val": val, "unit": u})
                except ValueError:
                    pass

            for m in re.finditer(word_pat, text.lower()):
                val = num_word_map[m.group(1)]
                u = (m.group(2) or "").lower().lstrip("°")
                if u in ("percent", "%"):
                    u = "%"
                elif u not in standard_units:
                    u = ""
                end_pos = m.end(2) if m.group(2) else m.end(1)
                tokens.append({"start": m.start(), "end": end_pos, "val": val, "unit": u})

            tokens.sort(key=lambda x: x["start"])
            coord_sep_pat = re.compile(r'^\s*(?:[,;/\-–—]|and|or|to|\+/-|±)\s*(?:and|or)?\s*$', re.IGNORECASE)
            for i in range(len(tokens) - 2, -1, -1):
                curr = tokens[i]
                nxt = tokens[i + 1]
                if not curr["unit"] and nxt["unit"]:
                    sep = text[curr["end"]:nxt["start"]]
                    if coord_sep_pat.match(sep):
                        curr["unit"] = nxt["unit"]

            return [(t["val"], t["unit"]) for t in tokens]

        orig_nums = _extract_numeric_tokens(original)
        rev_nums = _extract_numeric_tokens(revised)
        if orig_nums != rev_nums:
            snippet = _get_snippet(original)
            query = (
                f"Author: In the sentence '{snippet}', please confirm your intended numerical data/findings, "
                "as the proposed edit alters numerical values, signs, units, or data ordering."
            )
            return False, "Meaning alteration: Numerical values, units, or quantitative data altered", query

        # ── 2c. MATHEMATICAL INEQUALITY / DIRECTION INVARIANCE CHECK ──
        # Direction of inequality (< vs >, ≤ vs ≥, less than vs greater than) must never be inverted
        orig_ineq = re.findall(r'[<>≤≥]|(?:less|greater)\s+than', original.lower())
        rev_ineq = re.findall(r'[<>≤≥]|(?:less|greater)\s+than', revised.lower())
        if orig_ineq != rev_ineq:
            snippet = _get_snippet(original)
            query = (
                f"Author: In the sentence '{snippet}', please confirm whether '{orig_ineq}' or '{rev_ineq}' reflects "
                "your finding, as the edit alters mathematical inequality or comparison."
            )
            return False, "Meaning alteration: Mathematical inequality direction (< vs >) inverted", query

        # ── 3. EXPLICIT CLARITY / FRAGMENT CHECK ──
        # If the editor/LLM explicitly determined that the sentence is a fragment or discrepancy,
        # speculative rewriting violates copy-editing policy; an Author Query must be raised instead.
        expl_low = (explanation or "").lower() if explanation else ""
        if "fragment" in expl_low or "incomplete" in expl_low:
            snippet = _get_snippet(original)
            query = f"Author: The sentence '{snippet}' appears to be incomplete. Please check and provide the missing text or clarify your intended meaning."
            return False, "Sentence fragment/incomplete: requires author clarification rather than speculative rewriting", query
        if "contradiction" in expl_low or "discrepancy" in expl_low:
            snippet = _get_snippet(original)
            query = f"Author: There appears to be a discrepancy in '{snippet}'. Please check and clarify."
            return False, "Discrepancy/contradiction: requires author clarification rather than speculative rewriting", query

        # Helper to decide if an author query is genuinely needed upon rejection
        def _build_targeted_query(snippet_text: str) -> Optional[str]:
            if not expl_low:
                return None
            is_unclear = any(
                kw in expl_low for kw in [
                    "unclear", "ambiguous", "incoherent", "fragment", "incomplete",
                    "confusing", "contradiction", "discrepancy", "syntax error"
                ]
            )
            if not is_unclear:
                return None

            if "fragment" in expl_low or "incomplete" in expl_low:
                return f"Author: The sentence '{snippet_text}' appears to be incomplete. Please check and provide the missing text or clarify your intended meaning."
            elif "contradiction" in expl_low or "discrepancy" in expl_low:
                return f"Author: There appears to be a discrepancy in '{snippet_text}'. Please check and clarify."
            elif "referent" in expl_low or "unclear reference" in expl_low or "ambiguous reference" in expl_low:
                return f"Author: In the sentence '{snippet_text}', please clarify the reference."
            else:
                return f"Author: The sense of the sentence '{snippet_text}' seems to be unclear. Please, therefore, consider rephrasing it for better clarity."

        # ── 4. SHORT SENTENCE TOLERANCE ──
        # In very short sentences (<= 5 words), changing 1 word (e.g. 'was' -> 'were' or 'colour' -> 'color')
        # drops mathematical similarity ratio to ~0.67, but is a legitimate minimal fix.
        # However, substituting content words (e.g. drug names, nouns, cohort entities) is strictly prohibited.
        if len(orig_words) <= 5 and len(rev_words) <= 5:
            diff_orig = [w for w in orig_words if w not in rev_words]
            diff_rev = [w for w in rev_words if w not in orig_words]
            if len(diff_orig) <= 1 and len(diff_rev) <= 1:
                w1 = diff_orig[0] if diff_orig else ""
                w2 = diff_rev[0] if diff_rev else ""
                if not w1 and not w2:
                    return True, "No token difference", None
                
                function_words_short = {
                    "a", "an", "the", "in", "on", "at", "of", "to", "for", "with", "by", "from",
                    "as", "into", "through", "during", "is", "are", "was", "were", "be", "been",
                    "being", "have", "has", "had", "do", "does", "did", "that", "which", "who",
                    "whom", "this", "these", "those", "it", "its", "they", "them", "their", "and", "or", "but"
                }
                # Disallow high-risk confusables / paronyms in short sentences
                if frozenset({w1.lower(), w2.lower()}) in CONFUSABLE_WORD_PAIRS:
                    snippet = _get_snippet(original)
                    query = _build_targeted_query(snippet)
                    return False, f"Meaning alteration: High-risk confusable '{w1}' substituted with '{w2}' in short sentence", query

                for p1, p2 in PREFIX_OPPOSITIONS:
                    if (w1.lower().startswith(p1) and w2.lower().startswith(p2)) or (w1.lower().startswith(p2) and w2.lower().startswith(p1)):
                        snippet = _get_snippet(original)
                        query = _build_targeted_query(snippet)
                        return False, f"Meaning alteration: Directional/physiological prefix '{w1}' substituted with '{w2}' in short sentence", query

                if (w1.lower() in SEMANTIC_FUNCTION_WORDS or w2.lower() in SEMANTIC_FUNCTION_WORDS) and (w1.lower() != w2.lower()):
                    snippet = _get_snippet(original)
                    query = _build_targeted_query(snippet)
                    return False, f"Meaning alteration: Semantic function word '{w1}' substituted with '{w2}' in short sentence", query

                irregular_verbs = {
                    frozenset({"see", "saw", "seen", "seeing", "sees"}),
                    frozenset({"go", "went", "gone", "going", "goes"}),
                    frozenset({"show", "showed", "shown", "showing", "shows"}),
                    frozenset({"take", "took", "taken", "taking", "takes"}),
                    frozenset({"make", "made", "making", "makes"}),
                    frozenset({"find", "found", "finding", "finds"}),
                    frozenset({"give", "gave", "given", "giving", "gives"}),
                }
                def _stems_short(w: str) -> Set[str]:
                    res = {w}
                    for suff in ["ing", "ed", "es", "s", "ly", "er", "est", "tion", "sion", "ment", "able", "ible"]:
                        if w.endswith(suff) and len(w) > len(suff) + 2:
                            res.add(w[:-len(suff)])
                            if suff in ("ing", "ed", "er", "able"):
                                res.add(w[:-len(suff)] + "e")
                    return res

                is_verb_inflection = (
                    any(w1.lower() in g and w2.lower() in g for g in irregular_verbs)
                    or bool(_stems_short(w1.lower()).intersection(_stems_short(w2.lower())))
                )
                is_spelling = False
                w1_norm = w1.lower().replace("ize", "ise").replace("yze", "yse").replace("our", "or").replace("re", "er").replace("ll", "l").replace("ce", "se")
                w2_norm = w2.lower().replace("ize", "ise").replace("yze", "yse").replace("our", "or").replace("re", "er").replace("ll", "l").replace("ce", "se")
                if w1_norm == w2_norm:
                    is_spelling = True
                else:
                    sp = _get_spell_checker()
                    if sp:
                        w1_known = w1.lower() in sp.word_frequency
                        w2_known = w2.lower() in sp.word_frequency
                        if not w1_known and w2_known and len(w1) >= 4 and len(w2) >= 4:
                            dist = _damerau_levenshtein(w1.lower(), w2.lower())
                            if dist == 1:
                                is_spelling = True
                            elif dist == 2 and len(w1) >= 7 and difflib.SequenceMatcher(None, w1.lower(), w2.lower()).ratio() >= 0.80:
                                is_spelling = True

                if (w1 in function_words_short or not w1) and (w2 in function_words_short or not w2):
                    return True, "Permitted minimal grammar correction in short sentence", None
                if is_verb_inflection or is_spelling:
                    return True, "Permitted minimal spelling/inflection correction in short sentence", None

                # Check numerical equivalence (e.g. 4 <-> four, 19th <-> nineteenth)
                def _parse_num_val(w: str) -> Optional[float]:
                    w_c = re.sub(r'(?:th|st|nd|rd)$', '', w.lower())
                    try:
                        return float(w_c)
                    except ValueError:
                        return num_word_map.get(w.lower())

                v1 = _parse_num_val(w1) if w1 else None
                v2 = _parse_num_val(w2) if w2 else None
                if v1 is not None and v2 is not None and v1 == v2:
                    return True, "Permitted numerical style formatting in short sentence", None

                is_symbol_unit = (
                    ("%" in original or "%" in revised)
                    and (w1 in ("percent", "percentage", "") and w2 in ("percent", "percentage", ""))
                )
                if is_symbol_unit:
                    return True, "Permitted symbol/word formatting in short sentence", None

                snippet = _get_snippet(original)
                query = _build_targeted_query(snippet)
                return False, f"Meaning alteration: Content word '{w1}' substituted with '{w2}' in short sentence", query

        # ── 5. STRUCTURAL SENTENCE COUNT CHECK ──
        if len(orig_sentences) != len(rev_sentences):
            snippet = _get_snippet(orig_sentences[0] if orig_sentences else original)
            query = _build_targeted_query(snippet)
            return False, "Sentence count altered (merging or splitting sentences violates copy-editing scope)", query

        # ── 6. REORDERING CHECK ──
        if len(orig_sentences) > 1 and len(rev_sentences) > 1:
            best_orig_indices = []
            for r_s in rev_sentences:
                r_w = re.findall(r'\b\w+\b', r_s.lower())
                best_sim = -1.0
                best_idx = 0
                for idx, o_s in enumerate(orig_sentences):
                    o_w = re.findall(r'\b\w+\b', o_s.lower())
                    sim = difflib.SequenceMatcher(None, o_w, r_w).ratio() if o_w and r_w else 0.0
                    if sim > best_sim:
                        best_sim = sim
                        best_idx = idx
                best_orig_indices.append(best_idx)
            if best_orig_indices != sorted(best_orig_indices):
                return False, "Sentence order was rearranged; violates strict copy-editing policy", None

        # ── 7. WORD-LEVEL & CHAR-LEVEL SIMILARITY CHECK ──
        matcher = difflib.SequenceMatcher(None, orig_words, rev_words)
        word_ratio = matcher.ratio()
        char_ratio = difflib.SequenceMatcher(None, original.lower(), revised.lower()).ratio()

        # Closed-class function words & spelling helper for legitimate minimal corrections
        function_words = {
            "a", "an", "the", "in", "on", "at", "of", "to", "for", "with", "by", "from",
            "as", "into", "through", "during", "is", "are", "was", "were", "be", "been",
            "being", "have", "has", "had", "do", "does", "did", "that", "which", "who",
            "whom", "this", "these", "those", "it", "its", "they", "them", "their", "and", "or", "but",
            "while", "whereas", "both", "either", "neither", "also", "then", "thus", "therefore",
            "however", "moreover", "furthermore", "so", "such", "not", "no", "if", "than",
            "there", "here", "when", "where", "why", "how", "all", "any", "some", "can", "could",
            "may", "might", "must", "shall", "should", "will", "would", "up", "down", "out", "over"
        }

        def _is_spelling_or_inflection(w1: str, w2: str) -> bool:
            w1_l, w2_l = w1.lower(), w2.lower()
            if w1_l == w2_l:
                return True
            if frozenset({w1_l, w2_l}) in CONFUSABLE_WORD_PAIRS:
                return False
            for p1, p2 in PREFIX_OPPOSITIONS:
                if (w1_l.startswith(p1) and w2_l.startswith(p2)) or (w1_l.startswith(p2) and w2_l.startswith(p1)):
                    return False
            if (w1_l in SEMANTIC_FUNCTION_WORDS or w2_l in SEMANTIC_FUNCTION_WORDS) and (w1_l != w2_l):
                return False
            w1_norm = w1_l.replace("ize", "ise").replace("yze", "yse").replace("our", "or").replace("re", "er").replace("ll", "l").replace("ce", "se")
            w2_norm = w2_l.replace("ize", "ise").replace("yze", "yse").replace("our", "or").replace("re", "er").replace("ll", "l").replace("ce", "se")
            if w1_norm == w2_norm:
                return True
            for grp in IRREGULAR_FORMS:
                if w1_l in grp and w2_l in grp:
                    return True
            if _extract_morphological_stems(w1_l).intersection(_extract_morphological_stems(w2_l)):
                return True
            sp = _get_spell_checker()
            if sp:
                w1_known = w1_l in sp.word_frequency
                w2_known = w2_l in sp.word_frequency
                if w1_known and w2_known:
                    return False
                if not w2_known:
                    return False
                if not w1_known and w2_known:
                    if len(w1_l) >= 4 and len(w2_l) >= 4:
                        dist = _damerau_levenshtein(w1_l, w2_l)
                        if dist == 1:
                            return True
                        if dist == 2 and len(w1_l) >= 7 and difflib.SequenceMatcher(None, w1_l, w2_l).ratio() >= 0.80:
                            return True
            return False

        # If word ratio < 0.72, check if changes are legitimate minimal copy-editing operations:
        # (typos, regional spelling, punctuation, function words, articles)
        if word_ratio < 0.72:
            length_ratio = len(rev_words) / max(1, len(orig_words))
            if 0.75 <= length_ratio <= 1.25 and char_ratio >= 0.78:
                unmatched_orig = []
                unmatched_rev = []
                for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                    if tag in ("replace", "delete"):
                        unmatched_orig.extend(orig_words[i1:i2])
                    if tag in ("replace", "insert"):
                        unmatched_rev.extend(rev_words[j1:j2])
                all_explained = True
                for w in unmatched_orig:
                    if w in function_words and w not in SEMANTIC_FUNCTION_WORDS:
                        continue
                    if any(_is_spelling_or_inflection(w, r) for r in unmatched_rev):
                        continue
                    all_explained = False
                    break
                if all_explained:
                    for r in unmatched_rev:
                        if r in function_words and r not in SEMANTIC_FUNCTION_WORDS:
                            continue
                        if any(_is_spelling_or_inflection(w, r) for w in unmatched_orig):
                            continue
                        all_explained = False
                        break
                if all_explained:
                    return True, "Permitted minimal copy-editing correction (spelling/grammar/function-word harmonization)", None

            snippet = _get_snippet(original)
            query = _build_targeted_query(snippet)
            return False, f"Extensive rewording/paraphrasing detected (similarity {word_ratio:.2f} < 0.72; violates copy-editing scope)", query

        # ── 8. SENTENCE-LEVEL SIMILARITY CHECK ──
        if len(orig_sentences) == len(rev_sentences):
            for o_s, r_s in zip(orig_sentences, rev_sentences):
                o_w = re.findall(r'\b\w+\b', o_s.lower())
                r_w = re.findall(r'\b\w+\b', r_s.lower())
                if len(o_w) >= 6 and len(r_w) >= 6:
                    s_ratio = difflib.SequenceMatcher(None, o_w, r_w).ratio()
                    if s_ratio < 0.65:
                        s_char_ratio = difflib.SequenceMatcher(None, o_s.lower(), r_s.lower()).ratio()
                        if s_char_ratio < 0.78:
                            snippet = _get_snippet(o_s)
                            query = _build_targeted_query(snippet)
                            return False, f"Sentence-level rewording detected in '{snippet}' (similarity {s_ratio:.2f} < 0.65)", query

        # ── 8b. SUBSTANTIVE OPEN-CLASS CONTENT WORD INVARIANCE CHECK ──
        # Conservative safeguard against silent substitutions of named entities, medical terms,
        # drugs, cohorts, outcomes, and diagnoses (e.g. Cohort Alpha -> Beta, morphine -> codeine, melanoma -> lymphoma).
        # Any lexical replacement must be explained by legitimate copy-editing operations:
        # (function words, numerical equivalents, compounding, spelling/regional variants, or morphological stems).
        def _is_legitimate_word_pair(w1: str, w2: str) -> bool:
            w1_l, w2_l = w1.lower(), w2.lower()
            if w1_l == w2_l:
                return True
            if frozenset({w1_l, w2_l}) in CONFUSABLE_WORD_PAIRS:
                return False
            for p1, p2 in PREFIX_OPPOSITIONS:
                if (w1_l.startswith(p1) and w2_l.startswith(p2)) or (w1_l.startswith(p2) and w2_l.startswith(p1)):
                    return False
            if (w1_l in SEMANTIC_FUNCTION_WORDS or w2_l in SEMANTIC_FUNCTION_WORDS) and (w1_l != w2_l):
                return False
            if w1_l in function_words and w2_l in function_words:
                return True
            if w1_l in num_word_map or w2_l in num_word_map:
                return True
            abbreviations = {
                "fig": "figure", "figs": "figures",
                "eq": "equation", "eqs": "equations",
                "ref": "reference", "refs": "references",
                "vol": "volume", "vols": "volumes",
                "no": "number", "nos": "numbers",
                "sec": "section", "secs": "sections",
                "app": "appendix", "apps": "appendices",
                "para": "paragraph", "paras": "paragraphs",
                "dept": "department", "univ": "university",
                "vs": "versus", "etc": "et cetera"
            }
            if abbreviations.get(w1_l) == w2_l or abbreviations.get(w2_l) == w1_l:
                return True
            for grp in IRREGULAR_FORMS:
                if w1_l in grp and w2_l in grp:
                    return True
            # Regional spelling normalization
            norm1 = w1_l.replace("ize", "ise").replace("yze", "yse").replace("our", "or").replace("re", "er").replace("ll", "l").replace("ce", "se")
            norm2 = w2_l.replace("ize", "ise").replace("yze", "yse").replace("our", "or").replace("re", "er").replace("ll", "l").replace("ce", "se")
            if norm1 == norm2:
                return True
            # Morphological stem sharing (inflection/derivation of the EXACT SAME lemma)
            if _extract_morphological_stems(w1_l).intersection(_extract_morphological_stems(w2_l)):
                return True
            # Spelling similarity for typos ONLY if w1 is an actual non-word and w2 is a valid dictionary word!
            sp = _get_spell_checker()
            if sp:
                w1_known = w1_l in sp.word_frequency
                w2_known = w2_l in sp.word_frequency
                if w1_known and w2_known:
                    # Both are distinct valid dictionary words with different roots - NOT a typo!
                    return False
                if not w2_known:
                    # w2 is not even an English dictionary word (e.g. specialized medical drug/term like prednisolone, vincristine)
                    # Cannot confidently classify as a typo fix!
                    return False
                if not w1_known and w2_known:
                    if len(w1_l) >= 4 and len(w2_l) >= 4:
                        dist = _damerau_levenshtein(w1_l, w2_l)
                        if dist == 1:
                            return True
                        if dist == 2 and len(w1_l) >= 7 and difflib.SequenceMatcher(None, w1_l, w2_l).ratio() >= 0.80:
                            return True
            return False

        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "replace":
                o_chunk = orig_words[i1:i2]
                r_chunk = rev_words[j1:j2]
                # Allow compounding / hyphenation changes: e.g. co-operate <-> cooperate
                if "".join(o_chunk).replace("-", "") == "".join(r_chunk).replace("-", ""):
                    continue
                # If all words in both chunks are function words (e.g. in order to -> to), permitted
                if all(w in function_words for w in o_chunk) and all(w in function_words for w in r_chunk):
                    if any(w in SEMANTIC_FUNCTION_WORDS for w in o_chunk) or any(w in SEMANTIC_FUNCTION_WORDS for w in r_chunk):
                        # Contains semantic function words (quantifiers, inclusion/exclusion, certainty, etc.)
                        pass
                    else:
                        continue
                # Verify that each content word in o_chunk has a legitimate copy-editing counterpart in r_chunk
                for w_o in o_chunk:
                    if w_o in function_words and w_o not in SEMANTIC_FUNCTION_WORDS:
                        continue
                    if not any(_is_legitimate_word_pair(w_o, w_r) for w_r in r_chunk):
                        snippet = _get_snippet(original)
                        query = _build_targeted_query(snippet)
                        return False, f"Meaning alteration: Substantive content word '{w_o}' substituted with '{r_chunk}'", query
                # Verify that no unexplained new content word was introduced in r_chunk
                for w_r in r_chunk:
                    if w_r in function_words and w_r not in SEMANTIC_FUNCTION_WORDS:
                        continue
                    if not any(_is_legitimate_word_pair(w_o, w_r) for w_o in o_chunk):
                        snippet = _get_snippet(original)
                        query = _build_targeted_query(snippet)
                        return False, f"Meaning alteration: Unverified content word '{w_r}' introduced from '{o_chunk}'", query

        return True, "Permitted minimal copy-editing correction", None

    def apply_batch(
        self,
        paragraphs: List[Paragraph],
        dry_run: bool = False,
    ) -> List[Tuple[Paragraph, List[RuleResult]]]:
        if self.client is None or genai_types is None or not paragraphs:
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

CRITICAL EDITING POLICY & STRICT JSD/SAGE RESTRICTIONS:
1. STRICT COPY-EDITING ONLY — ABSOLUTELY NO REWRITING OR PARAPHRASING:
   - Rewriting or rephrasing does NOT fall within the purview of copy editing.
   - DO NOT rewrite correct sentences merely to make them sound more polished.
   - DO NOT smooth transitions or rearrange sentences or paragraphs to improve readability.
   - DO NOT restructure content or revise language in ways that alter the author's intent or voice.
   - DO NOT introduce stylistic preferences unsupported by approved rules.
   - Preserve original sentence count, sentence order, and paragraph structure at all times.
2. MINIMAL MEANING-PRESERVING CORRECTIONS:
   - Only correct definite errors: typos, regional spelling consistency ({self.target_language}), subject-verb agreement, verb tense consistency, missing/incorrect articles or prepositions, and punctuation.
   - If a sentence is grammatically valid and understandable, even if stylistically unusual or complex, LEAVE IT UNTOUCHED.
3. AUTHOR QUERY FOR UNRESOLVABLE/AMBIGUOUS ISSUES:
   - When an issue cannot be resolved without guessing the author's intended meaning, DO NOT guess or rewrite. You MUST raise an AUTHOR QUERY.
   - All author query explanations MUST be formatted according to SAGE conventions and begin with "Author: ".
   - Standard query formats:
     * Unclear meaning: "Author: The sense of the sentence '{{sentence_snippet}}' seems to be unclear. Please, therefore, consider rephrasing it for better clarity."
     * Incomplete sentence: "Author: The sentence '{{sentence_snippet}}' appears to be incomplete. Please check and provide the missing text or clarify your intended meaning."
     * Ambiguous reference: "Author: In the sentence '{{sentence_snippet}}', please clarify what '{{referent}}' refers to."
     * Discrepancy: "Author: There appears to be a discrepancy in '{{sentence_snippet}}'. Please check and clarify."

TYPES OF SEMANTIC/CLARITY ISSUES (Return as AUTHOR_QUERY):
- "INCOMPLETE_SENTENCE": Fragmented clauses missing a main clause (e.g., "Because the finite-volume method provides a conservative solution.").
- "UNCLEAR_REFERENCE": Ambiguous pronouns or references where the referent is unclear (e.g., "applied to this, which improved the result" where "this" is ambiguous).
- "DISCREPANCY": Internal contradictions or discrepancies within the paragraph (e.g., "The method is independent of mesh resolution. Its accuracy strongly depends on mesh resolution.").
- "UNCLEAR_MEANING": Semantically incoherent text, missing necessary context, or text impossible to interpret confidently without author clarification.

Output Format:
Your response MUST be a valid JSON array of objects.
For each paragraph, if permitted minimal copy-editing corrections are made:
- "id": paragraph ID
- "revised_text": revised paragraph text (containing ONLY permitted minimal corrections, preserving original sentence structure/voice)
- "explanation": brief explanation of corrections
- "author_query_type": null

If an Author Query is needed (incomplete sentence, unclear meaning, discrepancy, or unclear reference):
- "id": paragraph ID
- "revised_text": null
- "explanation": The exact query message addressed politely to the author (starting with "Author: ").
- "author_query_type": One of "INCOMPLETE_SENTENCE", "UNCLEAR_REFERENCE", "DISCREPANCY", "UNCLEAR_MEANING", "MISSING_INFORMATION"

If no changes are needed, omit that paragraph from the output.

Input JSON:
{json.dumps(prompt_data, indent=2)}
"""
            max_retries = getattr(self, "max_retries", 1)
            batch_success = False
            for attempt in range(max_retries):
                if not self._has_budget_remaining("apply_batch", min_needed_ms=3000.0):
                    break
                _t_api = time.perf_counter()
                try:
                    config = self._build_generate_content_config(response_mime_type="application/json")
                    response = self.client.models.generate_content(
                        model=self.model_name,
                        contents=prompt,
                        config=config,
                    )
                    api_wait_ms = (time.perf_counter() - _t_api) * 1000
                    _t_local = time.perf_counter()
                    response_text = (response.text or "").strip()
                    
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
                                # Generate Author Query following SAGE standards
                                q_text = (explanation or "Please clarify this passage.").strip()
                                if not q_text.startswith("Author:"):
                                    q_text = f"Author: {q_text}"
                                results_map[pid].append(RuleResult(
                                    rule_id="AUTHOR_QUERY",
                                    status="Fail",
                                    message=f"[{aq_type}] {q_text}",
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
                                # Validate against strict copy-editing scope: forbid paraphrasing/rewriting
                                is_valid, reject_reason, query_fallback = self.validate_copy_editing_scope(
                                    orig_para.text, revised, explanation=explanation
                                )
                                if not is_valid:
                                    logger.info("Rejected LLM revision for para %s: %s", pid, reject_reason)
                                    if query_fallback:
                                        results_map[pid].append(RuleResult(
                                            rule_id="AUTHOR_QUERY",
                                            status="Fail",
                                            message=f"[UNCLEAR_MEANING] {query_fallback}",
                                            original=orig_para.text,
                                            corrected="",
                                            fix_id=str(uuid.uuid4()),
                                            category="Author Query",
                                            severity="Warning",
                                            accepted=False,
                                            char_start=0,
                                            char_end=len(orig_para.text)
                                        ))
                                    continue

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
                                p.id: [r.model_dump() for r in results_map[p.id]]
                                for p in batch
                            }
                            AnalysisTracker.record_completed_batch(
                                document_id=self.document_id,
                                batch_items=batch_items,
                                results_by_id=results_by_id,
                                condition_id=condition_id,
                                condition_version=self.condition_version,
                                model_name=self.model_name,
                            )
                        except Exception as e:
                            logger.error("Failed to record completed batch in AnalysisTracker: %s", e)

                    local_ms = (time.perf_counter() - _t_local) * 1000
                    self._record_gemini_timing(
                        stage="apply_batch", model=self.model_name,
                        batch_index=i, attempt=attempt + 1, max_retries=max_retries,
                        api_wait_ms=api_wait_ms, local_ms=local_ms,
                        sleep_ms=0.0, outcome="SUCCESS"
                    )
                    batch_success = True
                    break # Success, break out of retry loop
                
                except Exception as e:
                    api_wait_ms = (time.perf_counter() - _t_api) * 1000
                    error_class = e.__class__.__name__
                    status_code = getattr(e, "code", "N/A")
                    api_message = _sanitize_error_message(getattr(e, "message", str(e)), getattr(self, "api_key", None))
                    is_non_retry = _is_non_retryable_error(e)
                    is_timeout = "Timeout" in error_class or "timed out" in api_message.lower()
                    err_category = "TimeoutException" if is_timeout else error_class
                    sleep_ms = 500.0 if (not is_non_retry and not is_timeout and attempt < max_retries - 1) else 0.0
                    self._record_gemini_timing(
                        stage="apply_batch", model=self.model_name,
                        batch_index=i, attempt=attempt + 1, max_retries=max_retries,
                        api_wait_ms=api_wait_ms, local_ms=0.0,
                        sleep_ms=sleep_ms, outcome="FAILED",
                        http_status=status_code, error_category=err_category,
                        used_fallback=True
                    )
                    q_info = _inspect_error_quota_info(e)
                    if q_info.get("status") or q_info.get("reason") or q_info.get("quota_limit") or q_info.get("is_daily_or_billing_exhausted"):
                        logger.info(
                            "[GEMINI_QUOTA_DIAGNOSTIC] status=%s reason=%s limit=%s metric=%s id=%s retry_delay=%s exhausted=%s",
                            q_info.get("status"), q_info.get("reason"), q_info.get("quota_limit"),
                            q_info.get("quota_metric"), q_info.get("quota_id"), q_info.get("retry_delay"),
                            q_info.get("is_daily_or_billing_exhausted")
                        )
                    logger.warning(
                        "Gemini batch error (batch=%d attempt=%d/%d) [%s] HTTP=%s key_set=%s: %s (api_wait_ms=%.1f)",
                        i, attempt + 1, max_retries,
                        error_class, status_code, bool(self.api_key), api_message, api_wait_ms
                    )
                    if is_non_retry:
                        logger.warning("Gemini error is non-retryable; disabling Gemini handler for this run.")
                        self.client = None
                        break
                    if is_timeout:
                        break
                    if attempt < max_retries - 1:
                        if not self._has_budget_remaining("apply_batch", min_needed_ms=3000.0):
                            break
                        time.sleep(0.5)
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
                                        model_name=self.model_name
                                    )
                            except Exception as err:
                                logger.error("Failed to record batch failure: %s", err)
            
            # Add a small delay between batches to respect free tier rate limits (15 RPM)
            # 15 RPM = 1 request every 4 seconds.
            if i + batch_size < len(missing_paragraphs):
                time.sleep(0.2)

        # Return results aligned with the original input list
        return [(p, results_map.get(p.id, [])) for p in paragraphs]


def verify_gemini_citation_match(
    gemini_res: Optional[Dict[str, Any]],
    references: List[Dict[str, Any]],
    citation: Dict[str, Any]
) -> Tuple[str, Optional[Dict[str, Any]], Optional[str]]:
    """
    Validates Gemini's citation match suggestion against actual extracted reference text.
    Enforces that evidence must genuinely exist in the extracted reference entry.

    Returns:
        (outcome, matched_reference_dict, evidence_or_reason)
        outcomes: 'MATCHED' | 'NEEDS_REVIEW' | 'UNMATCHED'
    """
    if not gemini_res or not isinstance(gemini_res, dict):
        return "UNMATCHED", None, None

    decision = str(gemini_res.get("decision", "")).upper()
    reason = str(gemini_res.get("reason", ""))

    if decision in ("AMBIGUOUS", "NEEDS_REVIEW"):
        return "NEEDS_REVIEW", None, reason or "Ambiguous candidate reference matches"

    if decision != "MATCHED":
        return "UNMATCHED", None, None

    matched_idx = gemini_res.get("matched_index")
    if matched_idx is None or not isinstance(matched_idx, int):
        return "UNMATCHED", None, None

    if matched_idx < 0 or matched_idx >= len(references):
        logger.warning("Gemini returned out-of-bounds reference index %s (len=%d)", matched_idx, len(references))
        return "UNMATCHED", None, None

    ref = references[matched_idx]
    ref_raw = ref.get("raw", "") if isinstance(ref, dict) else str(ref)
    ref_raw_clean = " ".join(ref_raw.lower().split())

    confidence = float(gemini_res.get("confidence", 0.0) or 0.0)
    if confidence < 0.80:
        return "NEEDS_REVIEW", ref, f"Candidate match with moderate confidence ({confidence:.2f}): {reason}"

    evidence = str(gemini_res.get("evidence") or "").strip()
    if not evidence:
        return "UNMATCHED", None, None

    evidence_clean = " ".join(evidence.lower().split())
    # Verify that evidence snippet exists in reference text
    if evidence_clean not in ref_raw_clean:
        ev_words = [w for w in re.findall(r'\b[a-zA-Z]{3,}\b', evidence_clean) if w not in {"the", "and", "for", "with"}]
        if not ev_words or not all(w in ref_raw_clean for w in ev_words[:3]):
            logger.warning("Gemini citation match rejected: evidence '%s' not found in reference entry '%s'", evidence, ref_raw[:60])
            return "UNMATCHED", None, None

    # Guard against conflicting organizations
    cit_auth = citation.get("author", "").strip().lower()
    if cit_auth in ("unesco", "who", "cdc", "unicef", "fda", "nih", "oecd"):
        known_org_names = {
            "unesco": ["unesco", "united nations educational"],
            "who": ["who", "world health organization"],
            "cdc": ["cdc", "centers for disease control"],
            "unicef": ["unicef", "united nations children"],
            "fda": ["fda", "food and drug administration"],
            "nih": ["nih", "national institutes of health"],
            "oecd": ["oecd", "organisation for economic"],
        }
        valid_indicators = known_org_names.get(cit_auth, [cit_auth])
        if not any(ind in ref_raw_clean for ind in valid_indicators):
            logger.warning("Gemini citation match rejected: organization '%s' not substantiated by reference", cit_auth)
            return "UNMATCHED", None, None

    return "MATCHED", ref, evidence

