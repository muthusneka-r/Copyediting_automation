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
        # Handles both flat numbers ("Table 1:") and module-dotted numbers ("Table 6.1:")
        # Captions begin with "Table X" or "Figure X" followed by a separator (: - — – or period with trailing whitespace)
        table_caption_pat = re.compile(
            r'^\s*(?:<[^>]+>\s*)*Table\s+(\d+(?:\.\d+)?)(?:\s*[:—–\-]|(?:\.\s+))',
            re.IGNORECASE
        )
        figure_caption_pat = re.compile(
            r'^\s*(?:<[^>]+>\s*)*Figure\s+(\d+(?:\.\d+)?)(?:\s*[:—–\-]|(?:\.\s+))',
            re.IGNORECASE
        )
        
        found_tables = []
        found_figures = []
        
        for idx, p in enumerate(dom.raw_paragraphs):
            p_clean = p.text.strip()
            g_idx = p.docx_para_index if p.docx_para_index is not None else idx
            # Captions can be descriptive up to 450 characters
            if len(p_clean) < 450:
                t_match = table_caption_pat.match(p_clean)
                if t_match:
                    num_str = t_match.group(1)
                    found_tables.append((num_str, idx, g_idx, p.text))
                    continue
                    
                f_match = figure_caption_pat.match(p_clean)
                if f_match:
                    num_str = f_match.group(1)
                    found_figures.append((num_str, idx, g_idx, p.text))
                    continue

        # Check sequential numbering supporting flat integers (1, 2, 3) and modular dotted (6.1, 6.2, 6.3)
        def check_sequence(items, label):
            if not items:
                return

            has_dotted = any("." in num_str for num_str, _, _, _ in items)
            if has_dotted:
                # Group by module/chapter prefix
                from collections import defaultdict
                groups = defaultdict(list)
                for num_str, idx, g_idx, text in items:
                    parts = num_str.split(".")
                    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                        major, minor = int(parts[0]), int(parts[1])
                        groups[major].append((minor, num_str, idx, g_idx, text))
                    else:
                        # Fallback for unexpected format
                        groups[0].append((0, num_str, idx, g_idx, text))

                for major, grp_items in groups.items():
                    for expected_minor, (actual_minor, num_str, idx, g_idx, text) in enumerate(grp_items, 1):
                        if actual_minor != expected_minor:
                            issues.append(Issue(
                                rule_id=f"{label.upper()}_SEQUENCE",
                                category="Structure",
                                severity="Warning",
                                message=f"{label} numbering is out of sequence. Found '{label} {num_str}' but expected '{label} {major}.{expected_minor}'.",
                                original=text,
                                para_index=idx,
                                global_para_index=g_idx,
                                rule_explanation=RuleExplanation(
                                    rule_id=f"{label.upper()}_SEQUENCE",
                                    description=f"Ensures sequential numbering of {label.lower()}s.",
                                    reason=f"All {label.lower()}s must be numbered in order of appearance without gaps."
                                )
                            ))
            else:
                for expected_num, (num_str, idx, g_idx, text) in enumerate(items, 1):
                    actual_num = int(num_str) if num_str.isdigit() else 0
                    if actual_num != expected_num:
                        issues.append(Issue(
                            rule_id=f"{label.upper()}_SEQUENCE",
                            category="Structure",
                            severity="Warning",
                            message=f"{label} numbering is out of sequence. Found '{label} {num_str}' but expected '{label} {expected_num}'.",
                            original=text,
                            para_index=idx,
                            global_para_index=g_idx,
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
        caption_indices = {idx for _, idx, _, _ in found_tables} | {idx for _, idx, _, _ in found_figures}
        body_text_to_search = " ".join(p.text for i, p in enumerate(dom.raw_paragraphs) if i not in caption_indices)

        for num_str, idx, g_idx, text in found_tables:
            citation = f"Table {num_str}"
            if citation.lower() not in body_text_to_search.lower():
                issues.append(Issue(
                    rule_id="TABLE_UNCITED",
                    category="Structure",
                    severity="Warning",
                    message=f"Table {num_str} is declared but not cited/referenced in the body text.",
                    original=text,
                    para_index=idx,
                    global_para_index=g_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="TABLE_UNCITED",
                        description="Ensures all tables are mentioned/cited in the text.",
                        reason="Every table must have a corresponding citation in the manuscript body."
                    )
                ))

        for num_str, idx, g_idx, text in found_figures:
            citation = f"Figure {num_str}"
            if citation.lower() not in body_text_to_search.lower():
                issues.append(Issue(
                    rule_id="FIGURE_UNCITED",
                    category="Structure",
                    severity="Warning",
                    message=f"Figure {num_str} is declared but not cited/referenced in the body text.",
                    original=text,
                    para_index=idx,
                    global_para_index=g_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="FIGURE_UNCITED",
                        description="Ensures all figures are mentioned/cited in the text.",
                        reason="Every figure must have a corresponding citation in the manuscript body."
                    )
                ))

        return issues
