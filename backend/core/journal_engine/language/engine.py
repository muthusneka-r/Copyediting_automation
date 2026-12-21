import os
import re
from collections import Counter
import json
import uuid
import logging
from typing import List, Tuple, Optional, Dict, Any

logger = logging.getLogger(__name__)
from journal_engine.dom import DocumentDOM, Paragraph
from journal_engine.rules.engine import RuleResult
from .context import ContextScanner
from .consistency import ConsistencyChecker
from .handlers import SpellingHandler, GrammarHandler, GeneralSpellChecker, GeminiLLMHandler

class LanguageEngine:
    def __init__(
        self,
        target_language: str,
        config_dir: str,
        gemini_api_key: Optional[str] = None,
        profile: Optional[Dict[str, Any]] = None,
        document_id: Optional[str] = None,
        condition_version: str = "2.0-flash-clarity-v1",
        model_name: Optional[str] = None,
    ):
        self.profile = profile or {}
        profile_lang = self.profile.get("language_variant")
        if profile_lang:
            self.target_language = profile_lang.lower()
        else:
            self.target_language = target_language.lower()
        self.config_dir = config_dir
        self.document_id = document_id
        self.condition_version = condition_version
        self.model_name = (model_name or "").strip() or None

        # Load configs
        self.spelling_config    = self._load_json("spelling.json")
        self.vocabulary_config  = self._load_json("vocabulary_rules.json")
        self.protected_words    = self._load_json("protected_words.json").get("protected_words", [])

        self.scanner = ContextScanner()
        self.consistency_checker = ConsistencyChecker(os.path.join(config_dir, "spelling.json"))

        self.llm_handler = None
        if gemini_api_key:
            print("[LanguageEngine] Gemini API state: CONFIGURED (key provided)")
            self.llm_handler = GeminiLLMHandler(
                self.target_language,
                gemini_api_key,
                profile=self.profile,
                document_id=self.document_id,
                condition_version=self.condition_version,
                model_name=self.model_name,
            )
        else:
            print("[LanguageEngine] Gemini API state: NOT CONFIGURED (no key provided)")

        # Initialize LanguageTool once at the LanguageEngine level and share with handlers
        self.language_tool = None
        try:
            from journal_engine.language.shared_tool import get_language_tool
            tl = self.target_language.lower()
            if "uk" in tl or "gb" in tl or "oxford" in tl:
                lang_code = "en-GB"
            elif "au" in tl or "macquarie" in tl:
                lang_code = "en-AU"
            else:
                lang_code = "en-US"
            self.language_tool = get_language_tool(lang_code)
        except Exception as e:
            logger.debug("Failed to initialize LanguageTool in LanguageEngine: %s", e)
            self.language_tool = None

        # Initialize handlers — order matters:
        # 1. SpellingHandler  : UK/US variant corrections + suffix rules + vocabulary
        # 2. GeneralSpellChecker : genuine typos (recieve, accomodate, etc.)
        # 3. GrammarHandler   : grammar (if LanguageTool installed)
        self.handlers = [
            SpellingHandler(
                self.target_language,
                self.spelling_config,
                self.protected_words,
                vocabulary_config=self.vocabulary_config,
                profile=self.profile,
                llm_handler=self.llm_handler
            ),
            GeneralSpellChecker(
                self.target_language,
                self.protected_words,
                spelling_config=self.spelling_config,
                llm_handler=self.llm_handler,
                profile=self.profile,
                language_tool=self.language_tool
            ),
        ]

        self.handlers.append(
            GrammarHandler(
                self.target_language,
                self._load_json("grammar_rules.json"),
                protected_words=self.protected_words,
                llm_handler=self.llm_handler,
                language_tool=self.language_tool,
                profile=self.profile
            )
        )


    def _load_json(self, filename: str) -> dict:
        path = os.path.join(self.config_dir, filename)
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}

    def _safe_text_for_para(self, para: Paragraph) -> Optional[str]:
        """
        Build a processable text string from a paragraph by masking protected
        runs with placeholder tokens so handlers don't touch them.
        Returns (safe_text, mask_map) where mask_map maps placeholder → original.
        """
        # If EVERY run is protected, skip the paragraph entirely
        if para.runs and all(
            r.is_protected or r.is_quote or r.is_url or r.is_citation
            for r in para.runs if r.text.strip()
        ):
            return None
        return para.text

    def process_document(
        self,
        dom: DocumentDOM,
        dry_run: bool = False,
        full_text: Optional[str] = None,
        doc_dom: Optional[DocumentDOM] = None,
    ) -> Tuple[DocumentDOM, List[RuleResult], dict]:
        # 1. Pre-process to identify contexts across ALL paragraphs
        self.scanner.scan_document(dom)

        # 1b. Context-aware proper-noun and author-name protection
        from .proper_nouns import ProperNounExtractor
        doc_proper_nouns, doc_author_names = ProperNounExtractor.extract_document_proper_nouns(
            dom=dom,
            full_text=full_text,
            doc_dom=doc_dom,
        )

        pre_classifications = {}
        if self.llm_handler and hasattr(self.llm_handler, "classify_proper_nouns_batch"):
            uncertain_candidates = []
            seen_words = set()
            word_pattern = re.compile(r'\b[a-zA-Z]{4,}\b')
            for p in dom.raw_paragraphs:
                if p.is_heading or p.is_reference or p.text.strip().startswith("<Auth>"):
                    continue
                for m in word_pattern.finditer(p.text):
                    w = m.group(0)
                    w_low = w.lower()
                    if (
                        w[0].isupper()
                        and not w.isupper()
                        and w_low not in doc_proper_nouns
                        and w_low not in self.protected_words
                        and w_low not in seen_words
                    ):
                        seen_words.add(w_low)
                        ctx = p.text[max(0, m.start() - 30):min(len(p.text), m.end() + 30)]
                        uncertain_candidates.append({"word": w, "context": ctx})

            if uncertain_candidates:
                pre_classifications = self.llm_handler.classify_proper_nouns_batch(uncertain_candidates)
                for w_low, entry in pre_classifications.items():
                    if entry.get("is_proper_noun"):
                        doc_proper_nouns.add(w_low)

        spell_checker = next((h for h in self.handlers if isinstance(h, GeneralSpellChecker)), None)
        if spell_checker:
            spell_checker.set_document_context(
                document_proper_nouns=doc_proper_nouns,
                document_author_names=doc_author_names,
                pre_classifications=pre_classifications,
            )

        grammar_handler = next((h for h in self.handlers if isinstance(h, GrammarHandler)), None)
        if grammar_handler:
            grammar_handler.set_document_context(
                document_proper_nouns=doc_proper_nouns,
                document_author_names=doc_author_names,
                pre_classifications=pre_classifications,
            )


        # Phase 2: AI Verification (Batched for Rate Limits)
        all_results = []
        if self.llm_handler:
            # We pass all paragraphs at once to let the handler batch them efficiently
            # Note: The AI handler will use its own LLM logic to review paragraphs
            ai_batch_results = self.llm_handler.apply_batch(dom.raw_paragraphs, dry_run=dry_run)
            
            # Merge results back
            for para, ai_results in ai_batch_results:
                if ai_results and self.profile.get("publisher") == "Wiley":
                    # Link each AI finding to its paragraph, so it gets Accept / Add comment.
                    from journal_engine.wiley.spelling import refine_results
                    index = next(i for i, p in enumerate(dom.raw_paragraphs) if p is para)
                    ai_results = refine_results(ai_results, para.text)
                    for res in ai_results:
                        res.para_index = index
                if ai_results:
                    all_results.extend(ai_results)
                    # For dry_run=False, we'd need to actually replace the text in `para`,
                    # but for this engine architecture, `RuleEngine.apply_confirmed_fixes` 
                    # will handle final text replacements based on User approval of `RuleResult`.

        # Phase 3: Consistency Report
        consistency_report = self.consistency_checker.check(dom)

        wiley_counts = None
        if self.profile.get("publisher") == "Wiley":
            wiley_counts = Counter(
                w for p in dom.raw_paragraphs for w in re.findall(r"[a-z]+", p.text.lower()))

        # Send all paragraphs to LanguageTool in a few large requests instead of one request each.
        if grammar_handler:
            _masks = [r'\{rpmetadata-[^}]*\}', r'[a-zA-Z]*\\[a-zA-Z]+']
            _texts = []
            for _p in dom.raw_paragraphs:
                if not _p.text.strip() or _p.text.strip().startswith("<Auth>"):
                    continue
                _t = _p.text
                for _pat in _masks:
                    _t = re.sub(_pat, lambda m: " " * len(m.group(0)), _t)
                _texts.append(_t)
            grammar_handler.prefetch(_texts)

        # 3. Apply handlers to every paragraph in raw_paragraphs
        for para_index, para in enumerate(dom.raw_paragraphs):

            # Skip paragraphs where ALL content is protected
            # (e.g. a paragraph that is purely a URL or a full citation)
            # BUT process paragraphs that have mixed protected/normal runs —
            # those are handled at the run level inside handlers.
            if para.runs and all(
                r.is_protected or r.is_quote or r.is_url or r.is_citation
                for r in para.runs if r.text.strip()
            ):
                continue

            # Skip empty paragraphs (no meaningful text to check)
            if not para.text.strip():
                continue

            # Skip author name paragraphs to prevent false positive spelling corrections on proper nouns
            if para.text.strip().startswith("<Auth>"):
                continue

            current_text = para.text

            # ── PROTECT STRUCTURAL & MATH TOKENS ─────────────────────────────────
            # Mask out {rpmetadata-Start}, LaTeX like S\phi, d\Omega etc.
            # We replace them with spaces of the same length so character offsets
            # remain perfectly aligned for any genuine issues found elsewhere in the paragraph.
            mask_patterns = [
                r'\{rpmetadata-[^}]*\}',    # Custom metadata tags
                r'[a-zA-Z]*\\[a-zA-Z]+',    # LaTeX-style math commands (e.g. \phi, S\phi)
            ]
            for pat in mask_patterns:
                current_text = re.sub(pat, lambda m: " " * len(m.group(0)), current_text)
            # ─────────────────────────────────────────────────────────────────────

            para_results = []

            for handler in self.handlers:
                current_text, results = handler.apply(
                    current_text, para=para, dry_run=dry_run
                )
                from journal_engine.rules.engine import compute_nav_context
                for res in results:
                    if res.char_start >= 0 and res.char_end > res.char_start:
                        is_valid, reason = para.validate_issue_against_source(
                            res.char_start, res.char_end, res.original
                        )
                        if not is_valid:
                            logger.debug("Discarding language issue '%s' (Original: '%s'): %s", res.rule_id, res.original, reason)
                            continue

                    res.para_index = para_index
                    if not res.fix_id:
                        res.fix_id = str(uuid.uuid4())
                    if res.char_start >= 0 and not res.nav_context:
                        res.nav_context, res.nav_offset = para.compute_source_nav_context(res.char_start, res.char_end)
                    para_results.append(res)

            if self.profile.get("publisher") == "Wiley":
                from journal_engine.wiley.spelling import refine_results
                para_results = refine_results(para_results, para.text, wiley_counts)

            all_results.extend(para_results)

            # Only write text back in live (non-dry-run) mode
            if not dry_run and current_text != para.text:
                for res in para_results:
                    if res.original and res.corrected:
                        replace_text_in_paragraph_runs(para, res.original, res.corrected)

        return dom, all_results, consistency_report

    def apply_confirmed_language_fixes(
        self, dom: DocumentDOM, confirmed_results: List[RuleResult]
    ) -> None:
        """
        Apply only user-accepted language (spelling/grammar) fixes back to the DOM.
        Uses word-level replacement for precision.
        """
        accepted_ids = {
            res.fix_id for res in confirmed_results
            if res.status == "Auto-fixed" and res.accepted and res.fix_id
        }
        if not accepted_ids:
            return

        # Group accepted results by paragraph index
        accepted_by_para: dict = {}
        for res in confirmed_results:
            if res.fix_id in accepted_ids and res.para_index >= 0:
                accepted_by_para.setdefault(res.para_index, []).append(res)

        for para_index, fixes in accepted_by_para.items():
            if para_index >= len(dom.raw_paragraphs):
                continue
            para = dom.raw_paragraphs[para_index]

            for fix in fixes:
                if fix.original and fix.corrected:
                    replace_text_in_paragraph_runs(para, fix.original, fix.corrected)


