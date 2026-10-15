import re
import logging
from typing import List, Dict, Any, Optional
from journal_engine.dom import DocumentDOM, Paragraph, Run
from journal_engine.core.models import Issue
from journal_engine.language.engine import replace_text_in_paragraph_runs

logger = logging.getLogger(__name__)


class DocumentTransformer:
    """
    Applies validated editorial and tagging transformations to DocumentDOM runs
    in-place, strictly preserving fonts, formatting, styles, equations, and tables.
    """

    @staticmethod
    def apply_editorial_transformations(
        dom: DocumentDOM,
        issues: List[Issue],
        profile: Dict[str, Any],
        accepted_issue_ids: Optional[set] = None
    ) -> List[Dict[str, Any]]:
        """
        Applies auto-fixable transformations from validated issues:
        - Author names -> ALL CAPS
        - Headings Level A -> ALL CAPS
        - Headings Level B/C -> Title Case
        - Single quotes throughout
        - Numbers 1-9 spelled out (where auto-fix is safe)
        - JSD Semantic Tags (<AType>, <AT>, <Auth>, <Affl>, <Corresp>, <Abs>, <Level A>, etc.)
        - References APA 7 ampersands (' and ' -> ' & ')
        """
        applied_log = []

        # Sort issues to apply structural/tagging and text replacements safely
        for issue in issues:
            if accepted_issue_ids is not None and issue.issue_id not in accepted_issue_ids:
                continue
            if not issue.corrected or issue.corrected == issue.original:
                continue
            if issue.para_index is None or issue.para_index < 0 or issue.para_index >= len(dom.raw_paragraphs):
                continue

            para = dom.raw_paragraphs[issue.para_index]
            orig = issue.original
            corr = issue.corrected

            # 1. Heading casing or level transformations
            if issue.rule_id in ("HEADING_LEVEL_A_CAPS", "HEADING_LEVEL_BC_CASE"):
                if orig in para.text:
                    replace_text_in_paragraph_runs(para, orig, corr)
                    applied_log.append({
                        "rule_id": issue.rule_id,
                        "para_index": issue.para_index,
                        "original": orig,
                        "corrected": corr,
                        "action": "Heading casing normalized"
                    })
                continue

            # 2. Author casing transformation
            if issue.rule_id in ("AUTHOR_CASE_UPPER", "JSD_AUTHOR_CAPS"):
                if orig in para.text:
                    replace_text_in_paragraph_runs(para, orig, corr)
                    applied_log.append({
                        "rule_id": issue.rule_id,
                        "para_index": issue.para_index,
                        "original": orig,
                        "corrected": corr,
                        "action": "Author name casing normalized to ALL CAPS"
                    })
                continue

            # 3. Reference APA 7 ampersand
            # Replace ' and ' with ' & ' ONLY within the pre-year author segment.
            # A naive global replace would also corrupt prose in the same paragraph
            # (e.g. "clarity and applicability" in a body sentence that was
            # mis-assigned an APA7_AMPERSAND issue via para_index).
            if issue.rule_id == "APA7_AMPERSAND":
                text = para.text
                # Locate the publication year marker — authors appear before it
                year_m = re.search(
                    r'\((19\d{2}|20\d{2}|n\.d\.|in\s+press)\)', text
                )
                if year_m:
                    author_segment = text[:year_m.start()]
                    if " and " in author_segment:
                        # Build the corrected author segment
                        new_author_segment = author_segment.replace(" and ", " & ")
                        # Replace only the author segment in the paragraph runs,
                        # leaving text after the year marker untouched.
                        replace_text_in_paragraph_runs(
                            para, author_segment, new_author_segment
                        )
                        applied_log.append({
                            "rule_id": issue.rule_id,
                            "para_index": issue.para_index,
                            "original": author_segment,
                            "corrected": new_author_segment,
                            "action": "Converted 'and' to '&' in reference author list (pre-year segment only)"
                        })
                continue

            # 4. Single quotes, number conversions, and accepted language/AI fixes
            if issue.rule_id in ("SINGLE_QUOTES", "NUMBER_SPELLING_1_9", "LANG_GEMINI_AI"):
                if orig in para.text:
                    replace_text_in_paragraph_runs(para, orig, corr)
                    applied_log.append({
                        "rule_id": issue.rule_id,
                        "para_index": issue.para_index,
                        "original": orig,
                        "corrected": corr,
                        "action": f"Applied {issue.rule_id}"
                    })
                continue

            # 5. JSD Tagging Generation
            if issue.rule_id.startswith("TAG_") or issue.rule_id == "JSD_ARTICLE_STRUCTURE_TAGGING_001":
                # Structural prefix/suffix tags:
                # e.g. <AType>, <AT>, <Auth>, <Affl>, <Corresp>, <Abs>...</Abs>, <ES>...</ES>, <Epigraph>, <Level A>, <Ref>, <Ack>, <BQ>...</BQ>
                tag_match = re.match(r'^(<[A-Za-z0-9\s]+>)', corr)
                if tag_match:
                    tag_prefix = tag_match.group(1)
                    if not para.text.startswith(tag_prefix):
                        # Prepend tag to the first text run so formatting is preserved
                        if para.runs:
                            # Prepend to the first real text run
                            target_run = next((r for r in para.runs if r.text.strip()), para.runs[0])
                            target_run.text = f"{tag_prefix}{target_run.text}"
                        else:
                            para.runs.append(Run(text=f"{tag_prefix}{para.text}"))
                        para.text = "".join(r.text for r in para.runs)

                    # Check for closing tag (e.g. </Abs>, </BQ>, </ES>, or <Epigraph>)
                    end_tag_match = re.search(r'(</[A-Za-z0-9\s]+>)$', corr)
                    if end_tag_match:
                        end_tag = end_tag_match.group(1)
                        if not para.text.endswith(end_tag):
                            target_run = next((r for r in reversed(para.runs) if r.text.strip()), para.runs[-1])
                            target_run.text = f"{target_run.text}{end_tag}"
                            para.text = "".join(r.text for r in para.runs)
                    elif corr.endswith("<Epigraph>") and corr.count("<Epigraph>") >= 2:
                        end_tag = "<Epigraph>"
                        if not para.text.endswith(end_tag) or para.text == tag_prefix:
                            target_run = next((r for r in reversed(para.runs) if r.text.strip()), para.runs[-1])
                            target_run.text = f"{target_run.text}{end_tag}"
                            para.text = "".join(r.text for r in para.runs)

                    # Deduplicate nested or repeated tags if present
                    if tag_prefix == "<BQ>":
                        while "<BQ><BQ>" in para.text:
                            replace_text_in_paragraph_runs(para, "<BQ><BQ>", "<BQ>")
                        while "</BQ></BQ>" in para.text:
                            replace_text_in_paragraph_runs(para, "</BQ></BQ>", "</BQ>")

                    applied_log.append({
                        "rule_id": issue.rule_id,
                        "para_index": issue.para_index,
                        "original": orig,
                        "corrected": para.text,
                        "action": f"Generated JSD Tag: {tag_prefix}"
                    })
                continue

        return applied_log

    @staticmethod
    def apply_block_quote_tagging_and_formatting(
        dom: DocumentDOM,
        profile: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """
        Converts quotations >= 45 words into structural block quotes with <BQ>...</BQ> tags.
        """
        applied = []
        threshold = profile.get("block_quote_threshold_words", 45)

        for idx, p in enumerate(dom.raw_paragraphs):
            text = p.text.strip()
            if "<BQ>" in text or "</BQ>" in text:
                continue
            # Match quotes in paragraph (straight or curly)
            for m in re.finditer(r'(?:["“]([^"”]+)["”]|[\'‘]([^\'’]+)[\'’])', text):
                quote_text = m.group(1) or m.group(2)
                if quote_text and len(quote_text.split()) >= threshold:
                    # Enclose in <BQ>...</BQ>
                    tagged_bq = f"<BQ>{quote_text}</BQ>"
                    replace_text_in_paragraph_runs(para=p, original=m.group(0), corrected=tagged_bq)
                    applied.append({
                        "rule_id": "BLOCK_QUOTE_TAGGED",
                        "para_index": idx,
                        "word_count": len(quote_text.split()),
                        "action": "Generated <BQ>...</BQ> block quote"
                    })

        return applied
    
    # Class alias for convenient invocation
    apply_transformations = apply_editorial_transformations
