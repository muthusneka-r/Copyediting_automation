"""Appended to the semantic-review prompt for the Wiley profile."""

WILEY_OVERRIDE = """

WILEY (ACT v6.9.1) OVERRIDES — these replace any conflicting instruction above, including the JSD/SAGE ones:
- US spelling (Merriam-Webster), serial comma, double quotation marks, Vancouver references.
- Author queries begin with "AU: " (not "Author: ").
- Fix errors directly, including spelling and faulty parallel structure. Do not query what you can fix.
- Do NOT raise a query that asks the author to add a reference, to expand an abbreviation, to confirm a
  spelling or a place name, or to rewrite how a section opens (for example "This approach ...").
- If a sentence needs rewording and the meaning is clear, give the reworded text in "revised_text",
  and also raise one author query: "AU: Sentence reworded for clarity. Please confirm the meaning is retained."
- Never change chemical formulae, symbols, units, equations or citation numbers.
"""
