import re
from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM


@CheckerRegistry.register("formatting")
class FormattingChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        is_jsd_si = profile.get("publisher") in ("Sage India", "JSD Journal")

        # Formatting rules are only enforced for JSD/SI styles; UniSC remains conservative
        if not is_jsd_si:
            return issues

        for idx, p in enumerate(dom.raw_paragraphs):
            # Resolve index: if docx_para_index is missing (like in table cells), fallback to loop index
            p_idx = p.docx_para_index if p.docx_para_index is not None else idx

            if not p.source.startswith("table:"):
                # ── Math and Chemical Formula Checks in Body Paragraphs ──
                
                # Math variable italics check (e.g. x = 5, p < 0.05)
                matches_math = re.finditer(r'\b([a-zA-Z])\s*([=<>+\-*/])\s*([0-9.]+)', p.text)
                for m in matches_math:
                    var_char = m.group(1)
                    var_start_offset = m.start(1)
                    run_offset = 0
                    for r in p.runs:
                        if run_offset <= var_start_offset < run_offset + len(r.text):
                            if not r.is_italic:
                                issues.append(Issue(
                                    rule_id="SI_MATH_VARIABLE_ITALIC",
                                    category="Typography",
                                    severity="Warning",
                                    message=f"Variable '{var_char}' in mathematical context should be italicized.",
                                    original=m.group(0),
                                    para_index=p_idx,
                                    rule_explanation=RuleExplanation(
                                        rule_id="SI_MATH_VARIABLE_ITALIC",
                                        description="Ensures mathematical variables are italicized.",
                                        reason="Style guidelines mandate that mathematical variables are italicized."
                                    )
                                ))
                            break
                        run_offset += len(r.text)

                # Numerals and operators roman check
                for m in re.finditer(r'([=<>+\-*/])|([0-9.]+)', p.text):
                    op_or_num = m.group(0)
                    start_offset = m.start()
                    run_offset = 0
                    for r in p.runs:
                        if run_offset <= start_offset < run_offset + len(r.text):
                            if r.is_italic:
                                issues.append(Issue(
                                    rule_id="SI_MATH_ROMAN_NUMERAL_OPERATOR",
                                    category="Typography",
                                    severity="Warning",
                                    message=f"Numerals/operators '{op_or_num}' should be roman (not italic).",
                                    original=m.group(0),
                                    para_index=p_idx,
                                    rule_explanation=RuleExplanation(
                                        rule_id="SI_MATH_ROMAN_NUMERAL_OPERATOR",
                                        description="Ensures mathematical operators and numerals are roman.",
                                        reason="Style guidelines mandate that numerals and operators remain in roman font."
                                    )
                                ))
                            break
                        run_offset += len(r.text)

                # Chemical formulae roman check (e.g. H2O, CO2, NaCl)
                matches_chem = re.finditer(r'\b([A-Z][a-z]?\d+([A-Z][a-z]?\d*)*)\b', p.text)
                for m in matches_chem:
                    chem_formula = m.group(1)
                    start_offset = m.start()
                    run_offset = 0
                    for r in p.runs:
                        if run_offset <= start_offset < run_offset + len(r.text):
                            if r.is_italic:
                                issues.append(Issue(
                                    rule_id="SI_CHEM_FORMULA_ROMAN",
                                    category="Typography",
                                    severity="Warning",
                                    message=f"Chemical formula '{chem_formula}' should be roman (not italic).",
                                    original=m.group(0),
                                    para_index=p_idx,
                                    rule_explanation=RuleExplanation(
                                        rule_id="SI_CHEM_FORMULA_ROMAN",
                                        description="Ensures chemical formulae are roman.",
                                        reason="Style guidelines mandate that chemical formulae remain in roman font."
                                    )
                                ))
                            break
                        run_offset += len(r.text)
            else:
                # ── Table Formatting Checks ──
                m = re.match(r"table:(\d+):r(\d+)c(\d+)", p.source)
                if m:
                    row_idx = int(m.group(2))
                    
                    if row_idx == 0:
                        # Table header row (row 0)
                        
                        # 1. Title Case Check
                        is_title = True
                        words = p.text.split()
                        minor_words = {"and", "of", "in", "the", "a", "to", "for", "by", "with", "on", "at"}
                        for idx_w, w in enumerate(words):
                            clean_w = re.sub(r'^\W+|\W+$', '', w)
                            if clean_w and clean_w.lower() not in minor_words:
                                if clean_w[0].isalpha() and not clean_w[0].isupper():
                                    is_title = False
                                    break
                        if not is_title:
                            issues.append(Issue(
                                rule_id="SI_TABLE_HEADER_CASE",
                                category="Structure",
                                severity="Warning",
                                message=f"Table header cell '{p.text}' should be in Title Case.",
                                original=p.text,
                                para_index=p_idx,
                                rule_explanation=RuleExplanation(
                                    rule_id="SI_TABLE_HEADER_CASE",
                                    description="Checks if table headers are in Title Case.",
                                    reason="Table headers must be formatted in Title Case according to SI style guidelines."
                                )
                            ))

                        # 2. Formatting Check -> raise AUTHOR QUERY for unexplained bold/italic
                        has_bold = any(r.is_bold for r in p.runs)
                        has_italic = any(r.is_italic for r in p.runs)
                        if has_bold or has_italic:
                            issues.append(Issue(
                                rule_id="AUTHOR_QUERY",
                                category="Author Query",
                                severity="Info",
                                message=f"Unexplained bold/italic/underline formatting in table header cell '{p.text}'. Please confirm if this is intentional.",
                                original=p.text,
                                para_index=p_idx,
                                rule_explanation=RuleExplanation(
                                    rule_id="AUTHOR_QUERY",
                                    description="Queries author about unexplained formatting in table headers.",
                                    reason="Table headers should normally be normal/roman."
                                )
                            ))
                    else:
                        # Table body rows (row > 0)
                        
                        # 1. Sentence Case Check
                        clean_text = p.text.strip()
                        if clean_text:
                            first_letter_match = re.search(r'[a-zA-Z]', clean_text)
                            if first_letter_match:
                                first_letter = first_letter_match.group(0)
                                if not first_letter.isupper():
                                    issues.append(Issue(
                                        rule_id="SI_TABLE_BODY_CASE",
                                        category="Structure",
                                        severity="Warning",
                                        message=f"Table body cell '{p.text}' should be in Sentence case.",
                                        original=p.text,
                                        para_index=p_idx,
                                        rule_explanation=RuleExplanation(
                                            rule_id="SI_TABLE_BODY_CASE",
                                            description="Checks if table body text is in Sentence case.",
                                            reason="Table body cells must be formatted in Sentence case according to SI style guidelines."
                                        )
                                    ))

                        # 2. Formatting Check -> raise AUTHOR QUERY for unexplained bold/italic
                        has_bold = any(r.is_bold for r in p.runs)
                        has_italic = any(r.is_italic for r in p.runs)
                        if has_bold or has_italic:
                            issues.append(Issue(
                                rule_id="AUTHOR_QUERY",
                                category="Author Query",
                                severity="Info",
                                message=f"Unexplained bold/italic/underline formatting in table body cell '{p.text}'. Please confirm if this is intentional.",
                                original=p.text,
                                para_index=p_idx,
                                rule_explanation=RuleExplanation(
                                    rule_id="AUTHOR_QUERY",
                                    description="Queries author about unexplained formatting in table body cells.",
                                    reason="Table body cells should normally be normal/roman."
                                )
                            ))

        return issues
