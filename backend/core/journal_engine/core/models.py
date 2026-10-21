import uuid
from typing import Optional, List, Dict, Any
from abc import ABC, abstractmethod
from pydantic import BaseModel, Field
from journal_engine.dom import DocumentDOM


class RuleExplanation(BaseModel):
    rule_id: str
    description: str
    example_violation: Optional[str] = ""
    example_correction: Optional[str] = ""
    reason: Optional[str] = ""


class Issue(BaseModel):
    issue_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    rule_id: str
    category: str  # e.g., "Spelling", "Grammar", "Structure", "Metadata", "Accessibility"
    severity: str  # "Error" | "Warning" | "Info"
    message: str
    original: str = ""
    corrected: Optional[str] = ""
    context: Optional[str] = ""
    para_index: int = -1
    global_para_index: Optional[int] = None
    is_document_level: bool = False
    confidence: float = 1.0
    rule_explanation: Optional[RuleExplanation] = None
    status: str = "Unresolved"  # "Unresolved", "Auto-fixed", "Pass", "Fail"
    accepted: bool = True       # Default accept/reject state for UI workflow
    page_number: Optional[int] = None
    validation_outcome: str = "none"  # "none", "provisional", "matched", "confirmed_missing", "unresolved"
    is_provisional: bool = False
    classification: Optional[str] = "NONE"


class AuthorQuery(BaseModel):
    query_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    category: str  # e.g., "Abstract", "Keywords", "Affiliation", "Reference"
    text: str
    para_index: int = -1
    global_para_index: Optional[int] = None
    is_document_level: bool = False


class TypesetterNote(BaseModel):
    note_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    category: str
    text: str
    para_index: int = -1


class Checker(ABC):
    """
    Abstract Base Class for all Validator/Checker plugins.
    """
    @abstractmethod
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        pass
