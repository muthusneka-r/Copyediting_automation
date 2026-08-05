import re
from journal_engine.dom import DocumentDOM, Paragraph


class ContextScanner:
    def __init__(self):
        # Regex patterns for protected contexts
        self.url_pattern = re.compile(r'https?://(?:[-\w.]|(?:%[\da-fA-F]{2}))+')
        self.citation_pattern = re.compile(r'\([A-Za-z]+ et al\., \d{4}|\([A-Za-z]+, \d{4}\)')
        self.email_pattern = re.compile(r'[\w\.-]+@[\w\.-]+')

    def scan_paragraph(self, para: Paragraph):
        """
        Flags individual runs based on context.
        Operates at run-level so only the specific run carrying a URL/citation
        is protected — not the whole paragraph.
        """
        in_quote = False

        for run in para.runs:
            text = run.text

            # Quote tracking: toggle on odd number of quote characters
            quote_chars = text.count('"') + text.count("'")
            if quote_chars % 2 != 0:
                in_quote = not in_quote
                run.is_quote = True
            elif in_quote:
                run.is_quote = True

            if self.url_pattern.search(text) or self.email_pattern.search(text):
                run.is_url = True
                run.is_protected = True

            if self.citation_pattern.search(text):
                run.is_citation = True
                run.is_protected = True

        # Mark all runs protected for headings and reference paragraphs
        # so spelling/grammar handlers don't mutate proper nouns, technical
        # terms, or formatted reference strings.
        if para.is_heading or para.is_reference:
            for run in para.runs:
                run.is_protected = True

    def scan_document(self, dom: DocumentDOM):
        """
        Scan EVERY paragraph in raw_paragraphs — covers body, front matter,
        back matter, and table cells (all are present in raw_paragraphs).
        """
        for para in dom.raw_paragraphs:
            self.scan_paragraph(para)
