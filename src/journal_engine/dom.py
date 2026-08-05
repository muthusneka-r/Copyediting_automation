from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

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
