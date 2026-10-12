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
        author_query_rules = {
            "AUTHOR_QUERY", "MISSING_AFFILIATION", "MISSING_ABSTRACT", "MISSING_KEYWORDS",
            "ABSTRACT_WORD_COUNT", "KEYWORD_COUNT", "KEYWORD_PLACEMENT",
            "CORRESPONDING_AUTHOR_PLACEMENT", "UNCITED_REFERENCE", "REF_MISMATCH",
            "SCI_UNCITED", "UNCLEAR_MEANING", "INCOMPLETE_SENTENCE", "MISSING_INFORMATION",
            "MISSING_REFERENCE_INFORMATION", "MISSING_FIGURE_SOURCE", "MISSING_TABLE_SOURCE",
            "DISCREPANCY", "AUTHOR_CONFIRMATION", "BLOCK_QUOTE_THRESHOLD"
        }
        seen_queries = set()
        for issue in issues:
            # Check if this rule is explicitly defined as an Author Query
            is_aq = (
                issue.rule_id in author_query_rules or
                issue.rule_id.startswith("AQ_") or
                issue.category == "Author Query"
            )
            # Fallback keyword matching for Metadata/References/Scientific errors
            if not is_aq and issue.category in ["Metadata", "References", "Scientific"]:
                # Exclude punctuation rules from triggering Author Queries
                is_punc = any(p in issue.rule_id.lower() for p in ["comma", "period", "stop", "punct", "quote", "dash"])
                if not is_punc and issue.severity in ["Error", "Warning"] and any(keyword in issue.message.lower() for keyword in ["missing", "absent", "provide"]):
                    is_aq = True

            if is_aq:
                # Ensure the text is prefixed with "Author: "
                text = issue.message
                if not text.startswith("Author:"):
                    text = f"Author: {text}"

                is_doc_level = issue.para_index < 0 or getattr(issue, "is_document_level", False)
                q_key = (issue.rule_id, issue.category) if is_doc_level else (issue.rule_id, issue.para_index, text)
                if q_key in seen_queries:
                    continue
                seen_queries.add(q_key)

                queries.append(AuthorQuery(
                    category=issue.category,
                    text=text,
                    para_index=issue.para_index if not is_doc_level else -1,
                    is_document_level=is_doc_level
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
