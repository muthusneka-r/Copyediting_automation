"""
Precision filter for Wiley findings from the dictionary, LanguageTool and Gemini.

A copy editor loses time on every wrong card, so a suggestion survives only when
it is very likely right. General grammar rules are allowed by name, spelling
guesses are never auto-applied, and AI rewrites are cut into small checked edits.
"""
import difflib
import re
import uuid
from collections import Counter

_KNOWN_TERMS = {
    "situ", "redox", "solvation", "desolvation", "ionically", "feedstock", "feedstocks",
    "radionuclide", "radionuclides", "electrochim", "deionization", "brine", "brines", "agro", "agri",
    "photoelectro", "preprint", "preprints", "desal", "cben",
    # Domain words a general dictionary does not know. Add the book's own terms here.
    "valorize", "valorized", "valorizing", "valorization", "saleable", "diluate", "blowdown", "complexing",
    "complexed", "uncomplexed", "cyano", "mmol", "sparge", "sparged", "sparging", "ozonation", "ozonated",
    "electrowinning", "leachate", "leachates", "catholyte", "anolyte", "permeate", "retentate", "diluent",
}
# Coined scientific compounds are normally closed up in US style; a general dictionary splits them.
_SCIENCE_PREFIXES = ("electro", "photo", "bio", "nano", "hydro", "thermo", "micro", "piezo",
                     "chemo", "sono", "mechano", "galvano", "potentio", "pyro", "de", "non", "multi")
# LanguageTool rules reliable enough to apply as they stand.
_LT_APPLY = ("EN_A_VS_AN", "ETC_PERIOD", "PH_D", "ABOVE_MENTIONED", "ENGLISH_WORD_REPEAT_RULE",
             "EN_WORD_COHERENCY", "EN_COMPOUNDS")
# Real problems whose suggested wording still needs the editor's judgement.
_LT_FLAG = ("AGREEMENT", "SINGULAR_VERB", "PLURAL_VERB", "HE_VERB_AGR", "NON3PRS_VERB")
_BANNED_QUERY = re.compile(
    r"\b(add|provide|include|supply|insert)\b[^.]*\b(reference|citation)s?\b|"
    r"\b(expand|spell out|define)\b|\bspelling\b", re.I)


def _one_edit(a, b):
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    ops = [op for op in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op[0] != "equal"]
    changed = sum(max(i2 - i1, j2 - j1) for _, i1, i2, j1, j2 in ops)
    swapped = len(a) == len(b) and sorted(a) == sorted(b) and changed <= 2
    return changed <= 1 or swapped


_VOWELS = set("aeiouy")


def _typo_shape(word, suggestion):
    """
    A slip of the fingers (swapped, doubled, missing or extra letter, wrong vowel).

    A different consonant or first letter usually means another word, i.e. a
    technical term the dictionary does not know ("sparging" is not "sparring").
    """
    if not _one_edit(word, suggestion) or word[:1] != suggestion[:1]:
        return False
    if len(word) != len(suggestion):
        return True
    differ = [(a, b) for a, b in zip(word, suggestion) if a != b]
    return len(differ) == 2 or all((a in _VOWELS and b in _VOWELS) or {a, b} == {"m", "n"} for a, b in differ)


def _us_variant(word, suggestion):
    """True when the only difference is British -> American spelling."""
    w, s = word.lower(), suggestion.lower()
    return w != s and ((w, s) == ("aluminium", "aluminum") or w.replace("is", "iz") == s or w.replace("our", "or") == s or w.replace("ys", "yz") == s)


def _in_identifier(word, text):
    """Part of a DOI, URL, e-mail address or file name."""
    return any(word in token and re.search(r"@|/|\w\.\w{2,}\.|10\.\d{4}", token) for token in text.split())


def _spelling(res, text, counts):
    """Return the finding to show, or None."""
    word = (res.original or "").strip()
    suggestion = (res.corrected or "").strip()
    low = word.lower()
    if low in _KNOWN_TERMS or _in_identifier(word, text):
        return None
    if _us_variant(word, suggestion):
        res.rule_id, res.category = "LANG_SPELLING", "Spelling"
        res.message = "Use US spelling."
        res.status = "Auto-fixed"
        return res
    if (
        len(word) < 4
        or not word.isascii() or not word.isalpha()      # equation letters, formulae
        or not word.islower()                           # names, acronyms
        or low.startswith(_SCIENCE_PREFIXES)
        or counts[low] > 1                              # used repeatedly: intentional
        or not suggestion.isalpha()                     # "electro oxidation", "N/A"
        or low.rstrip("s") == suggestion.lower().rstrip("s")
        or not _typo_shape(low, suggestion.lower())
    ):
        return None
    res.rule_id, res.category = "LANG_TYPO", "Spelling"
    res.message = f"Check spelling: “{word}” → “{suggestion}”?"
    res.corrected, res.status = "", "Fail"
    return res


