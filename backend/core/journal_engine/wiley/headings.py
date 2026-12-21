"""
What the heading rule needs to know about the whole document.

* which paragraphs carry a Word heading style (sent by the add-in), and
* how the document itself spells words with unusual capitals (pH, CO2, NiFe),
  so that a heading typed in capitals can be given those spellings back.
"""
import re
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar

_context = ContextVar("wiley_headings", default=(frozenset(), {}))
_TEXT = ContextVar("wiley_document_text", default="")
_TOKEN = re.compile(r"[^\W_]+")


def document_terms(text: str) -> dict:
    """{"ph": "pH"}: words usually written with a capital after the first letter."""
    forms = {}
    for line in (text or "").split("\n"):
        letters = [c for c in line if c.isalpha()]
        if letters and all(c.isupper() for c in letters):
            continue  # a line in capitals says nothing about spelling
        for word in _TOKEN.findall(line):
            forms.setdefault(word.lower(), Counter())[word] += 1
    terms = {}
    for key, seen in forms.items():
        best = seen.most_common(1)[0][0]
        if any(c.isupper() for c in best[1:]) or (best[:1].islower() and any(c.isupper() for c in best)):
            terms[key] = best
    return terms


@contextmanager
def heading_context(headings=(), text=""):
    token = _context.set((frozenset(h.strip() for h in headings if isinstance(h, str)), document_terms(text)))
    text_token = _TEXT.set(text or "")
    try:
        yield
    finally:
        _context.reset(token)
        _TEXT.reset(text_token)


def is_styled_heading(text: str) -> bool:
    return text.strip() in _context.get()[0]


def term(word: str):
    return _context.get()[1].get(word.lower())


def document_text() -> str:
    return _TEXT.get()
