import math
from typing import List, Dict, Any, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
from journal_engine.dom import DocumentDOM
from journal_engine.core.models import Issue, AuthorQuery, TypesetterNote
from journal_engine.core.registry import CheckerRegistry


class EditorialOrchestrator:
    def __init__(self, profile: Dict[str, Any]):
        self.profile = profile
        self.active_checker_names = profile.get("checkers", [])

    def run_pipeline(self, dom: DocumentDOM) -> Tuple[List[Issue], List[AuthorQuery], List[TypesetterNote], float]:
        """
        Runs all active checkers in parallel, gathers results,
        extracts queries/notes, and calculates the compliance score.
        """
        checkers = []
        for name in self.active_checker_names:
            try:
                checker_cls = CheckerRegistry.get_checker(name)
                checkers.append((name, checker_cls()))
            except ValueError:
                # Log or ignore unregistered checkers
                pass

        all_issues: List[Issue] = []

        # Run independent checkers in parallel
        with ThreadPoolExecutor(max_workers=min(len(checkers) or 1, 8)) as executor:
            future_to_name = {
                executor.submit(checker.check, dom, self.profile): name
                for name, checker in checkers
            }
            for future in as_completed(future_to_name):
                name = future_to_name[future]
                try:
                    issues = future.result()
                    all_issues.extend(issues)
                except Exception as e:
                    # Capture exception gracefully to avoid failing the entire pipeline
                    all_issues.append(Issue(
                        rule_id="CHECKER_CRASH",
                        category="General",
                        severity="Error",
                        message=f"Checker '{name}' crashed: {str(e)}",
                        status="Fail"
                    ))

        # Generate Author Queries and Typesetter Notes from issues
        author_queries = self._extract_author_queries(all_issues, dom)
        typesetter_notes = self._extract_typesetter_notes(all_issues, dom)

        # Calculate Publication Compliance Score (0 to 100)
        compliance_score = self._calculate_compliance_score(all_issues)

        return all_issues, author_queries, typesetter_notes, compliance_score

    def _extract_author_queries(self, issues: List[Issue], dom: DocumentDOM) -> List[AuthorQuery]:
        queries = []
        for issue in issues:
            # If an issue indicates missing critical information, generate an author query
            if issue.severity == "Error" and any(keyword in issue.message.lower() for keyword in ["missing", "absent", "provide"]):
                queries.append(AuthorQuery(
                    category=issue.category,
                    text=f"Rule: {issue.rule_id} - {issue.message}",
                    para_index=issue.para_index
                ))
        return queries

    def _extract_typesetter_notes(self, issues: List[Issue], dom: DocumentDOM) -> List[TypesetterNote]:
        notes = []
        for issue in issues:
            # If an issue has formatting suggestions or design guidelines (e.g. alignment)
            if issue.category in ["Structure", "Accessibility", "Typography"] and issue.severity == "Warning":
                notes.append(TypesetterNote(
                    category=issue.category,
                    text=f"Check layout/formatting: {issue.message}",
                    para_index=issue.para_index
                ))
        return notes

    def _calculate_compliance_score(self, issues: List[Issue]) -> float:
        """
        Calculates a publication readiness score from 0.0 to 100.0.
        Errors deduct 5 points, Warnings deduct 2 points, Infos deduct 0.5 points.
        """
        total_deduction = 0.0
        for issue in issues:
            if issue.status == "Pass":
                continue
            if issue.severity == "Error":
                total_deduction += 5.0
            elif issue.severity == "Warning":
                total_deduction += 2.0
            else:
                total_deduction += 0.5

        score = max(0.0, 100.0 - total_deduction)
        return round(score, 1)
