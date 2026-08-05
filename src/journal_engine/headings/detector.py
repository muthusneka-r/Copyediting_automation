from journal_engine.dom import DocumentDOM, Paragraph
import re

class HeadingDetector:
    def __init__(self):
        pass

    def _is_all_bold(self, para: Paragraph) -> bool:
        if not para.runs:
            return False
        # All non-whitespace text must be bold
        text_runs = [r for r in para.runs if r.text.strip()]
        if not text_runs:
            return False
        return all(r.is_bold for r in text_runs)
        
    def _is_all_italic(self, para: Paragraph) -> bool:
        if not para.runs:
            return False
        text_runs = [r for r in para.runs if r.text.strip()]
        if not text_runs:
            return False
        return all(r.is_italic for r in text_runs)

    def _is_title_case(self, text: str) -> bool:
        words = text.split()
        if not words: return False
        # Simplified title case check
        return sum(1 for w in words if w[0].isupper()) / len(words) > 0.5

    def detect_headings(self, dom: DocumentDOM):
        """Identify heading levels based on formatting rules."""
        
        # Sage India specific logic for headings:
        # Level 1: Centered, Bold, Title Case
        # Level 2: Flush Left, Bold, Title Case
        # Level 3: Flush Left, Bold Italic, Title Case
        # Level 4: Indented, Bold, Title Case, Ending With a Period
        
        for section in dom.body:
            for para in section.paragraphs:
                # Basic heuristic to avoid tagging long paragraphs as headings
                if len(para.text.split()) > 15:
                    continue
                    
                is_bold = self._is_all_bold(para)
                is_italic = self._is_all_italic(para)
                is_title_case = self._is_title_case(para.text)
                
                # We don't have alignment (centered/flush left) easily from raw python-docx without checking paragraph_format.alignment,
                # which isn't in our current DOM. We'll use bold/italic/title case heuristics for now.
                
                if is_bold and not is_italic and is_title_case:
                    # Could be Level 1 or 2. We'll default to Level 2 if we can't tell alignment.
                    para.is_heading = True
                    if para.text.endswith('.'):
                        para.heading_level = 4
                    else:
                        para.heading_level = 2 
                        
                elif is_bold and is_italic and is_title_case:
                    para.is_heading = True
                    para.heading_level = 3
