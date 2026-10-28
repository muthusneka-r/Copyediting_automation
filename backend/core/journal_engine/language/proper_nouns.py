"""
Proper Noun and Citation Name Extractor

Extracts candidate author names, surnames, researcher names, institutions,
acronyms, and technical proper nouns across the entire DocumentDOM and/or
document full_text. Used by LanguageEngine, GeneralSpellChecker, and
GrammarHandler to prevent false positive spelling errors on valid names.
"""

import re
import hashlib
from typing import Set, Tuple, List, Optional, Dict
from journal_engine.dom import DocumentDOM, Paragraph


# Common non-author words that might appear near years, citations, or parentheses
NON_AUTHOR_TOKENS: Set[str] = {
    "in", "on", "at", "during", "since", "from", "between", "see", "refer",
    "note", "figure", "fig", "figs", "table", "tables", "section", "chapter",
    "equation", "eq", "eqs", "appendix", "module", "unit", "page", "pages",
    "template", "templates", "component", "activity", "watch", "read",
    "discuss", "step", "steps", "level", "levels", "as", "for", "by", "with",
    "about", "source", "source:", "put", "use", "select", "below", "shown",
    "above", "following", "volume", "vol", "no", "number", "issue", "edition",
    "edn", "ed", "press", "journal", "review",
    "the", "and", "or", "of", "to", "a", "an", "this", "that", "these", "those"
}

# Regex to detect mixed-case / CamelCase / PascalCase proper nouns or technical names
# e.g., UniSC, TensorFlow, OpenAI, PubMed, BioMed, SciPy, PyTorch, LaTeX, LeCun, McDowell
MIXED_CASE_PATTERN = re.compile(
    r'\b[A-Z][a-z]+[A-Z][a-zA-Z]*\b|\b[a-z]+[A-Z][a-zA-Z]*\b|\b(?:Mc|Mac|De|Le|Van|Von)[A-Z][a-zA-Z]*\b'
)

# Year pattern in academic citations
YEAR_PATTERN = r'(?:19\d{2}[a-z]?|20\d{2}[a-z]?|n\.d\.|in\s+press)'

# Regex for parenthetical citations: (Harish, 2022), (Vaswani et al., 2017), (Smith & Jones, 2020)
PAREN_CITATION_PATTERN = re.compile(
    r'\(([^)]*?\b' + YEAR_PATTERN + r'(?::\s*\d+|,\s*p{1,2}\.?\s*\d+)?)\)'
)

# Regex for narrative citations: Harish (2022), Vaswani et al. (2017), Patankar (1980), Blazek, (2015),
# Mogren, Gericke, and Scherp (2018)
NARRATIVE_CITATION_PATTERN = re.compile(
    r'\b([A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s*(?:,\s*(?:and|&)?|and|&)\s*[A-Z][a-zA-Z\u00c0-\u017f\-]+)*(?:\s+et\s+al\.?)?)\s*,?\s*\(\s*(' + YEAR_PATTERN + r'(?::\s*\d+|,\s*p{1,2}\.?\s*\d+)?)\s*\)'
)

# Regex for unparenthesized narrative citations (e.g. Harvard style "according to Blazek 2015")
HARVARD_NARRATIVE_PATTERN = re.compile(
    r'\b([A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s*(?:,\s*(?:and|&)?|and|&)\s*[A-Z][a-zA-Z\u00c0-\u017f\-]+)*(?:\s+et\s+al\.?)?)\s+(' + YEAR_PATTERN + r')\b'
)

# Regex for honorifics in acknowledgements / prose: Dr. Harish, Prof. LeCun, Professor Smith
HONORIFIC_NAME_PATTERN = re.compile(
    r'\b(?:Dr|Prof|Professor|Doctor|Mr|Mrs|Ms)\.?\s+([A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s+[A-Z][a-zA-Z\u00c0-\u017f\-]+)?)'
)


