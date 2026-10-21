import re
from typing import List, Dict, Any
from collections import defaultdict
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


@CheckerRegistry.register("accessibility")
class AccessibilityChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        
        # 1. Check for alt text placeholders or empty captions in figures/tables
        for idx, p in enumerate(dom.raw_paragraphs):
            text_lower = p.text.lower()
            
            # Checks for empty captions
            if (text_lower.startswith("table ") or text_lower.startswith("figure ")) and len(p.text.strip()) < 10:
                issues.append(Issue(
                    rule_id="EMPTY_CAPTION",
                    category="Accessibility",
                    severity="Error",
                    message=f"Possible empty table or figure caption detected at paragraph: '{p.text}'.",
                    original=p.text,
                    para_index=idx,
                    rule_explanation=RuleExplanation(
                        rule_id="EMPTY_CAPTION",
                        description="Checks if all captions are complete and describe the element.",
                        reason="Accessibility guidelines (e.g. WCAG) require descriptive text for non-text objects."
                    )
                ))

        # 2. Check for accessible table headers in multi-row data tables (WCAG 1.3.1)
        # Single-cell storyboard component boxes (r0c0) are exempt.
        table_cells = defaultdict(list)
        for idx, p in enumerate(dom.raw_paragraphs):
            m = re.match(r"^table:(\d+):r(\d+)c(\d+)", getattr(p, "source", ""))
            if m:
                tbl_idx = int(m.group(1))
                row_idx = int(m.group(2))
                col_idx = int(m.group(3))
                table_cells[tbl_idx].append((row_idx, col_idx, idx, p))

        # Collect declared table captions to identify formal data tables in the manuscript
        has_formal_data_tables = any(
            re.match(r'^\s*(?:<[^>]+>\s*)*Table\s+\d+', p.text, re.IGNORECASE)
            for p in dom.raw_paragraphs
        )

        for tbl_idx, cells in table_cells.items():
            max_row = max(r for r, c, idx, p in cells)
            # Only multi-row tables can be data tables requiring header rows
            if max_row > 0:
                row0_cells = [p for r, c, idx, p in cells if r == 0]
                row0_text = "".join(p.text.strip() for p in row0_cells)
                
                # Check whether DOCX structure establishes header semantics:
                # e.g. row 0 uses dedicated Table Header / Heading styles, or manuscript formally declares data tables
                has_header_style = any("header" in (p.style_name or "").lower() or "heading" in (p.style_name or "").lower() for p in row0_cells)
                is_established_data_table = has_header_style or has_formal_data_tables

                if not row0_text and is_established_data_table:
                    first_idx = cells[0][2]
                    g_idx = getattr(cells[0][3], "docx_para_index", None)
                    issues.append(Issue(
                        rule_id="TABLE_ACCESSIBILITY_HEADER",
                        category="Accessibility",
                        severity="Warning",
                        message=f"Multi-row data table (Table {tbl_idx + 1}) is missing header row text, which is required for screen reader accessibility (WCAG 1.3.1).",
                        original="",
                        para_index=first_idx,
                        global_para_index=g_idx if g_idx is not None else first_idx,
                        rule_explanation=RuleExplanation(
                            rule_id="TABLE_ACCESSIBILITY_HEADER",
                            description="Ensures data tables contain header rows for screen reader accessibility.",
                            reason="WCAG 1.3.1 requires that tabular data includes header cells so that screen reader users can identify row and column relationships."
                        )
                    ))
                
        return issues
