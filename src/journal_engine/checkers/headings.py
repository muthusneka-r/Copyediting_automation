from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM
from journal_engine.headings.detector import HeadingDetector


@CheckerRegistry.register("headings")
class HeadingsChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        detector = HeadingDetector()
        
        # Heading hierarchy detection
        detector.detect_headings(dom)
        
        headings = [p for p in dom.raw_paragraphs if getattr(p, "is_heading", False)]
        
        previous_level = 0
        for idx, h in enumerate(headings):
            level = getattr(h, "heading_level", 1)
            
            # Level jump validation (e.g. going from Level 1 directly to Level 3)
            if level > previous_level + 1:
                issues.append(Issue(
                    rule_id="HEADING_LEVEL_JUMP",
                    category="Structure",
                    severity="Warning",
                    message=f"Heading level jump detected: Level {previous_level} to Level {level} for heading '{h.text}'.",
                    original=h.text,
                    para_index=h.docx_para_index,
                    rule_explanation=RuleExplanation(
                        rule_id="HEADING_LEVEL_JUMP",
                        description="Checks if heading level hierarchy is sequential.",
                        reason="Standard document structure should not skip heading levels."
                    )
                ))
            previous_level = level

        return issues
