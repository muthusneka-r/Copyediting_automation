import re
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


@CheckerRegistry.register("tables_figures")
class TablesFiguresChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        
        full_text = " ".join(p.text for p in dom.raw_paragraphs)
        
        # Scan paragraphs to find Table/Figure titles/captions
        # e.g., "Table 1. Employee Turnover details" or "Figure 3: Accuracy Curve"
        table_caption_pat = re.compile(r'\bTable\s+(\d+)\b', re.IGNORECASE)
        figure_caption_pat = re.compile(r'\bFigure\s+(\d+)\b', re.IGNORECASE)
        
        found_tables = []
        found_figures = []
        
        for idx, p in enumerate(dom.raw_paragraphs):
            t_match = table_caption_pat.search(p.text)
            if t_match and len(p.text) < 150:  # Caption paragraphs are usually short
                num = int(t_match.group(1))
                found_tables.append((num, idx, p.text))
                
            f_match = figure_caption_pat.search(p.text)
            if f_match and len(p.text) < 150:
                num = int(f_match.group(1))
                found_figures.append((num, idx, p.text))

        # Check sequential numbering
        def check_sequence(items, label):
            items_sorted = sorted(items, key=lambda x: x[0])
            for i, (num, idx, text) in enumerate(items_sorted, 1):
                if num != i:
                    issues.append(Issue(
                        rule_id=f"{label.upper()}_SEQUENCE",
                        category="Structure",
                        severity="Warning",
                        message=f"{label} numbering is out of sequence. Found '{num}' but expected '{i}'.",
                        original=text,
                        para_index=idx,
                        rule_explanation=RuleExplanation(
                            rule_id=f"{label.upper()}_SEQUENCE",
                            description=f"Ensures sequential numbering of {label.lower()}s.",
                            reason=f"All {label.lower()}s must be numbered in order of appearance."
                        )
                    ))

        # Check sequence
        check_sequence(found_tables, "Table")
        check_sequence(found_figures, "Figure")
        
        # Check if table/figure is cited in body text (caption itself must not count)
        caption_indices = {idx for num, idx, text in found_tables} | {idx for num, idx, text in found_figures}
        body_text_to_search = " ".join(p.text for i, p in enumerate(dom.raw_paragraphs) if i not in caption_indices)

        for num, idx, text in found_tables:
            citation = f"Table {num}"
            if citation.lower() not in body_text_to_search.lower():
                issues.append(Issue(
                    rule_id="TABLE_UNCITED",
                    category="Structure",
                    severity="Warning",
                    message=f"Table {num} is declared but not cited/referenced in the body text.",
                    original=text,
                    para_index=idx,
                    rule_explanation=RuleExplanation(
                        rule_id="TABLE_UNCITED",
                        description="Ensures all tables are mentioned/cited in the text.",
                        reason="Every table must have a corresponding citation in the manuscript body."
                    )
                ))

        for num, idx, text in found_figures:
            citation = f"Figure {num}"
            if citation.lower() not in body_text_to_search.lower():
                issues.append(Issue(
                    rule_id="FIGURE_UNCITED",
                    category="Structure",
                    severity="Warning",
                    message=f"Figure {num} is declared but not cited/referenced in the body text.",
                    original=text,
                    para_index=idx,
                    rule_explanation=RuleExplanation(
                        rule_id="FIGURE_UNCITED",
                        description="Ensures all figures are mentioned/cited in the text.",
                        reason="Every figure must have a corresponding citation in the manuscript body."
                    )
                ))

        return issues
