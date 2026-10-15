import os
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.core.rules_db import get_configs_dir
from journal_engine.dom import DocumentDOM
from journal_engine.rules.engine import RuleEngine


@CheckerRegistry.register("copy_editing")
class CopyEditingChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        # Resolve config name from profile
        publisher = profile.get("publisher", "sage_india")
        pub_slug = publisher.lower().replace(' ', '_')
        config_name = f"{pub_slug}.json"
        
        # Check standard config directories
        configs_dir = get_configs_dir()
        config_path = os.path.join(configs_dir, config_name)
        if not os.path.exists(config_path) and "jsd" in pub_slug:
            candidate_jsd = os.path.join(configs_dir, "jsd.json")
            if os.path.exists(candidate_jsd):
                config_path = candidate_jsd
        if not os.path.exists(config_path):
            config_path = os.path.join(configs_dir, "sage_india.json")
            
        rule_engine = RuleEngine(config_path)
        # We perform a dry run to gather failures and suggestions
        rule_results = rule_engine.validate_document(dom, dry_run=True)
        
        issues = []
        for r in rule_results:
            if r.status != "Pass":
                issue_kwargs: Dict[str, Any] = {
                    "rule_id": r.rule_id,
                    "category": r.category or "General",
                    "severity": r.severity or "Warning",
                    "message": r.message,
                    "original": r.original,
                    "corrected": r.corrected,
                    "para_index": r.para_index,
                    "status": r.status,
                    "accepted": r.accepted,
                    "rule_explanation": RuleExplanation(
                        rule_id=r.rule_id,
                        description=r.message,
                        reason=r.message
                    )
                }
                if r.fix_id:
                    issue_kwargs["issue_id"] = r.fix_id
                issues.append(Issue(**issue_kwargs))
        return issues
