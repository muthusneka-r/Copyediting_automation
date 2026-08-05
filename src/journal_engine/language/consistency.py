import json
import re
from typing import Dict, Any
from journal_engine.dom import DocumentDOM


class ConsistencyChecker:
    def __init__(self, spelling_config_path: str):
        try:
            with open(spelling_config_path, 'r', encoding='utf-8') as f:
                self.spelling_rules = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            self.spelling_rules = {}

        self.uk_words = set(self.spelling_rules.get("us_to_uk", {}).values())
        self.us_words = set(self.spelling_rules.get("uk_to_us", {}).values())

        # Build regex patterns for fast matching
        if self.uk_words:
            self.uk_pattern = re.compile(
                r'\b(' + '|'.join(re.escape(w) for w in self.uk_words) + r')\b',
                re.IGNORECASE
            )
        else:
            self.uk_pattern = None

        if self.us_words:
            self.us_pattern = re.compile(
                r'\b(' + '|'.join(re.escape(w) for w in self.us_words) + r')\b',
                re.IGNORECASE
            )
        else:
            self.us_pattern = None

    def check(self, dom: DocumentDOM) -> Dict[str, Any]:
        """
        Check ALL paragraphs (body, front matter abstract, table cells, etc.)
        for mixed UK/US spelling.
        raw_paragraphs is the single source of truth for every text node.
        """
        uk_count = 0
        us_count = 0

        for para in dom.raw_paragraphs:
            for run in para.runs:
                # Skip runs that are protected (URLs, citations, author names)
                if run.is_protected or run.is_quote:
                    continue

                if self.uk_pattern:
                    uk_count += len(self.uk_pattern.findall(run.text))
                if self.us_pattern:
                    us_count += len(self.us_pattern.findall(run.text))

        is_mixed = uk_count > 0 and us_count > 0
        target_language = "UK" if uk_count >= us_count else "US"

        return {
            "uk_count": uk_count,
            "us_count": us_count,
            "is_mixed": is_mixed,
            "recommended_target": target_language
        }
