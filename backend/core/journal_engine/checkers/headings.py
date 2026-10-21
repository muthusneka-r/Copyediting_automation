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
            raw_level = getattr(h, "heading_level", None)
            try:
                level = int(raw_level) if raw_level is not None else 1
            except (ValueError, TypeError):
                level = 1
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
                        global_para_index=h.docx_para_index,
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
                        global_para_index=h.docx_para_index,
                        rule_explanation=RuleExplanation(
                            rule_id="HEADING_LEVEL_BC_CASE",
                            description="Checks Level B/C heading title casing.",
                            reason="Style sheet specifies Level B and C headings must be in Title Case."
                        )
                    ))

            # Heading case: Sentence Case (UniSC style §4.15)
            if profile.get("heading_case") == "sentence_case" or level_a_spec == "sentence_case":
                words = clean_head.split()
                if len(words) > 1:
                    capitalized_content_words = [
                        w for w_i, w in enumerate(words[1:], 1)
                        if w[0].isupper() and not w.isupper() and len(w) > 3
                    ]
                    if len(capitalized_content_words) >= 2:
                        corrected_sentence = words[0].capitalize() + " " + " ".join(
                            w if w.isupper() else w.lower() for w in words[1:]
                        )
                        issues.append(Issue(
                            rule_id="HEADING_SENTENCE_CASE",
                            category="Structure",
                            severity="Warning",
                            message=f"Section headings must be set in sentence case: '{clean_head}'.",
                            original=clean_head,
                            corrected=corrected_sentence,
                            para_index=h.docx_para_index,
                            global_para_index=h.docx_para_index,
                            rule_explanation=RuleExplanation(
                                rule_id="HEADING_SENTENCE_CASE",
                                description="Checks that headings are in sentence case.",
                                reason="UniSC §4.15 specifies that sentence case should be used for headings and captions."
                            )
                        ))

            # Colons in headings (UniSC §4.15, §6.2)
            colons_count = clean_head.count(":")
            if colons_count > 1:
                issues.append(Issue(
                    rule_id="HEADING_MULTIPLE_COLONS",
                    category="Structure",
                    severity="Warning",
                    message=f"Never use more than one colon in a heading: '{clean_head}'. Change second colon to an en dash or recast.",
                    original=clean_head,
                    para_index=h.docx_para_index,
                    global_para_index=h.docx_para_index,
                    rule_explanation=RuleExplanation(
                        rule_id="HEADING_MULTIPLE_COLONS",
                        description="Checks that headings contain at most one colon.",
                        reason="UniSC §4.15 specifies that headings should never contain more than one colon."
                    )
                ))
            elif colons_count == 1:
                prefix_part, suffix_part = clean_head.split(":", 1)
                prefix_stripped = prefix_part.strip().lower()
                suffix_stripped = suffix_part.strip()
                if suffix_stripped:
                    first_word = suffix_stripped.split()[0]
                    # Exception headings: Activity, Discuss, Read, Watch, Listen
                    is_cap_exception = prefix_stripped in ["activity", "discuss", "read", "watch", "listen"]
                    if is_cap_exception:
                        if first_word and first_word[0].islower():
                            capped_word = first_word[0].upper() + first_word[1:]
                            corrected = f"{prefix_part.strip()}: {capped_word}{suffix_stripped[len(first_word):]}"
                            issues.append(Issue(
                                rule_id="HEADING_COLON_EXCEPTION_CAPS",
                                category="Structure",
                                severity="Warning",
                                message=f"In {prefix_part.strip()} headings, the word following the colon must be capitalised: '{clean_head}'.",
                                original=clean_head,
                                corrected=corrected,
                                para_index=h.docx_para_index,
                                global_para_index=h.docx_para_index,
                                rule_explanation=RuleExplanation(
                                    rule_id="HEADING_COLON_EXCEPTION_CAPS",
                                    description="Capitalises the word following the colon in activity, discuss, read, watch and listen headings.",
                                    reason="UniSC §4.15 specifies that in activity, discuss, watch and listen box headings, the word following the colon is given an initial cap."
                                )
                            ))
                    else:
                        # Standard headings: word after colon must be lowercase unless acronym
                        if first_word and first_word[0].isupper() and not first_word.isupper():
                            lowered_word = first_word[0].lower() + first_word[1:]
                            corrected = f"{prefix_part.strip()}: {lowered_word}{suffix_stripped[len(first_word):]}"
                            issues.append(Issue(
                                rule_id="HEADING_COLON_LOWERCASE",
                                category="Structure",
                                severity="Warning",
                                message=f"Use a lowercase first letter after a colon in headings: '{clean_head}'.",
                                original=clean_head,
                                corrected=corrected,
                                para_index=h.docx_para_index,
                                global_para_index=h.docx_para_index,
                                rule_explanation=RuleExplanation(
                                    rule_id="HEADING_COLON_LOWERCASE",
                                    description="Ensures lowercase first letter after colon in standard headings.",
                                    reason="UniSC §4.15 and §6.2 specify that the first word after a colon in a heading should be set in lowercase."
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
                    global_para_index=h.docx_para_index,
                    rule_explanation=RuleExplanation(
                        rule_id="HEADING_LEVEL_JUMP",
                        description="Checks if heading level hierarchy is sequential.",
                        reason="Standard document structure should not skip heading levels."
                    )
                ))
            previous_level = level

        return issues
