from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


@CheckerRegistry.register("back_matter")
class BackMatterChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        
        # SAGE style guide requires specific back matter declarations:
        # e.g., 'Conflict of Interest', 'Funding', 'Acknowledgements', 'Author Contributions'
        declarations_required = profile.get("back_matter_declarations", [
            "Declaration of Conflicting Interests",
            "Funding",
            "Acknowledgements"
        ])
        
        full_text = " ".join(p.text for p in dom.raw_paragraphs).lower()
        
        for dec in declarations_required:
            # Check if declaration header or keywords are present in the text
            found = any(keyword in full_text for keyword in [dec.lower(), dec.replace(" ", "").lower()])
            if not found:
                issues.append(Issue(
                    rule_id="MISSING_DECLARATION",
                    category="Structure",
                    severity="Warning",
                    message=f"Missing declaration section: '{dec}'.",
                    rule_explanation=RuleExplanation(
                        rule_id="MISSING_DECLARATION",
                        description="Checks for mandatory publisher declaration sections in back matter.",
                        reason="Publisher compliance requires statement of funding, conflict of interest, etc."
                    )
                ))
                
        return issues
