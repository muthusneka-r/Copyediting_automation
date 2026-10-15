import string


class QueryGenerator:
    """
    Standard Author Query generator following the SAGE Style Guide (pp. 42-46)
    and the JSD reference article VIS1454743_editedQC.
    """

    def __init__(self):
        self.templates = {
            # ── General Opening Query (Style Guide p. 42, Reference Article Comment 1) ──
            "general_check": (
                "Author: Please read your article carefully to check that our changes have not "
                "altered your intended meaning. Edits have been made throughout for the reasons of "
                "clarity, readability, grammar, and consistency."
            ),

            # ── Front Matter Queries (Style Guide p. 42) ──
            "missing_affiliations": "Author: Please provide the affiliation(s) of the author(s) {author_name}.",
            "amendments_affiliations": "Author: Please check and confirm whether affiliation '{affiliation}' has been correctly amended.",
            "missing_email": "Author: Please provide the e-mail address of the author to whom any correspondence should be addressed.",
            "missing_keywords": "Author: Please provide between {min} and {max} keywords specific to your article.",
            "too_many_keywords": "Author: As per our journal style, keywords should not be more than {max}. Kindly therefore allow us to remove {count} keywords from the provided list of keywords.",
            "missing_jel": "Author: Please provide the JEL codes relevant to your paper.",
            "missing_abstract": "Author: Please provide an abstract of about {target_words} words specific to your article.",
            "title_unexpanded_acronym": "Author: As per journal style, abbreviations and acronyms in the title ('{acronym}') should be expanded unless already defined in the abstract. Please clarify or provide the full expansion.",

            # ── Text & Language Queries (Style Guide p. 43, Reference Article Comments 6 & 8) ──
            "unclear_sentence": "Author: The sense of the sentence '{text}' seems to be unclear. Please, therefore, consider rephrasing it for better clarity.",
            "sentence_edits_confirm": "Author: Please check whether the edits made in the sentence '{text}' retain your intended sense.",
            "unclear_phrase": "Author: Please confirm whether you mean '{suggestion}' instead of '{original}'.",
            "transferred_sentence": "Author: To maintain coherency, we have replaced this sentence/these sentences here. Please confirm whether our change is acceptable or you intend to retain the original.",
            "incomplete_sentence": "Author: The sentence '{text}' appears to be incomplete. Please check and provide the missing text or clarify your intended meaning.",
            "discrepancy": "Author: There appears to be a discrepancy in '{text}'. Please check and clarify.",
            "ambiguous_reference": "Author: In the sentence '{text}', please clarify what '{referent}' refers to.",

            # ── Terminology & Style (Style Guide p. 44, Reference Article Comment 9) ──
            "sensitive_terminology_world_bank": (
                "Author: Terms such as 'developing countries', 'developmental economies' and 'developed countries' "
                "are widely regarded as problematic/debatable in mainstream writing, never mind academia. "
                "As per the recent guidelines of the World Bank, they should be described as "
                "'lower-middle income countries', 'upper-middle income countries' and 'high-income countries', "
                "respectively. Please confirm whether the change should be reflected in your project."
            ),
            "missing_block_quote_source": (
                "Author: Please provide the source of the block quote '{text}' with complete bibliographic information "
                "(article/chapter title, journal/book title, issue/volume number, page numbers, publisher's information, "
                "whichever is applicable)."
            ),

            # ── Floats / Display Elements (Style Guide pp. 44-45, Reference Article Comment 7) ──
            "display_text_cue": (
                "Author: Please provide text cue for {element_type} {element_id}: Every display figure or table "
                "needs to have a corresponding citation in the text. Please suggest where you would like to mention it in the text."
            ),
            "missing_source": "Author: Please provide source information for Tables {table_nos}/Figures {figure_nos} or confirm if the tables/figures are your own.",
            "missing_figure_table_source": "Author: Please provide source information for Tables {table_nos}/Figures {figure_nos} or confirm if the tables/figures are your own.",

            # ── References & Citations (Style Guide pp. 45-46, Reference Article Comments 2-5, 10-17) ──
            "author_name_update_citation": (
                "Author: As per the reference list, we have updated authors' names in the following reference citations. "
                "Please confirm whether our updates are correct: {details}"
            ),
            "year_update_citation": (
                "Author: As per the reference list, we have updated the year of publication in the following reference citations. "
                "Please confirm whether our updates are correct: {details}"
            ),
            "citation_not_in_reference_list": (
                "Author: The following citations are not present in the reference list. Please include the same in the list "
                "with complete bibliographic details (article/chapter title, journal/book title, issue/volume number, page numbers, "
                "publisher's information, whichever is applicable) or else allow us to delete them from the text: {citations}"
            ),
            "uncited_reference_in_list": (
                "Author: The following references are not cited in the text. Please cite the same in the text as appropriate "
                "or else allow us to delete them from the list: {references}"
            ),
            "heading_hierarchy_check": "Author: Please check whether the hierarchy of section headings (Level A, Level B and Level C) is correct as set.",
            "missing_volume": "Author: Please provide the volume number in the following references: {references}",
            "missing_publisher": "Author: Please provide the publisher in reference '{reference}'.",
            "missing_page_range": "Author: Please provide the page range for reference '{reference}'.",
            "page_range_check": "Author: Please check whether the page range in reference '{reference}' is correct as set.",
            "added_missing_publication_details": (
                "Author: We have added the missing publication details in the following references. "
                "Please check and confirm whether they are correct: {references}"
            ),
            "reference_check_as_set": "Author: Please check whether the following references are correct as set: {references}",
            "duplicate_author_year_disambiguation": (
                "Author: There are two references with the same author \"{author}\" and year \"{year}\". "
                "To avoid confusion, we have marked them as \"{year}a\" and \"{year}b\" in the reference list. "
                "But in the in-text citations, we cannot decide which citation belongs to which reference. "
                "So please check and label the citations as \"{year}a\" and \"{year}b\" to avoid confusion."
            ),
        }

    def generate_query(self, template_id: str, **kwargs) -> str:
        template = self.templates.get(template_id)
        if not template:
            return "Author: Please clarify the following point."

        # Provide sensible defaults for standard optional parameters
        defaults = {
            "min": 4,
            "max": 8,
            "target_words": 100,
            "count": 0,
            "author_name": "the author(s)",
            "affiliation": "",
            "text": "",
            "suggestion": "",
            "original": "",
            "referent": "this",
            "element_type": "Figures/Tables",
            "element_id": "",
            "table_nos": "",
            "figure_nos": "",
            "details": "",
            "citations": "",
            "references": "",
            "reference": "",
            "author": "",
            "year": "",
        }
        merged = {**defaults, **kwargs}

        class _SafeDict(dict):
            def __missing__(self, key):
                return f"{{{key}}}"

        return string.Formatter().vformat(template, (), _SafeDict(**merged))

