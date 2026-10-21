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
        """Identify heading levels based on styles and formatting rules."""
        for para in dom.raw_paragraphs:
            # Skip tables, front matter lines like submission cover, and references
            if para.source.startswith("table:") or not para.text.strip():
                continue
            
            style_lower = (para.style_name or "").lower()
            text_strip = para.text.strip()
            clean_text = re.sub(r'</?[a-zA-Z\s]+>', '', text_strip).strip()
            
            # Skip article title if classified or tagged
            if dom.front_matter.title and (clean_text == dom.front_matter.title or clean_text in dom.front_matter.title):
                continue
            if text_strip.startswith("<AT>"):
                continue

            # 1. Check style name first
            if "heading 1" in style_lower:
                para.is_heading = True
                para.heading_level = 1
                continue
            elif "heading 2" in style_lower:
                para.is_heading = True
                para.heading_level = 2
                continue
            elif "heading 3" in style_lower:
                para.is_heading = True
                para.heading_level = 3
                continue
            elif "heading 4" in style_lower:
                para.is_heading = True
                para.heading_level = 4
                continue

            # 2. Plain-text storyboard headings (UniSC / courseware storyboards from Word Add-in)
            # Recognizes Module X.X, Module X, Activity:, Discuss:, Read:, Watch:, Listen:
            storyboard_match = re.match(
                r'^(Module\s+\d+(?:\.\d+)?|Activity:|Discuss:|Read:|Watch:|Listen:)',
                clean_text,
                re.IGNORECASE
            )
            if storyboard_match and len(clean_text.split()) <= 20:
                para.is_heading = True
                p_lower = storyboard_match.group(1).lower()
                if p_lower.startswith("module"):
                    para.heading_level = 2
                else:
                    para.heading_level = 4
                continue

            # 3. Heuristic check for unstyled headings (e.g. Normal style with bold)
            # Avoid long paragraphs
            if len(clean_text.split()) > 15:
                continue

            # Avoid obvious metadata, front-matter labels, or table/figure captions
            clean_lower = clean_text.lower()
            if (
                re.match(r'^(figure|table)\s+\d+', clean_lower) or
                clean_lower.startswith("source:") or
                clean_lower.startswith("keywords") or
                clean_lower.startswith("authors:") or
                clean_lower.startswith("abstract:") or
                clean_lower.startswith("acknowledgement") or
                clean_lower.startswith("submission to") or
                clean_lower.startswith("via email") or
                clean_lower == "authors" or
                clean_lower == "abstract"
            ):
                continue

            is_bold = self._is_all_bold(para)
            is_italic = self._is_all_italic(para)
            
            # Numbered headings like "1. Introduction" or "2.1 Design"
            is_num_head = bool(re.match(r'^\d+(\.\d+)*\s+[A-Za-z]', clean_text))
            
            if is_bold and not is_italic:
                para.is_heading = True
                if is_num_head:
                    dots = clean_text.split()[0].count('.')
                    para.heading_level = min(dots + 1, 3)
                elif clean_text.endswith('.'):
                    para.heading_level = 4
                else:
                    # If ALL CAPS or short standalone bold, could be Level 1
                    para.heading_level = 1 if clean_text.isupper() or len(clean_text.split()) <= 4 else 2
            elif is_bold and is_italic:
                para.is_heading = True
                para.heading_level = 3
