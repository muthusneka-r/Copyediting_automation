from journal_engine.dom import DocumentDOM, Section
from typing import List

class StructureClassifier:
    def __init__(self):
        # Very basic heuristics for demo purposes
        self.back_matter_markers = ["acknowledgements", "funding", "conflict of interest", "references", "appendix"]
        self.abstract_markers = ["abstract"]

    def classify(self, dom: DocumentDOM) -> DocumentDOM:
        """Categorize raw paragraphs into front, body, and back matter."""
        current_section = "front"
        body_sections: List[Section] = []
        current_body_section = None
        
        for p in dom.raw_paragraphs:
            text_lower = p.text.strip().lower()
            
            # Transition logic (simplified)
            if current_section == "front":
                if any(text_lower.startswith(m) for m in self.abstract_markers):
                    # Still front matter, but specifically the abstract
                    dom.front_matter.abstract = p.text
                elif p.is_heading or (p.runs and p.runs[0].is_bold and len(p.text.split()) < 10):
                    # Transition to body on first heading after abstract/authors
                    current_section = "body"
                    current_body_section = Section(title=p.text, paragraphs=[])
                    body_sections.append(current_body_section)
                else:
                    # Collect title/authors (simplified heuristic)
                    if not dom.front_matter.title:
                        dom.front_matter.title = p.text
                    elif len(dom.front_matter.authors) == 0:
                        dom.front_matter.authors.append(p.text)
                    
            elif current_section == "body":
                if any(text_lower.startswith(m) for m in self.back_matter_markers):
                    current_section = "back"
                    # Handle back matter specific extraction in next steps
                elif p.is_heading or (p.runs and p.runs[0].is_bold and len(p.text.split()) < 10):
                    current_body_section = Section(title=p.text, paragraphs=[])
                    body_sections.append(current_body_section)
                else:
                    if current_body_section is not None:
                        current_body_section.paragraphs.append(p)
                        
            elif current_section == "back":
                if text_lower.startswith("reference"):
                    dom.back_matter.references.append(p.text)
                elif text_lower.startswith("acknowledgement"):
                    dom.back_matter.acknowledgements = p.text
                elif "conflict" in text_lower or "interest" in text_lower:
                    dom.back_matter.declaration_of_conflicting_interests = p.text
                elif text_lower.startswith("funding"):
                    dom.back_matter.funding = p.text

        dom.body = body_sections
        return dom
