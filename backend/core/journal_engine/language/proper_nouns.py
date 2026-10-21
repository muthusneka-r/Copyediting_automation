"""
Proper Noun and Citation Name Extractor

Extracts candidate author names, surnames, researcher names, institutions,
acronyms, and technical proper nouns across the entire DocumentDOM.
Used by LanguageEngine and GeneralSpellChecker to prevent false positive
spelling errors on valid names.
"""

import re
from typing import Set, Tuple, List, Optional
from journal_engine.dom import DocumentDOM, Paragraph


# Common non-author words that might appear near years or parentheses
NON_AUTHOR_TOKENS: Set[str] = {
    "in", "on", "at", "during", "since", "from", "between", "see", "refer",
    "note", "figure", "fig", "figs", "table", "tables", "section", "chapter",
    "equation", "eq", "eqs", "appendix", "module", "unit", "page", "pages",
    "template", "templates", "component", "activity", "watch", "read",
    "discuss", "step", "steps", "level", "levels", "as", "for", "by", "with",
    "about", "source", "source:", "put", "use", "select", "below", "shown",
    "above", "following", "volume", "vol", "no", "number", "issue", "edition",
    "edn", "ed", "press", "university", "department", "journal", "review",
    "the", "and", "or", "of", "to", "a", "an", "this", "that", "these", "those"
}

# Regex to detect mixed-case / CamelCase / PascalCase proper nouns or technical names
# e.g., UniSC, TensorFlow, OpenAI, PubMed, BioMed, SciPy, PyTorch, LaTeX, LeCun, McDowell
MIXED_CASE_PATTERN = re.compile(r'\b[A-Z][a-z]+[A-Z][a-zA-Z]*\b|\b[a-z]+[A-Z][a-zA-Z]*\b|\b(?:Mc|Mac|De|Le|Van|Von)[A-Z][a-zA-Z]*\b')

# Year pattern in academic citations
YEAR_PATTERN = r'(?:19\d{2}[a-z]?|20\d{2}[a-z]?|n\.d\.|in\s+press)'

# Regex for parenthetical citations: (Harish, 2022), (Vaswani et al., 2017), (Smith & Jones, 2020)
PAREN_CITATION_PATTERN = re.compile(
    r'\(([^)]*?\b' + YEAR_PATTERN + r'(?::\s*\d+|,\s*p{1,2}\.?\s*\d+)?)\)'
)

# Regex for narrative citations: Harish (2022), Vaswani et al. (2017), Patankar (1980)
NARRATIVE_CITATION_PATTERN = re.compile(
    r'\b([A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s+(?:and|&)\s+[A-Z][a-zA-Z\u00c0-\u017f\-]+|\s+et\s+al\.?)?)\s*\(\s*(' + YEAR_PATTERN + r'(?::\s*\d+|,\s*p{1,2}\.?\s*\d+)?)\s*\)'
)

# Regex for honorifics in acknowledgements / prose: Dr. Harish, Prof. LeCun, Professor Smith
HONORIFIC_NAME_PATTERN = re.compile(
    r'\b(?:Dr|Prof|Professor|Doctor|Mr|Mrs|Ms)\.?\s+([A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s+[A-Z][a-zA-Z\u00c0-\u017f\-]+)?)'
)


