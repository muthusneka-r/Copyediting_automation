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
                    
        return issues
