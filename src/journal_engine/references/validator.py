from typing import List, Tuple
from journal_engine.dom import DocumentDOM
import re

class ReferenceValidator:
    def __init__(self, style="APA"):
        self.style = style

    def validate(self, dom: DocumentDOM) -> List[str]:
        errors = []
        references = dom.back_matter.references
        body_text = " ".join([p.text for s in dom.body for p in s.paragraphs])
        
        # Very basic check: are all references cited?
        # A real implementation would parse the authors/years from the reference strings
        for ref in references:
            # Extract first author surname as a basic heuristic
            words = ref.split()
            if words:
                first_author = words[0].strip(".,")
                if len(first_author) > 3 and first_author not in body_text:
                    errors.append(f"Reference '{ref[:30]}...' does not appear to be cited in the text.")
                    
        # Check if references are alphabetical
        # (This is just a stub for the complex rules outlined in the style guide)
        return errors
