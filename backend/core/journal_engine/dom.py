from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any, Tuple

class Run(BaseModel):
    text: str
    is_bold: bool = False
    is_italic: bool = False
    is_superscript: bool = False
    is_subscript: bool = False
    # Context flags
    is_quote: bool = False
    is_citation: bool = False
    is_url: bool = False
    is_protected: bool = False
    node_type: str = "w:r"

class Paragraph(BaseModel):
    id: str
    style_name: str
    text: str
    runs: List[Run]
    is_heading: bool = False
    heading_level: Optional[int] = None
    is_list_item: bool = False
    is_reference: bool = False
    # Provenance — where this paragraph lives in the original DOCX
    # "body" | "table:r{row}c{col}" | "header" | "footer"
    source: str = "body"
    # The exact index in self.doc.paragraphs (body) or None for table cells
    docx_para_index: Optional[int] = None
    # Map of char index in `text` to run index in `runs`
    source_map: List[int] = Field(default_factory=list)

    def validate_issue_against_source(self, char_start: int, char_end: int, original: str) -> Tuple[bool, str]:
        """
        Performs strict source-range validation.
        Returns (is_valid, reason)
        """
        if char_start < 0 or char_end <= char_start:
            return False, "Invalid character range"
        if char_end > len(self.text):
            return False, "Range exceeds paragraph length"
        if self.text[char_start:char_end] != original:
            return False, f"Text mismatch: '{self.text[char_start:char_end]}' != '{original}'"
            
        if self.source_map:
            for i in range(char_start, char_end):
                if i < len(self.source_map):
                    run_idx = self.source_map[i]
                    if run_idx < len(self.runs):
                        if self.runs[run_idx].node_type == 'boundary':
                            return False, "Issue crosses an unrepresented structural boundary"
        return True, "Valid"

    def compute_source_nav_context(self, char_start: int, char_end: int) -> Tuple[str, int]:
        """
        Computes nav_context and nav_offset using the literal text from runs,
        skipping any artificial boundary runs.
        """
        if char_start < 0 or char_end <= char_start or char_start >= len(self.text):
            return "", -1
            
        # First, expand the context window in the analysis text
        window = 15
        ctx_start = max(0, char_start - window)
        ctx_end = min(len(self.text), char_end + window)
        
        while ctx_start > 0 and not self.text[ctx_start - 1].isspace():
            ctx_start -= 1
        while ctx_end < len(self.text) and not self.text[ctx_end].isspace():
            ctx_end += 1

        # Now extract the exact characters from runs, skipping 'boundary' runs
        if self.source_map:
            nav_context_parts = []
            nav_offset = 0
            for i in range(ctx_start, ctx_end):
                if i < len(self.source_map):
                    run_idx = self.source_map[i]
                    if run_idx < len(self.runs):
                        run = self.runs[run_idx]
                        if run.node_type != 'boundary':
                            nav_context_parts.append(self.text[i])
                            if i < char_start:
                                nav_offset += 1
            return "".join(nav_context_parts), nav_offset
        else:
            return self.text[ctx_start:ctx_end], (char_start - ctx_start)

class Section(BaseModel):
    title: Optional[str]
    paragraphs: List[Paragraph]

class FrontMatter(BaseModel):
    title: Optional[str] = None
    authors: List[str] = []
    affiliations: List[str] = []
    corresponding_author: Optional[Dict[str, str]] = None
    abstract: Optional[str] = None
    keywords: List[str] = []

class BackMatter(BaseModel):
    acknowledgements: Optional[str] = None
    declaration_of_conflicting_interests: Optional[str] = None
    funding: Optional[str] = None
    references: List[str] = []

class DocumentDOM(BaseModel):
    front_matter: FrontMatter = Field(default_factory=FrontMatter)
    body: List[Section] = []
    back_matter: BackMatter = Field(default_factory=BackMatter)
    raw_paragraphs: List[Paragraph] = []
    document_metadata: Dict[str, Any] = Field(default_factory=dict)
    is_selection: bool = False
    analysis_scope: str = "full_document"
