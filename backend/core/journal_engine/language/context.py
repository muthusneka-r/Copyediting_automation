import re
from journal_engine.dom import DocumentDOM, Paragraph


class ContextScanner:
    def __init__(self):
        # Regex patterns for protected contexts
        self.url_pattern = re.compile(r'https?://(?:[-\w.]|(?:%[\da-fA-F]{2}))+')
        self.email_pattern = re.compile(r'[\w\.-]+@[\w\.-]+')
        # Comprehensive citation patterns for parenthetical and narrative citations
        self.paren_citation_pattern = re.compile(
            r'\([A-Za-z\u00c0-\u017f\-]+(?:\s*(?:,|&|and|et\s+al\.?)\s*[A-Za-z\u00c0-\u017f\-]+)*\s*,?\s*(?:19\d{2}|20\d{2}|n\.d\.)[^)]*\)'
        )
        self.narrative_citation_pattern = re.compile(
            r'\b[A-Z][a-zA-Z\u00c0-\u017f\-]+(?:\s*(?:&|and|et\s+al\.?)\s*[A-Z][a-zA-Z\u00c0-\u017f\-]+)*\s*\(\s*(?:19\d{2}|20\d{2}|n\.d\.)[^)]*\)'
        )

    def scan_paragraph(self, para: Paragraph):
        """
        Flags individual runs based on context.
        Operates at run-level so only the specific runs carrying a URL or citation
        are protected — not the whole paragraph.
        """
        in_quote = False
        p_text = para.text or ""

        citation_spans = []
        for m in self.paren_citation_pattern.finditer(p_text):
            citation_spans.append((m.start(), m.end()))
        for m in self.narrative_citation_pattern.finditer(p_text):
            citation_spans.append((m.start(), m.end()))

        offset = 0
        for run in para.runs:
            run_len = len(run.text)
            r_start = offset
            r_end = offset + run_len
            offset += run_len

            # Quote tracking: toggle on odd number of genuine quotation mark characters
            # Ignore apostrophes in possessives and contractions (e.g. Patankar's, don't, it's)
            clean_quotes = re.sub(r"\b\w+['’]\w+\b", "", run.text)
            # A mark straight after a digit is a prime (4,4'-bipyridine), not a quotation.
            clean_quotes = re.sub(r"(?<=\d)['’](?=[,\-′'’]|\w)", "", clean_quotes)
            quote_chars = (
                clean_quotes.count('"')
                + clean_quotes.count("'")
                + clean_quotes.count("“")
                + clean_quotes.count("”")
                + clean_quotes.count("‘")
                + clean_quotes.count("’")
            )
            if quote_chars % 2 != 0:
                in_quote = not in_quote
                run.is_quote = True
            elif in_quote:
                run.is_quote = True

            if self.url_pattern.search(run.text) or self.email_pattern.search(run.text):
                run.is_url = True
                run.is_protected = True

            is_cit_run = False
            for cs, ce in citation_spans:
                overlap = max(0, min(r_end, ce) - max(r_start, cs))
                if run_len > 0 and (overlap >= 0.75 * run_len or (cs <= r_start and r_end <= ce)):
                    is_cit_run = True
                    break
            if is_cit_run:
                run.is_citation = True
                run.is_protected = True


        # Mark all runs protected for headings, reference paragraphs, and author bylines
        # so spelling/grammar handlers don't mutate proper nouns, technical
        # terms, or formatted reference strings.
        if para.is_heading or para.is_reference or p_text.strip().startswith("<Auth>"):
            for run in para.runs:
                run.is_protected = True

    def scan_document(self, dom: DocumentDOM):
        """
        Scan EVERY paragraph in raw_paragraphs — covers body, front matter,
        back matter, and table cells (all are present in raw_paragraphs).
        """
        for para in dom.raw_paragraphs:
            self.scan_paragraph(para)

