from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


@CheckerRegistry.register("accessibility")
class AccessibilityChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        
        # Check for alt text placeholders or empty captions in figures/tables
        for idx, p in enumerate(dom.raw_paragraphs):
            text_lower = p.text.lower()
            
            # Checks for empty captions
            if (text_lower.startswith("table ") or text_lower.startswith("figure ")) and len(p.text.strip()) < 10:
                issues.append(Issue(
                    rule_id="EMPTY_CAPTION",
                    category="Accessibility",
                    severity="Error",
                    message=f"Possible empty table or figure caption detected at paragraph: '{p.text}'.",
                    original=p.text,
                    para_index=idx,
                    rule_explanation=RuleExplanation(
                        rule_id="EMPTY_CAPTION",
                        description="Checks if all captions are complete and describe the element.",
                        reason="Accessibility guidelines (e.g. WCAG) require descriptive text for non-text objects."
                    )
                ))
                
        return issues