def _language_tool(res, text, counts):
    name = res.rule_id[len("LANG_GRAMMAR_"):]
    if "MORFOLOGIK" in name or "HUNSPELL" in name:
        return _spelling(res, text, counts)
    original, corrected = res.original or "", res.corrected or ""
    if original != original.strip() or corrected != corrected.strip() or corrected == "N/A":
        return None
    if any(key in name for key in _LT_APPLY):
        return res
    if any(key in name for key in _LT_FLAG):
        res.message = f"{res.message} (check: “{original}” → “{corrected}”?)"
        res.corrected, res.status = "", "Fail"
        return res
    return None


def _serial_comma_noise(res):
    words = re.findall(r"[a-z]+", (res.original or "").lower())
    return len(words) >= 3 and (words[1].endswith("ly") or words[0] in {"addition", "example", "however", "general"})


def _ai_edits(res):
    """Cut a whole-paragraph AI revision into small, separately reviewable edits."""
    old, new = res.original, res.corrected
    a, b = re.findall(r"\w+|\s+|[^\w\s]", old), re.findall(r"\w+|\s+|[^\w\s]", new)
    ops = [list(op[1:]) for op in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
           if op[0] != "equal"]
    merged = []
    for op in ops:
        if merged and op[0] - merged[-1][1] <= 2:
            merged[-1][1], merged[-1][3] = op[1], op[3]
        else:
            merged.append(op)
    offsets = [0]
    for token in a:
        offsets.append(offsets[-1] + len(token))

    edits = []
    for i1, i2, j1, j2 in merged:
        # Take in a whole neighbouring word on the left so the search text is never empty.
        while i1 > 0 and j1 > 0:
            i1, j1 = i1 - 1, j1 - 1
            if a[i1].isalnum():
                break
        while i1 > 0 and j1 > 0 and not a[i1 - 1].isspace():
            i1, j1 = i1 - 1, j1 - 1
        while i2 < len(a) and j2 < len(b) and not a[i2].isspace():
            i2, j2 = i2 + 1, j2 + 1
        before, after = "".join(a[i1:i2]).strip(), "".join(b[j1:j2]).strip()
        if not before or not after or before == after or len(before) > 200:
            continue
        # Numbers, citations and formulae are the author's data.
        if re.findall(r"\d+|[\[\]=+→⇌]", before) != re.findall(r"\d+|[\[\]=+→⇌]", after):
            continue
        start = offsets[i1] + len("".join(a[i1:i2])) - len("".join(a[i1:i2]).lstrip())
        edit = res.model_copy()
        edit.original, edit.corrected = before, after
        edit.char_start, edit.char_end = start, start + len(before)
        edit.fix_id = str(uuid.uuid4())
        edit.nav_context, edit.nav_offset = "", -1
        edits.append(edit)
    return edits


def _is_variable_article(res, text):
    """"and a is the area": here "a" is a symbol, not an article."""
    return "A_VS_AN" in res.rule_id and re.match(r"\s*(?:is|are|=)\b", text[res.char_end:]) is not None


def refine_results(results, text, counts=None):
    counts = counts or Counter(re.findall(r"[a-z]+", text.lower()))
    kept = []
    spelled = {(r.original or "").lower() for r in results if r.rule_id == "LANG_SPELLING"}
    for res in results:
        if res.rule_id.startswith("LANG_TYPO") and (res.original or "").lower() in spelled:
            continue
        rule = res.rule_id
        if rule == "LANG_GEMINI_AI":
            kept.extend(_ai_edits(res))
            continue
        if rule == "AUTHOR_QUERY":
            query = re.sub(r"^\[[A-Z_]+\]\s*", "", res.message)
            query = re.sub(r"^(?:(?:Author|AU):\s*)+", "", query)
            if _BANNED_QUERY.search(query):
                continue
            res.message = f"AU: {query}"
        elif _is_variable_article(res, text):
            continue
        elif rule.startswith("LANG_GRAMMAR_"):
            res = _language_tool(res, text, counts)
        elif rule.startswith("LANG_TYPO"):
            res = _spelling(res, text, counts)
        elif rule == "LANG_SPELLING" and (res.original or "").lower() == "analyses":
            continue          # also the US plural of "analysis"
        elif rule == "SERIAL_COMMA" and _serial_comma_noise(res):
            continue
        if res is not None:
            kept.append(res)
    return kept