class ProperNounExtractor:
    """
    Extracts author names, affiliations, institutions, acronyms, and proper nouns
    from DocumentDOM to build a document-level protection whitelist.
    """

    @classmethod
    def extract_document_proper_nouns(cls, dom: DocumentDOM) -> Tuple[Set[str], Set[str]]:
        """
        Extracts:
        1. document_proper_nouns: all recognized names, institutions, technical terms (case-insensitive strings)
        2. document_author_names: specific author surnames from citations and references (case-preserved)
        """
        document_proper_nouns: Set[str] = set()
        document_author_names: Set[str] = set()

        # 1. Front Matter Extraction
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

        # 2. Back Matter Extraction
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

        # 3. In-Text Citations & Narrative Citations across all raw paragraphs
        capitalized_word_counts: dict = {}
        lowercase_word_counts: dict = {}

        for para in dom.raw_paragraphs:
            text = para.text
            if not text:
                continue

            # If paragraph is reference-classified, extract reference names
            if para.is_reference:
                cls._extract_names_from_reference_string(text, document_proper_nouns, document_author_names)

            # Extract parenthetical citations
            cls._extract_parenthetical_citations(text, document_proper_nouns, document_author_names)

            # Extract narrative citations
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

            # Track capitalized vs lowercase word occurrences for document-level proper noun heuristic
            words = re.findall(r'\b[a-zA-Z]{3,}\b', text)
            for i, w in enumerate(words):
                if w.isupper():
                    document_proper_nouns.add(w.lower())
                elif w[0].isupper():
                    # Only track if not first word of paragraph (avoid counting sentence-start as proper noun)
                    if i > 0:
                        capitalized_word_counts[w.lower()] = capitalized_word_counts.get(w.lower(), 0) + 1
                else:
                    lowercase_word_counts[w.lower()] = lowercase_word_counts.get(w.lower(), 0) + 1

        # Words that appear capitalized multiple times mid-sentence and NEVER lowercased
        for w_low, count in capitalized_word_counts.items():
            if count >= 2 and lowercase_word_counts.get(w_low, 0) == 0:
                if w_low not in NON_AUTHOR_TOKENS:
                    document_proper_nouns.add(w_low)

        return document_proper_nouns, document_author_names

    @classmethod
    def _extract_parenthetical_citations(
        cls,
        text: str,
        document_proper_nouns: Set[str],
        document_author_names: Set[str]
    ):
        """
        Extracts author surnames from parenthetical citations like:
        (Harish, 2022), (Vaswani et al., 2017), (Smith & Jones, 2020), (UniSC, 2023)
        """
        for m in PAREN_CITATION_PATTERN.finditer(text):
            block = m.group(1).strip()
            # Split semicolon-separated multiple citations: (Harish, 2022; Smith, 2023)
            sub_cits = block.split(';')
            for sub in sub_cits:
                sub = sub.strip()
                # Find year
                y_match = re.search(r'\b' + YEAR_PATTERN + r'\b', sub)
                if not y_match:
                    continue
                author_part = sub[:y_match.start()].strip(" ,;()")
                if not author_part:
                    continue
                # Remove "et al.", "see", "e.g."
                author_part = re.sub(r'\bet\s+al\.?', '', author_part, flags=re.IGNORECASE)
                author_part = re.sub(r'\b(?:see|e\.g\.|i\.e\.|cf\.)\b', '', author_part, flags=re.IGNORECASE).strip(" ,")

                # Extract author names (separated by &, and, or commas)
                parts = re.split(r'\band\b|\b&\b|,', author_part)
                for p in parts:
                    p_clean = p.strip(" .,()")
                    # Take surname / proper noun token
                    tokens = p_clean.split()
                    if tokens:
                        surname = tokens[-1]
                        if len(surname) >= 2 and (surname[0].isupper() or surname.isupper()):
                            if surname.lower() not in NON_AUTHOR_TOKENS:
                                document_proper_nouns.add(surname.lower())
                                document_author_names.add(surname)
                                # If compound name like "De Morgan" or "Van Rossum"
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
        Extracts author surnames from narrative citations like:
        Harish (2022), Patankar (1980), Vaswani et al. (2017), Smith and Jones (2020)
        """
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

    @classmethod
    def _extract_names_from_reference_string(
        cls,
        ref_text: str,
        document_proper_nouns: Set[str],
        document_author_names: Set[str]
    ):
        """
        Extracts author surnames and organizations from reference entries:
        - APA: Vaswani, A., Shazeer, N., ... (2017).
        - Harvard / UniSC: Blazek, J 2015, ...
        - ANSYS, Inc. 2026, ...
        """
        cleaned = ref_text.strip()
        if not cleaned:
            return

        # Locate year
        year_match = re.search(r'\b(19\d{2}|20\d{2})\b', cleaned)
        if not year_match:
            return

        authors_part = cleaned[:year_match.start()].strip(" ,.()")
        if not authors_part or len(authors_part) < 2:
            return

        # Check for organization name (e.g. UNESCO, ANSYS, CSIRO, UniSC)
        for org in ["unesco", "ansys", "csiro", "unisc", "who", "oecd", "nasa", "ieee", "springer", "elsevier"]:
            if org in authors_part.lower():
                document_proper_nouns.add(org)

        # Split authors
        # Patterns like: "Surname, A. B.", "Surname, A.", "Surname J"
        author_tokens = re.findall(r'\b([A-Z][a-zA-Z\u00c0-\u017f\-]{2,})(?:,\s*[A-Z]|\s+[A-Z]\b|\s+20|\s+19)', authors_part)
        for auth in author_tokens:
            if auth.lower() not in NON_AUTHOR_TOKENS:
                document_proper_nouns.add(auth.lower())
                document_author_names.add(auth)

        # Fallback: take all capitalized surname-like words before the year
        parts = re.split(r'[,;&]|\band\b', authors_part)
        for p in parts:
            p_clean = p.strip(" .()")
            for tok in p_clean.split():
                if len(tok) >= 3 and tok[0].isupper() and tok.isalpha():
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

        # Capitalized phrases representing organizations/councils/grants
        org_tokens = re.findall(r'\b[A-Z][a-zA-Z0-9\-]{2,}\b', ack_text)
        for tok in org_tokens:
            if tok.isupper() or MIXED_CASE_PATTERN.match(tok):
                document_proper_nouns.add(tok.lower())
