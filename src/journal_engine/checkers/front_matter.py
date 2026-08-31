from typing import List, Dict, Any
from journal_engine.core.models import Checker, Issue, RuleExplanation
from journal_engine.core.registry import CheckerRegistry
from journal_engine.dom import DocumentDOM
from journal_engine.metadata.validator import MetadataValidator


@CheckerRegistry.register("front_matter")
class FrontMatterChecker(Checker):
    def check(self, dom: DocumentDOM, profile: Dict[str, Any]) -> List[Issue]:
        issues = []
        validator = MetadataValidator()

        # Update abstract word limits based on profile if available
        min_words = profile.get("abstract_min_words", 150)
        max_words = profile.get("abstract_max_words", 250)

        # Validate Title
        if dom.front_matter.title:
            corrected_title, title_errors = validator.validate_title(dom.front_matter.title)
            title_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text == dom.front_matter.title), -1)
            for err in title_errors:
                issues.append(Issue(
                    rule_id="TITLE_FORMAT",
                    category="Metadata",
                    severity="Warning",
                    message=err,
                    original=dom.front_matter.title,
                    corrected=corrected_title,
                    para_index=title_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="TITLE_FORMAT",
                        description="Checks if title complies with SAGE title casing and formatting guidelines.",
                        reason="Titles must be left-aligned, title case, bold, with no end period."
                    )
                ))

        # Validate Authors
        if dom.front_matter.authors:
            corrected_authors, author_errors = validator.validate_authors(dom.front_matter.authors)
            author_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text == dom.front_matter.authors[0]), -1)
            for err in author_errors:
                issues.append(Issue(
                    rule_id="AUTHOR_FORMAT",
                    category="Metadata",
                    severity="Warning",
                    message=err,
                    para_index=author_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="AUTHOR_FORMAT",
                        description="Checks author name formatting (e.g. salutation removal).",
                        reason="Designators like Dr, Mr, and Professor are not permitted."
                    )
                ))

        # Validate Affiliations
        if dom.front_matter.affiliations:
            corrected_aff, aff_errors = validator.validate_affiliations(dom.front_matter.affiliations)
            aff_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text == dom.front_matter.affiliations[0]), -1)
            for err in aff_errors:
                issues.append(Issue(
                    rule_id="AFFILIATION_FORMAT",
                    category="Metadata",
                    severity="Warning",
                    message=err,
                    para_index=aff_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="AFFILIATION_FORMAT",
                        description="Checks formatting and details in author affiliations.",
                        reason="Address elements like street, road, fax, and phone numbers must be removed."
                    )
                ))
        else:
            issues.append(Issue(
                rule_id="MISSING_AFFILIATION",
                category="Metadata",
                severity="Error",
                message="Author affiliation details are missing.",
                rule_explanation=RuleExplanation(
                    rule_id="MISSING_AFFILIATION",
                    description="Validates presence of author affiliations.",
                    reason="Publisher requires author affiliations to be listed."
                )
            ))

        # Validate Abstract
        if dom.front_matter.abstract:
            word_count = len(dom.front_matter.abstract.split())
            if word_count < min_words or word_count > max_words:
                abs_idx = next((i for i, p in enumerate(dom.raw_paragraphs) if p.text == dom.front_matter.abstract), -1)
                issues.append(Issue(
                    rule_id="ABSTRACT_WORD_COUNT",
                    category="Metadata",
                    severity="Warning",
                    message=f"Abstract word count ({word_count}) is outside the recommended range ({min_words}-{max_words}).",
                    original=f"Abstract: {word_count} words",
                    para_index=abs_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="ABSTRACT_WORD_COUNT",
                        description="Validates length of abstract.",
                        reason=f"Word limit for abstract is recommended to be {min_words} to {max_words} words."
                    )
                ))
        else:
            issues.append(Issue(
                rule_id="MISSING_ABSTRACT",
                category="Metadata",
                severity="Error",
                message="Abstract is missing from the manuscript.",
                rule_explanation=RuleExplanation(
                    rule_id="MISSING_ABSTRACT",
                    description="Checks if an abstract is provided.",
                    reason="Research and Original articles must include a abstract."
                )
            ))

        # Validate Keywords
        if dom.front_matter.keywords:
            kw_count = len(dom.front_matter.keywords)
            if kw_count < 4 or kw_count > 8:
                kw_idx = -1
                for idx, p in enumerate(dom.raw_paragraphs):
                    if any(k.lower() in p.text.lower() for k in dom.front_matter.keywords):
                        kw_idx = idx
                        break
                issues.append(Issue(
                    rule_id="KEYWORD_COUNT",
                    category="Metadata",
                    severity="Warning",
                    message=f"Keyword count ({kw_count}) is outside recommended range (4-8 keywords).",
                    original=f"Keywords: {kw_count}",
                    para_index=kw_idx,
                    rule_explanation=RuleExplanation(
                        rule_id="KEYWORD_COUNT",
                        description="Validates the number of keywords.",
                        reason="Journals require 4 to 8 keywords to aid indexing."
                    )
                ))
        else:
            issues.append(Issue(
                rule_id="MISSING_KEYWORDS",
                category="Metadata",
                severity="Error",
                message="Keywords are missing from the manuscript.",
                rule_explanation=RuleExplanation(
                    rule_id="MISSING_KEYWORDS",
                    description="Checks if keywords are present.",
                    reason="Manuscripts must provide keywords for searchability."
                )
            ))

        return issues
