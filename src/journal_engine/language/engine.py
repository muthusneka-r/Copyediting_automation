import os
import json
import uuid
from typing import List, Tuple
from journal_engine.dom import DocumentDOM, Paragraph
from journal_engine.rules.engine import RuleResult
from .context import ContextScanner
from .consistency import ConsistencyChecker
from .handlers import SpellingHandler, GrammarHandler, GeneralSpellChecker, GeminiLLMHandler

class LanguageEngine:
    def __init__(self, target_language: str, config_dir: str, gemini_api_key: str = None):
        self.target_language = target_language.lower()
        self.config_dir = config_dir

        # Load configs
        self.spelling_config    = self._load_json("spelling.json")
        self.vocabulary_config  = self._load_json("vocabulary_rules.json")
        self.protected_words    = self._load_json("protected_words.json").get("protected_words", [])

        self.scanner = ContextScanner()
        self.consistency_checker = ConsistencyChecker(os.path.join(config_dir, "spelling.json"))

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
            ),
            GeneralSpellChecker(self.target_language, self.protected_words),
            GrammarHandler(self.target_language, self._load_json("grammar_rules.json")),
        ]
        
        self.llm_handler = None
        if gemini_api_key:
            self.llm_handler = GeminiLLMHandler(self.target_language, gemini_api_key)

    def _load_json(self, filename: str) -> dict:
        path = os.path.join(self.config_dir, filename)
        if os.path.exists(path):
            with open(path, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {}

    def _safe_text_for_para(self, para: Paragraph) -> str:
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
        self, dom: DocumentDOM, dry_run: bool = False
    ) -> Tuple[DocumentDOM, List[RuleResult], dict]:
        # 1. Pre-process to identify contexts across ALL paragraphs
        self.scanner.scan_document(dom)

        # Phase 2: AI Verification (Batched for Rate Limits)
        all_results = []
        if self.llm_handler:
            # We pass all paragraphs at once to let the handler batch them efficiently
            # Note: The AI handler will use its own LLM logic to review paragraphs
            ai_batch_results = self.llm_handler.apply_batch(dom.raw_paragraphs, dry_run=dry_run)
            
            # Merge results back
            for para, ai_results in ai_batch_results:
                if ai_results:
                    all_results.extend(ai_results)
                    # For dry_run=False, we'd need to actually replace the text in `para`,
                    # but for this engine architecture, `RuleEngine.apply_confirmed_fixes` 
                    # will handle final text replacements based on User approval of `RuleResult`.

        # Phase 3: Consistency Report
        consistency_report = self.consistency_checker.check(dom)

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
            para_results = []

            for handler in self.handlers:
                current_text, results = handler.apply(
                    current_text, para=para, dry_run=dry_run
                )
                for res in results:
                    res.para_index = para_index
                    if not res.fix_id:
                        res.fix_id = str(uuid.uuid4())
                para_results.extend(results)

            all_results.extend(para_results)

            # Only write text back in live (non-dry-run) mode
            if not dry_run and current_text != para.text:
                if para.runs:
                    para.runs[0].text = current_text
                    for r in para.runs[1:]:
                        r.text = ""
                para.text = current_text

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
            current_text = para.text

            for fix in fixes:
                if fix.original and fix.corrected and fix.original in current_text:
                    current_text = current_text.replace(fix.original, fix.corrected, 1)

            if current_text != para.text:
                if para.runs:
                    para.runs[0].text = current_text
                    for r in para.runs[1:]:
                        r.text = ""
                para.text = current_text
