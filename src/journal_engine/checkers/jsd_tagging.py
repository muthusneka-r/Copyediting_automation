import re
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


@CheckerRegistry.register("jsd_tagging")
class JSDTaggingChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        
        # JSD Tagging: Author names should be in capitals
        # JSD Tagging: Keywords and key terms should be set in the same line
        # Check Author names
        if dom.front_matter.authors:
            for i, author in enumerate(dom.front_matter.authors):
                if not author.isupper():
                    issues.append(Issue(
                        rule_id="JSD_AUTHOR_CAPS",
                        category="Structure",
                        severity="Warning",
                        message=f"JSD style requires author names to be set in ALL CAPS.",
                        original=author,
                        corrected=author.upper(),
                        rule_explanation=RuleExplanation(
                            rule_id="JSD_AUTHOR_CAPS",
                            description="Checks author name capitalization.",
                            reason="JSD requires author names to be set in capital letters."
                        )
                    ))
        
        # Check keywords on the same line. If the keywords were parsed as multiple paragraphs, they might not be on the same line.
        # This can be handled by just warning if they are separated.
        # Also check corresponding author's email after affiliation
        
        return issues