def replace_text_in_paragraph_runs(para, original: str, corrected: str):
    """
    Replaces the first occurrence of `original` with `corrected` in the paragraph's text,
    correctly modifying the runs so that formatting (bold, italic, superscript, subscript)
    is preserved.
    """
    if not original or original not in para.text:
        return

    # 1. Locate the starting character index of `original` in the full paragraph text
    full_text = para.text
    idx = full_text.find(original)
    if idx == -1:
        return

    # 2. Find which runs correspond to the substring range [idx, idx + len(original)]
    char_map = []
    for r_idx, run in enumerate(para.runs):
        for char_idx in range(len(run.text)):
            char_map.append((r_idx, char_idx))

    if not char_map or idx >= len(char_map) or (idx + len(original) - 1) >= len(char_map):
        # Fallback if runs mismatch text
        if para.runs:
            para.runs[0].text = full_text.replace(original, corrected, 1)
            for r in para.runs[1:]:
                r.text = ""
        para.text = full_text.replace(original, corrected, 1)
        return

    start_run_idx, start_char_idx = char_map[idx]
    end_run_idx, end_char_idx = char_map[idx + len(original) - 1]

    # If the match is completely within a single run:
    if start_run_idx == end_run_idx:
        run = para.runs[start_run_idx]
        run_text = run.text
        new_run_text = run_text[:start_char_idx] + corrected + run_text[end_char_idx + 1:]
        run.text = new_run_text
    else:
        # If it spans multiple runs:
        # Put the entire corrected text in the first run
        first_run = para.runs[start_run_idx]
        first_run_text = first_run.text
        first_run.text = first_run_text[:start_char_idx] + corrected

        # Clear matching chars from intermediate runs
        for r_idx in range(start_run_idx + 1, end_run_idx):
            para.runs[r_idx].text = ""

        # Remove matching prefix from the last run
        last_run = para.runs[end_run_idx]
        last_run_text = last_run.text
        last_run.text = last_run_text[end_char_idx + 1:]

    para.text = "".join(r.text for r in para.runs)
