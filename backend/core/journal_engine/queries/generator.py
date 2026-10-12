class QueryGenerator:
    def __init__(self):
        self.templates = {
            "missing_affiliations": "Author: Please provide the affiliation(s) of the author(s) {author_name}.",
            "amendments_affiliations": "Author: Please check and confirm whether affiliation '{affiliation}' has been correctly amended.",
            "missing_email": "Author: Please provide the e-mail address of the author to whom any correspondence should be addressed.",
            "missing_keywords": "Author: Please provide between 4 and 8 keywords specific to your article.",
            "too_many_keywords": "Author: As per our journal style, keywords should not be more than 8. Kindly therefore allow us to remove {count} keywords from the provided list of keywords.",
            "missing_jel": "Author: Please provide the JEL codes relevant to your paper.",
            "unclear_sentence": "Author: The sense of the sentence '{text}' seems to be unclear. Please, therefore, consider rephrasing it for better clarity.",
            "missing_source": "Author: Please provide source information for Tables {table_nos}/Figures {figure_nos} or confirm if the tables/figures are your own."
        }

    def generate_query(self, template_id: str, **kwargs) -> str:
        template = self.templates.get(template_id)
        if not template:
            return "Author: Please clarify the following point."
        return template.format(**kwargs)
