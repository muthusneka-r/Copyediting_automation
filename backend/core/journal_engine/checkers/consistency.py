import os
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.core.rules_db import ProfileDB, get_configs_dir
from journal_engine.dom import DocumentDOM
from journal_engine.language.consistency import ConsistencyChecker


@CheckerRegistry.register("consistency")
class ConsistencyCheckerPlugin(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        
        # Load spelling config from language configs folder
        config_dir = os.path.join(get_configs_dir(), "language")
        spelling_path = os.path.join(config_dir, "spelling.json")
        
        checker = ConsistencyChecker(spelling_path)
        report = checker.check(dom)
        
        if report.get("is_mixed"):
            issues.append(Issue(
                rule_id="LANG_CONSISTENCY",
                category="Spelling",
                severity="Warning",
                message=f"Mixed UK/US spelling variants detected in document. Found {report['uk_count']} UK words and {report['us_count']} US words.",
                rule_explanation=RuleExplanation(
                    rule_id="LANG_CONSISTENCY",
                    description="Ensures consistent UK or US spelling variant usage throughout the document.",
                    reason=f"Publisher style mandates spelling consistency. Recommendation is to standardize to {report['recommended_target']} English."
                )
            ))
            
        return issues
