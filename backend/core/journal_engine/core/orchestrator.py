import math
from typing import List, Dict, Any, Tuple
from concurrent.futures import ThreadPoolExecutor, as_completed
from journal_engine.dom import DocumentDOM
from journal_engine.core.models import Issue, AuthorQuery, TypesetterNote
from journal_engine.core.registry import CheckerRegistry


CANONICAL_RULE_MAP: Dict[str, str] = {
    "JSD_NUMBER_SPELLING_1_9": "NUMBER_SPELLING_1_9",
    "NUMBER_SPELLING_1_9": "NUMBER_SPELLING_1_9",
    "JSD_SINGLE_QUOTES": "SINGLE_QUOTES",
    "SINGLE_QUOTES": "SINGLE_QUOTES",
    "JSD_CENTURY_SPELLING": "CENTURY_SPELLING",
    "CENTURY_SPELLING": "CENTURY_SPELLING",
    "JSD_BLOCK_QUOTE_WARNING": "BLOCK_QUOTE_THRESHOLD",
    "BLOCK_QUOTE_THRESHOLD": "BLOCK_QUOTE_THRESHOLD",
    "STRUCT_ABSTRACT_LENGTH": "ABSTRACT_WORD_COUNT",
    "ABSTRACT_WORD_COUNT": "ABSTRACT_WORD_COUNT",
    "STRUCT_KW_COUNT": "KEYWORD_COUNT",
    "KEYWORD_COUNT": "KEYWORD_COUNT",
    "JSD_AUTHOR_CAPS": "AUTHOR_CASE_UPPER",
    "AUTHOR_CASE_UPPER": "AUTHOR_CASE_UPPER",
}


class EditorialOrchestrator:
    def __init__(self, profile: Dict[str, Any]):
        self.profile = profile
        self.active_checker_names = profile.get("checkers", [])
        # Ensure standard checkers are imported and registered in CheckerRegistry.
        # Do not swallow ImportErrors so genuine dependency failures are surfaced immediately.
        import journal_engine.checkers  # noqa: F401

    def run_pipeline(self, dom: DocumentDOM) -> Tuple[List[Issue], List[AuthorQuery], List[TypesetterNote], float]:
        """
        Runs all active checkers in parallel, gathers results,
        extracts queries/notes, and calculates the compliance score.
        """
        all_issues: List[Issue] = []
        checkers = []
        for name in self.active_checker_names:
            try:
                checker_cls = CheckerRegistry.get_checker(name)
                checkers.append((name, checker_cls()))
            except ValueError as ve:
                all_issues.append(Issue(
                    rule_id="CHECKER_NOT_FOUND",
                    category="General",
                    severity="Error",
                    message=f"Requested checker '{name}' is not registered in CheckerRegistry: {str(ve)}",
                    status="Fail"
                ))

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

        # Deduplicate issues gathered across parallel checkers
        deduped_issues: List[Issue] = []
        seen_issue_keys: set = set()
        for iss in all_issues:
            rule_norm = CANONICAL_RULE_MAP.get(iss.rule_id, iss.rule_id)
            orig_str = (iss.original or "").strip()
            is_doc_lvl = (iss.para_index < 0) or getattr(iss, "is_document_level", False)
            ctx = getattr(iss, "context", "") or ""
            if is_doc_lvl:
                key = ("DOC", rule_norm, orig_str, ctx)
            else:
                key = (iss.para_index, rule_norm, orig_str, ctx)
            if key in seen_issue_keys:
                continue
            seen_issue_keys.add(key)
            deduped_issues.append(iss)
        all_issues = deduped_issues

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
            "DISCREPANCY", "AUTHOR_CONFIRMATION", "BLOCK_QUOTE_THRESHOLD",
            "TABLE_UNCITED", "FIGURE_UNCITED", "HEADING_LEVEL_JUMP", "AQ_SENSITIVE_TERMINOLOGY",
            "AQ_UNCITED_REFERENCE", "AQ_UNLISTED_CITATION", "TITLE_UNEXPANDED_ACRONYM"
        }
        seen_queries = set()
        for issue in issues:
            classification = getattr(issue, "classification", "") or ""
            val_outcome = getattr(issue, "validation_outcome", "") or ""
            is_prov = getattr(issue, "is_provisional", False)

            # Skip provisional or pending reference validation issues
            if is_prov or val_outcome in ("provisional", "pending_document_validation") or classification in ("PROVISIONAL", "PENDING_DOCUMENT_VALIDATION"):
                continue

            # Check if this rule is explicitly defined as an Author Query
            is_aq = (
                issue.rule_id in author_query_rules or
                issue.rule_id.startswith("AQ_") or
                issue.category == "Author Query" or
                classification in ("EXTRA_REFERENCE", "CONFIRMED_MISSING") or
                ("Uncited Reference" in (issue.message or "")) or
                ("Reference Missing" in (issue.message or ""))
            )
            # Fallback keyword matching for Metadata/References/Scientific errors
            if not is_aq and issue.category in ["Metadata", "References", "Scientific"]:
                # Exclude punctuation rules from triggering Author Queries
                is_punc = any(p in issue.rule_id.lower() for p in ["comma", "period", "stop", "punct", "quote", "dash"])
                if not is_punc and issue.severity in ["Error", "Warning"] and any(keyword in issue.message.lower() for keyword in ["missing", "absent", "provide"]):
                    is_aq = True

            if is_aq:
                # Format standard SAGE phrasing for specific structural rules
                import re
                if issue.rule_id in ("FIGURE_UNCITED", "TABLE_UNCITED"):
                    elem_type = "Figures" if "FIGURE" in issue.rule_id else "Tables"
                    m_num = re.search(r'\b\d+\b', issue.message)
                    elem_id = m_num.group(0) if m_num else ""
                    text = (
                        f"Author: Please provide text cue for {elem_type} {elem_id}: Every display figure or table "
                        "needs to have a corresponding citation in the text. Please suggest where you would like to mention it in the text."
                    )
                elif issue.rule_id == "HEADING_LEVEL_JUMP":
                    text = "Author: Please check whether the hierarchy of section headings (Level A, Level B and Level C) is correct as set."
                elif classification == "CONFIRMED_MISSING" or "Reference Missing" in (issue.message or ""):
                    cit = issue.original or "the citation"
                    text = (
                        "Author: The following citations are not present in the reference list. "
                        "Please include the same in the list with complete bibliographic details "
                        "(article/chapter title, journal/book title, issue/volume number, page numbers, "
                        "publisher's information, whichever is applicable) or else allow us to delete them from the text: "
                        f"{cit}"
                    )
                elif classification == "EXTRA_REFERENCE" or "Uncited Reference" in (issue.message or ""):
                    ref = issue.original or "the reference"
                    text = (
                        "Author: The following references are not cited in the text. "
                        "Please cite the same in the text as appropriate or else allow us to delete them from the list: "
                        f"{ref}"
                    )
                else:
                    text = issue.message

                # Ensure the text is prefixed with "Author: "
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
