import re
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM
from journal_engine.headings.detector import HeadingDetector


@CheckerRegistry.register("headings")
class HeadingsChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        detector = HeadingDetector()
        
        # Heading hierarchy detection
        detector.detect_headings(dom)
        
        headings = [p for p in dom.raw_paragraphs if getattr(p, "is_heading", False)]
        
        # Profile-driven casing check
        heading_levels_spec = profile.get("heading_levels", {})
        level_a_spec = heading_levels_spec.get("Level A") or profile.get("heading_a_case")
        level_bc_spec = heading_levels_spec.get("Level B") or profile.get("heading_bc_case")

        previous_level = 0
        for idx, h in enumerate(headings):
            level = getattr(h, "heading_level", 1)
            clean_head = re.sub(r'^<Level [A-C]>\s*', '', h.text).strip()
            
            # Skip Title and References/Acks
            if clean_head.lower() in ["references", "reference", "acknowledgement", "acknowledgements"]:
                continue

            # Check Capitalization
            if level == 1 and level_a_spec == "uppercase":
                if not clean_head.isupper() and any(c.isalpha() for c in clean_head):
                    issues.append(Issue(
                        rule_id="HEADING_LEVEL_A_CAPS",
                        category="Structure",
                        severity="Warning",
                        message=f"Journal style requires Level A headings to be in ALL CAPS: '{clean_head}'.",
                        original=clean_head,
                        corrected=clean_head.upper(),
                        para_index=h.docx_para_index,
                        rule_explanation=RuleExplanation(
                            rule_id="HEADING_LEVEL_A_CAPS",
                            description="Checks Level A heading capitalization.",
                            reason="Style sheet specifies Level A headings must be in ALL CAPS."
                        )
                    ))
            elif level in (2, 3) and level_bc_spec == "title_case":
                # Check and convert to Title Case (standard title casing preserving small words)
                def _to_title_case(s: str) -> str:
                    minor_words = {"a", "an", "the", "and", "but", "or", "for", "nor", "on", "in", "at", "to", "by", "of", "with"}
                    tokens = s.split()
                    new_tokens = []
                    for w_idx, tok in enumerate(tokens):
                        clean_w = re.sub(r'^\W+|\W+$', '', tok)
                        if not clean_w:
                            new_tokens.append(tok)
                            continue
                        if w_idx == 0 or w_idx == len(tokens) - 1 or clean_w.lower() not in minor_words:
                            capped = clean_w[0].upper() + clean_w[1:]
                            new_tokens.append(tok.replace(clean_w, capped, 1))
                        else:
                            lowered = clean_w.lower()
                            new_tokens.append(tok.replace(clean_w, lowered, 1))
                    return " ".join(new_tokens)

                corrected_head = _to_title_case(clean_head)
                if clean_head != corrected_head:
                    issues.append(Issue(
                        rule_id="HEADING_LEVEL_BC_CASE",
                        category="Structure",
                        severity="Warning",
                        message=f"Journal style requires Level {level} headings to be in Title Case: '{clean_head}'.",
                        original=clean_head,
                        corrected=corrected_head,
                        para_index=h.docx_para_index,
                        rule_explanation=RuleExplanation(
                            rule_id="HEADING_LEVEL_BC_CASE",
                            description="Checks Level B/C heading title casing.",
                            reason="Style sheet specifies Level B and C headings must be in Title Case."
                        )
                    ))

            # Level jump validation (e.g. going from Level 1 directly to Level 3)
            if level > previous_level + 1 and previous_level > 0:
                issues.append(Issue(
                    rule_id="HEADING_LEVEL_JUMP",
                    category="Structure",
                    severity="Warning",
                    message=f"Heading level jump detected: Level {previous_level} to Level {level} for heading '{h.text}'.",
                    original=h.text,
                    para_index=h.docx_para_index,
                    rule_explanation=RuleExplanation(
                        rule_id="HEADING_LEVEL_JUMP",
                        description="Checks if heading level hierarchy is sequential.",
                        reason="Standard document structure should not skip heading levels."
                    )
                ))
            previous_level = level

        return issues