class ProperNounExtractor:
    """
    Extracts author names, affiliations, institutions, acronyms, and proper nouns
    from DocumentDOM and document full_text to build a document-level protection whitelist.
    Operates without hardcoded dictionary names.
    """

    _TEXT_PROPER_NOUNS_CACHE: Dict[str, Tuple[Set[str], Set[str]]] = {}
    _MAX_TEXT_CACHE_SIZE: int = 16

    @classmethod
    def clear_cache(cls):
        """Clears in-memory text proper-noun cache."""
        cls._TEXT_PROPER_NOUNS_CACHE.clear()

    @classmethod
    def extract_document_proper_nouns(
        cls,
        dom: Optional[DocumentDOM] = None,
        full_text: Optional[str] = None,
        doc_dom: Optional[DocumentDOM] = None,
    ) -> Tuple[Set[str], Set[str]]:
        """
        Extracts:
        1. document_proper_nouns: all recognized names, institutions, technical terms (case-insensitive strings)
        2. document_author_names: specific author surnames from citations and references (case-preserved)
        """
        document_proper_nouns: Set[str] = set()
        document_author_names: Set[str] = set()

        # 1. Process full_dom if available (e.g. when analyzing selections or batches with full doc available)
        if doc_dom:
            cls._extract_from_dom(doc_dom, document_proper_nouns, document_author_names)

        # 2. Process current dom
        if dom and dom is not doc_dom:
            cls._extract_from_dom(dom, document_proper_nouns, document_author_names)

        # 3. Process full_text string if available with content-aware bounded caching
        if full_text and full_text.strip():
            text_hash = hashlib.sha256(full_text.encode("utf-8", errors="ignore")).hexdigest()
            if text_hash in cls._TEXT_PROPER_NOUNS_CACHE:
                cached_pns, cached_ans = cls._TEXT_PROPER_NOUNS_CACHE[text_hash]
                document_proper_nouns.update(cached_pns)
                document_author_names.update(cached_ans)
            else:
                pns_extracted: Set[str] = set()
                ans_extracted: Set[str] = set()
                cls._extract_from_text(full_text, pns_extracted, ans_extracted)
                if len(cls._TEXT_PROPER_NOUNS_CACHE) >= cls._MAX_TEXT_CACHE_SIZE:
                    cls._TEXT_PROPER_NOUNS_CACHE.pop(next(iter(cls._TEXT_PROPER_NOUNS_CACHE)))
                cls._TEXT_PROPER_NOUNS_CACHE[text_hash] = (set(pns_extracted), set(ans_extracted))
                document_proper_nouns.update(pns_extracted)
                document_author_names.update(ans_extracted)

        return document_proper_nouns, document_author_names


    @classmethod
    def _extract_from_dom(
        cls,
        dom: DocumentDOM,
        document_proper_nouns: Set[str],
        document_author_names: Set[str]
    ):
        """Extracts proper nouns from a DocumentDOM instance."""
        # Front Matter
        if hasattr(dom, "front_matter") and dom.front_matter:
            # Authors
            for auth in (dom.front_matter.authors or []):
                cleaned_auth = re.sub(r'</?[a-zA-Z]+>', '', auth).strip()
                tokens = re.findall(r'\b[A-Z][a-zA-Z\u00c0-\u017f\-]{2,}\b', cleaned_auth)
                for tok in tokens:
                    if tok.lower() not in NON_AUTHOR_TOKENS:
                        document_proper_nouns.add(tok.lower())
                        document_author_names.add(tok)

            # Affiliations (institutions, cities, departments)
            for aff in (dom.front_matter.affiliations or []):
                cleaned_aff = re.sub(r'</?[a-zA-Z]+>', '', aff).strip()
                tokens = re.findall(r'\b[A-Za-z0-9\-]{2,}\b', cleaned_aff)
                for tok in tokens:
                    if tok[0].isupper() or tok.isupper() or MIXED_CASE_PATTERN.match(tok):
                        if tok.lower() not in NON_AUTHOR_TOKENS:
                            document_proper_nouns.add(tok.lower())

            # Title
            if dom.front_matter.title:
                for m in MIXED_CASE_PATTERN.finditer(dom.front_matter.title):
                    document_proper_nouns.add(m.group(0).lower())

            # Keywords
            for kw in (dom.front_matter.keywords or []):
                for tok in re.findall(r'\b[A-Za-z0-9\-]{2,}\b', kw):
                    if tok[0].isupper() or MIXED_CASE_PATTERN.match(tok):
                        if tok.lower() not in NON_AUTHOR_TOKENS:
                            document_proper_nouns.add(tok.lower())

        # Back Matter
        if hasattr(dom, "back_matter") and dom.back_matter:
            # References
            for ref_str in (dom.back_matter.references or []):
                cls._extract_names_from_reference_string(ref_str, document_proper_nouns, document_author_names)

            # Acknowledgements
            if dom.back_matter.acknowledgements:
                cls._extract_names_from_acknowledgements(
                    dom.back_matter.acknowledgements, document_proper_nouns, document_author_names
                )

            # Funding
            if dom.back_matter.funding:
                tokens = re.findall(r'\b[A-Za-z0-9\-]{2,}\b', dom.back_matter.funding)
                for tok in tokens:
                    if tok.isupper() or MIXED_CASE_PATTERN.match(tok):
                        document_proper_nouns.add(tok.lower())

        # Paragraphs: citations, honorifics, CamelCase, and repeated capitalized terms
        capitalized_word_counts: dict = {}
        lowercase_word_counts: dict = {}

        for para in dom.raw_paragraphs:
            text = para.text
            if not text:
                continue

            # If paragraph is reference-classified, extract reference names
            if para.is_reference:
                cls._extract_names_from_reference_string(text, document_proper_nouns, document_author_names)

            # Extract parenthetical and narrative citations
            cls._extract_parenthetical_citations(text, document_proper_nouns, document_author_names)
            cls._extract_narrative_citations(text, document_proper_nouns, document_author_names)

            # Extract honorific names
            for m in HONORIFIC_NAME_PATTERN.finditer(text):
                full_name = m.group(1).strip()
                for part in full_name.split():
                    if part.lower() not in NON_AUTHOR_TOKENS and len(part) >= 3:
                        document_proper_nouns.add(part.lower())
                        document_author_names.add(part)

            # Extract mixed-case technical terms / CamelCase
            for m in MIXED_CASE_PATTERN.finditer(text):
                document_proper_nouns.add(m.group(0).lower())

            # Track capitalized vs lowercase word occurrences
            words = re.findall(r'\b[a-zA-Z]{3,}\b', text)
            for i, w in enumerate(words):
                if w.isupper():
                    document_proper_nouns.add(w.lower())
                elif w[0].isupper():
                    if i > 0:
                        capitalized_word_counts[w.lower()] = capitalized_word_counts.get(w.lower(), 0) + 1
                else:
                    lowercase_word_counts[w.lower()] = lowercase_word_counts.get(w.lower(), 0) + 1

        # Words that appear capitalized multiple times mid-sentence and never lowercased
        for w_low, count in capitalized_word_counts.items():
            if count >= 2 and lowercase_word_counts.get(w_low, 0) == 0:
                if w_low not in NON_AUTHOR_TOKENS:
                    document_proper_nouns.add(w_low)

    @classmethod
    def _extract_from_text(
        cls,
        text: str,
        document_proper_nouns: Set[str],
        document_author_names: Set[str]
    ):
        """Extracts proper nouns and author names directly from full document text."""
        # 1. Citations
        cls._extract_parenthetical_citations(text, document_proper_nouns, document_author_names)
        cls._extract_narrative_citations(text, document_proper_nouns, document_author_names)

        # 2. Honorifics and mixed case
        for m in HONORIFIC_NAME_PATTERN.finditer(text):
            full_name = m.group(1).strip()
            for part in full_name.split():
                if part.lower() not in NON_AUTHOR_TOKENS and len(part) >= 3:
                    document_proper_nouns.add(part.lower())
                    document_author_names.add(part)

        for m in MIXED_CASE_PATTERN.finditer(text):
            document_proper_nouns.add(m.group(0).lower())

        # 3. Reference Section in text
        ref_heading_match = re.search(
            r'(?im)^(?:\d+[\.\)]\s*|(?:module|chapter|unit|section)\s+\d+[\.:\s\-]+)?(?:references|bibliography|works cited|literature cited|reference list)(?:\s+and\s+notes)?\s*$',
            text
        )
        if ref_heading_match:
            ref_body = text[ref_heading_match.end():]
            exit_match = re.search(
                r'(?im)^(?:\d+[\.\)]\s*|(?:module|chapter|unit|section)\s+\d+[\.:\s\-]+)?(?:appendix|annex|acknowledgements?|about the author(?:s)?|notes?|supplementary)\b',
                ref_body
            )
            if exit_match:
                ref_body = ref_body[:exit_match.start()]
            for line in re.split(r'\r\n|\r|\n', ref_body):
                line_s = line.strip()
                if line_s:
                    cls._extract_names_from_reference_string(line_s, document_proper_nouns, document_author_names)

        # 4. Author bylines in text
        auth_matches = re.finditer(r'(?im)^authors?\s*:\s*(.*)$', text)
        for am in auth_matches:
            auth_line = am.group(1).strip()
            for tok in re.findall(r'\b[A-Z][a-zA-Z\u00c0-\u017f\-]{2,}\b', auth_line):
                if tok.lower() not in NON_AUTHOR_TOKENS:
                    document_proper_nouns.add(tok.lower())
                    document_author_names.add(tok)

        # 5. Repeated capitalized nouns across full text
        lines = re.split(r'\r\n|\r|\n', text)
        capitalized_counts: dict = {}
        lowercase_counts: dict = {}
        for line in lines:
            line_str = line.strip()
            if not line_str:
                continue
            words = re.findall(r'\b[a-zA-Z]{3,}\b', line_str)
            for i, w in enumerate(words):
                if w.isupper():
                    document_proper_nouns.add(w.lower())
                elif w[0].isupper():
                    if i > 0:
                        capitalized_counts[w.lower()] = capitalized_counts.get(w.lower(), 0) + 1
                else:
                    lowercase_counts[w.lower()] = lowercase_counts.get(w.lower(), 0) + 1

        for w_low, count in capitalized_counts.items():
            if count >= 2 and lowercase_counts.get(w_low, 0) == 0:
                if w_low not in NON_AUTHOR_TOKENS:
                    document_proper_nouns.add(w_low)

    @classmethod
    def _extract_parenthetical_citations(
        cls,
        text: str,
        document_proper_nouns: Set[str],
        document_author_names: Set[str]
    ):
        """
        Extracts author surnames and corporate authors from parenthetical citations:
        (Harish, 2022), (Vaswani et al., 2017), (Smith & Jones, 2020), (UniSC, 2023)
        """
        for m in PAREN_CITATION_PATTERN.finditer(text):
            block = m.group(1).strip()
            sub_cits = block.split(';')
            for sub in sub_cits:
                sub = sub.strip()
                y_match = re.search(r'\b' + YEAR_PATTERN + r'\b', sub)
                if not y_match:
                    continue
                author_part = sub[:y_match.start()].strip(" ,;()")
                if not author_part:
                    continue
                author_part = re.sub(r'\bet\s+al\.?', '', author_part, flags=re.IGNORECASE)
                author_part = re.sub(r'\b(?:see|e\.g\.|i\.e\.|cf\.|adapted\s+from|source\s*[:\-])\b', '', author_part, flags=re.IGNORECASE).strip(" ,")

                parts = re.split(r'\band\b|\b&\b|,', author_part)
                for p in parts:
                    p_clean = p.strip(" .,()")
                    tokens = p_clean.split()
                    if tokens:
                        surname = tokens[-1]
                        if len(surname) >= 2 and (surname[0].isupper() or surname.isupper()):
                            if surname.lower() not in NON_AUTHOR_TOKENS:
                                document_proper_nouns.add(surname.lower())
                                document_author_names.add(surname)
                                if len(tokens) >= 2 and tokens[0].lower() in ("de", "van", "von", "le", "la", "da", "di"):
                                    compound = f"{tokens[0]} {surname}"
                                    document_author_names.add(compound)

    @classmethod
    def _extract_narrative_citations(
        cls,
        text: str,
        document_proper_nouns: Set[str],
        document_author_names: Set[str]
    ):
        """
        Extracts author surnames from narrative citations:
        Harish (2022), Patankar (1980), Blazek, (2015), Vaswani et al. (2017),
        Mogren, Gericke, and Scherp (2018), and Harvard style Blazek 2015
        """
        # Standard narrative citations with year in parentheses
        for m in NARRATIVE_CITATION_PATTERN.finditer(text):
            author_part = m.group(1).strip()
            author_part = re.sub(r'\bet\s+al\.?', '', author_part, flags=re.IGNORECASE).strip()
            parts = re.split(r'\band\b|\b&\b|,', author_part)
            for p in parts:
                p_clean = p.strip(" .,()")
                tokens = p_clean.split()
                if tokens:
                    surname = tokens[-1]
                    if len(surname) >= 2 and (surname[0].isupper() or surname.isupper()):
                        if surname.lower() not in NON_AUTHOR_TOKENS:
                            document_proper_nouns.add(surname.lower())
                            document_author_names.add(surname)

        # Harvard unparenthesized narrative citations: "Blazek 2015"
        for m in HARVARD_NARRATIVE_PATTERN.finditer(text):
            author_part = m.group(1).strip()
            if any(prev in author_part.lower() for prev in ["figure", "table", "module", "chapter", "section"]):
                continue
            author_part = re.sub(r'\bet\s+al\.?', '', author_part, flags=re.IGNORECASE).strip()
            parts = re.split(r'\band\b|\b&\b|,', author_part)
            for p in parts:
                p_clean = p.strip(" .,()")
                tokens = p_clean.split()
                if tokens:
                    surname = tokens[-1]
                    if len(surname) >= 2 and (surname[0].isupper() or surname.isupper()):
                        if surname.lower() not in NON_AUTHOR_TOKENS:
                            document_proper_nouns.add(surname.lower())
                            document_author_names.add(surname)

    @classmethod
    def _extract_names_from_reference_string(
        cls,
        ref_text: str,
        document_proper_nouns: Set[str],
        document_author_names: Set[str]
    ):
        """
        Extracts author surnames and corporate authors generically from reference entries:
        - APA: Vaswani, A., Shazeer, N., ... (2017).
        - Harvard / UniSC: Blazek, J 2015, ...
        - Corporate: ANSYS, Inc. 2026, ...
        - Multi-author: Mogren, A., Gericke, N., and Scherp, H.-Å. (2018)...
        """
        cleaned = ref_text.strip()
        if not cleaned:
            return

        year_match = re.search(r'\b' + YEAR_PATTERN + r'\b', cleaned)
        if not year_match:
            return

        authors_part = cleaned[:year_match.start()].strip(" ,.()[]")
        # Strip leading citation labels like [1], 1., Source:
        authors_part = re.sub(r'^(?:\[\d+\]|\d+[\.\)]|source\s*[:\-])\s*', '', authors_part, flags=re.IGNORECASE).strip()
        if not authors_part or len(authors_part) < 2:
            return

        # 1. Acronyms & corporate tokens in uppercase (e.g. ANSYS, UNESCO, CSIRO, OECD, WHO)
        for tok in re.findall(r'\b[A-Z]{2,}\b', authors_part):
            document_proper_nouns.add(tok.lower())
            document_author_names.add(tok)

        # 2. Names before initials: e.g. "Surname, A. B.", "Surname, J", "Surname J"
        for m in re.finditer(r'\b([A-Z][a-zA-Z\u00c0-\u017f\-]{2,})(?:,\s*[A-Z]|\s+[A-Z]\.|\s+[A-Z]\b|\s+20|\s+19)', authors_part):
            auth = m.group(1)
            if auth.lower() not in NON_AUTHOR_TOKENS:
                document_proper_nouns.add(auth.lower())
                document_author_names.add(auth)

        # 3. Capitalized surname-like words before the year
        parts = re.split(r'[,;&]|\band\b', authors_part)
        for p in parts:
            p_clean = p.strip(" .()[]\"'")
            for tok in p_clean.split():
                if len(tok) >= 3 and tok[0].isupper() and (tok.isalpha() or '-' in tok):
                    if tok.lower() not in NON_AUTHOR_TOKENS:
                        document_proper_nouns.add(tok.lower())
                        document_author_names.add(tok)

    @classmethod
    def _extract_names_from_acknowledgements(
        cls,
        ack_text: str,
        document_proper_nouns: Set[str],
        document_author_names: Set[str]
    ):
        """
        Extracts names and institutions mentioned in acknowledgements.
        """
        for m in HONORIFIC_NAME_PATTERN.finditer(ack_text):
            full_name = m.group(1).strip()
            for part in full_name.split():
                if part.lower() not in NON_AUTHOR_TOKENS and len(part) >= 3:
                    document_proper_nouns.add(part.lower())
                    document_author_names.add(part)

        org_tokens = re.findall(r'\b[A-Z][a-zA-Z0-9\-]{2,}\b', ack_text)
        for tok in org_tokens:
            if tok.isupper() or MIXED_CASE_PATTERN.match(tok):
                document_proper_nouns.add(tok.lower())
