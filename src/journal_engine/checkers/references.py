from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


@CheckerRegistry.register("references")
class ReferencesChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        references = dom.back_matter.references
        
        # Build full body text to check citations
        body_text = " ".join([p.text for p in dom.raw_paragraphs])
        
        # Determine if we are doing APA 7 (JSD profile requires this)
        # We can just apply it as a general check or check the profile name
        # We'll just apply some general best practices and specific APA 7 rules
        is_jsd = profile.get("publisher") == "JSD Journal"
        
        for idx, ref in enumerate(references):
            words = ref.split()
            if words:
                first_author = words[0].strip(".,()")
                # Basic check for citation presence
                if len(first_author) > 2 and first_author.lower() not in body_text.lower():
                    issues.append(Issue(
                        rule_id="UNCITED_REFERENCE",
                        category="References",
                        severity="Warning",
                        message=f"Reference '{ref[:40]}...' is listed in the bibliography but does not appear to be cited in the body text.",
                        original=ref,
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="UNCITED_REFERENCE",
                            description="Verifies that all bibliographic items have corresponding text citations.",
                            reason="Academic publishing standards require all items in the reference list to be cited in the text."
                        )
                    ))
                    
                # APA 7 check: Use ampersand '&' instead of 'and' for multiple authors in reference list
                if is_jsd and " and " in ref:
                    issues.append(Issue(
                        rule_id="APA7_AMPERSAND",
                        category="References",
                        severity="Warning",
                        message=f"APA 7 style requires using an ampersand (&) instead of 'and' in the reference list.",
                        original="and",
                        corrected="&",
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id="APA7_AMPERSAND",
                            description="Checks for APA 7 compliant author separation.",
                            reason="APA 7 requires '&' between the last two authors in the reference list."
                        )
                    ))
                    
        return issues
