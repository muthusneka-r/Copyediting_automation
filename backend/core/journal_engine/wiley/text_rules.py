"""
Wiley (ACT v6.9.1) text rules.

Registered as RuleEngine custom handlers for configs/wiley.json only.

Contract with the Word add-in: `original` and `corrected` must start and end with
a non-space character (the add-in trims `original` before searching) and
`corrected` must never be empty, so every match is anchored on neighbouring text.
"""
import re

from journal_engine.rules.engine import RuleResult
from journal_engine.wiley import headings

THIN = " "
SP = r"[   ]"

# Units that may be typed closed up to the number ("20kWh").
_UNITS = (
    r"(?:kWh|MWh|Wh|kW|mW|MW|W|mV|kV|V|mA|µA|μA|nm|µm|μm|mm|cm|km|m|mg|kg|µg|μg|g|"
    r"mL|ml|µL|μL|L|mM|µM|μM|nM|M|mmol|mol|°C|K|kHz|MHz|GHz|Hz|kPa|MPa|GPa|Pa|kJ|J|min|h)"
)
_ELEMENT_WORDS = r"(?:Institute|University|Laboratory|Academy|Department|Division|College|School)"

_MINOR = {
    "a", "an", "and", "as", "at", "but", "by", "for", "from", "in", "into", "nor",
    "of", "on", "or", "per", "the", "to", "via", "vs.", "with",
}


def looks_like_reference(text: str) -> bool:
    """A numbered/author-initial reference entry: numbers in it must not be restyled."""
    return bool(
        re.match(r"^\s*(?:\[?\d{1,3}\]?[.\s]\s*)?(?:[A-ZÀ-ÞĀ-Ž]\.[\s-]?){1,4}\s?[A-ZÀ-ÞĀ-Ž][\w'’-]+,", text)
        # two authors: "1 W. Jin and Y. Zhang, ..."
        or re.match(r"^\s*(?:\[?\d{1,3}\]?[.\s]\s*)?(?:[A-ZÀ-ÞĀ-Ž]\.[\s-]?){1,4}\s?[A-ZÀ-ÞĀ-Ž][\w'’-]+ (?:and|&) [A-Z]\.", text)
        or re.search(r"https?://(?:dx\.)?doi\.org/|\b(?:doi|DOI):\s*10\.", text)
    )


def _result(rule, start, end, original, corrected, message=None):
    return RuleResult(
        rule_id=rule.rule_id,
        status="Auto-fixed" if rule.auto_fix and corrected else "Fail",
        message=message or rule.description,
        original=original,
        corrected=corrected,
        category=rule.category,
        severity=rule.severity,
        char_start=start,
        char_end=end,
    )


def _protected(start, end, spans):
    return any(ps <= start and end <= pe for ps, pe in spans)


def _sub_handler(pattern, fix, *, skip_refs=False, when=None, use_protected=True):
    """Build a handler from a regex and a function(match) -> corrected string."""
    compiled = re.compile(pattern)

    def handler(text, rule, protected_spans=None):
        if (skip_refs and looks_like_reference(text)) or (when and not when(text)):
            return []
        out = []
        for m in compiled.finditer(text):
            if use_protected and _protected(m.start(), m.end(), protected_spans or []):
                continue
            new = fix(m)
            if new is None or new == m.group(0):
                continue
            out.append(_result(rule, m.start(), m.end(), m.group(0), new))
        return out

    return handler


def _query_handler(pattern, question, *, when=None):
    """Flag-only handler: raises an 'AU:' query and never edits the text."""
    compiled = re.compile(pattern)

    def handler(text, rule, protected_spans=None):
        if when and not when(text):
            return []
        return [
            _result(rule, m.start(), m.end(), m.group(0), "",
                    "AU: " + question.format(match=m.group(0)))
            for m in compiled.finditer(text)
        ]

    return handler


def _unit_space(m):
    return f"{m.group(1)}{THIN}{m.group(3)}"


def _thousands(m):
    digits = m.group(0).replace(",", "")
    if len(digits) <= 4:
        return digits
    groups = []
    while digits:
        groups.insert(0, digits[-3:])
        digits = digits[:-3]
    return THIN.join(groups)


def _citation(m):
    body = re.sub(r"\s+", "", m.group(1)).replace("-", "–")
    return f"[{body}]"


def _doi(m):
    doi = m.group(1)
    tail = ""
    while doi and doi[-1] in ".,;)":
        tail = doi[-1] + tail
        doi = doi[:-1]
    return f"https://doi.org/{doi}{tail}" if doi else None


def _nonprefix(m):
    return f"{m.group(1)}on{m.group(2)}"


_FOLD = dict(zip("23456789", "two three four five six seven eight nine".split()))
_ORDINALS = ("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth "
             "fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth twenty-first").split()
_STATES = (
    "Andhra Pradesh|Arunachal Pradesh|Assam|Bihar|Chhattisgarh|Goa|Gujarat|Haryana|Himachal Pradesh|"
    "Jharkhand|Karnataka|Kerala|Madhya Pradesh|Maharashtra|Manipur|Meghalaya|Mizoram|Nagaland|Odisha|Punjab|"
    "Rajasthan|Sikkim|Tamil Nadu|Tamilnadu|Telangana|Tripura|Uttar Pradesh|Uttarakhand|West Bengal|"
    "Anhui|Fujian|Gansu|Guangdong|Guizhou|Hainan|Hebei|Heilongjiang|Henan|Hubei|Hunan|Jiangsu|Jiangxi|Jilin|"
    "Liaoning|Qinghai|Shaanxi|Shandong|Shanxi|Sichuan|Yunnan|Zhejiang"
)
# Second halves that are ordinary words, so the capital after the hyphen can safely go.
_HYPHEN_TAILS = {"like", "based", "free", "type", "assisted", "induced", "driven", "doped", "derived", "rich",
                 "deposition", "oxidation", "reduction", "chemical", "catalysis", "catalyst", "dependent"}
_INTRO = {"in", "for", "after", "at", "with", "on", "during", "when", "under", "by", "from", "as", "upon",
          "although", "while", "if", "thus", "here", "however", "therefore", "moreover", "addition"}
_SYMBOL = r"(?:[A-Z][a-z]?(?:[0-9₀-₉]*[²³⁴]?[⁺+⁻])?)"


def _serial_comma(text, rule, protected_spans=None):
    """Add the comma only where the list is unmistakable; otherwise ask the editor to look."""
    if looks_like_reference(text):
        return []
    out, done = [], []

    def add(m, sure):
        if any(a < m.end() and m.start() < b for a, b in done):
            return
        done.append((m.start(), m.end()))
        if sure:
            start = m.start("second")
            old = text[start:m.end("and")]
            out.append(_result(rule, start, m.end("and"), old, f"{m.group('second')}, and"))
        else:
            result = _result(rule, m.start(), m.end(), m.group(0), "")
            out.append(result)

    for m in re.finditer(rf"(?<![\w-]){_SYMBOL}, (?P<second>{_SYMBOL}) (?P<and>and) {_SYMBOL}(?![\w-])", text):
        add(m, True)
    for m in re.finditer(r"\b(?:[a-z]+, ){2,}(?P<second>[a-z]+) (?P<and>and) [a-z]+\b", text):
        add(m, True)
    for m in re.finditer(r"\b([a-z]+), (?![a-z]+ly\b)(?P<second>[a-z]+) (?P<and>and) [a-z]+\b", text):
        sentence = re.split(r"[.;:?!]\s", text[:m.end(1)])[-1]
        first = re.match(r"\W*([A-Za-z]*)", sentence).group(1).lower()
        if not (first in _INTRO and sentence.count(",") == 0):
            add(m, False)
    return out


def _fold(text, rule, protected_spans=None):
    if looks_like_reference(text):
        return []
    out = []
    for m in re.finditer(r"(?<![\w.\-–])([2-9])[- ]?fold\b", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), _FOLD[m.group(1)] + "fold"))
    for m in re.finditer(r"(?<![\w.\-–])(\d+\.\d+|\d{2,}) fold\b", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), m.group(1) + "-fold"))
    return out


def _century(m):
    number = int(m.group(1))
    if not 1 <= number <= len(_ORDINALS):
        return None
    word = _ORDINALS[number - 1]
    if not m.string[:m.start()].strip() or re.search(r"[.?!]\s+$", m.string[:m.start()]):
        word = word.capitalize()
    return f"{word}{m.group(2)}century"


def _nested_parentheses(text, rule, protected_spans=None):
    """(outer (inner)) -> (outer [inner]); formulae such as Cu(OH)2 are left alone."""
    out, stack = [], []
    for i, char in enumerate(text):
        if char == "(":
            stack.append(i)
        elif char == ")" and stack:
            start = stack.pop()
            inner = text[start + 1:i]
            if (
                len(stack) == 1 and start and text[start - 1] == " " and (re.search(r"[A-Za-z]{2}", inner) or re.fullmatch(r"[a-z]", inner))
                and "(" not in inner and not re.fullmatch(r"[IVX]+", inner)
                and not re.search(r"(?:Eqs?\.|Equations?)\s*$", text[:start])
                and not (i + 1 < len(text) and text[i + 1].isalnum())
            ):
                out.append(_result(rule, start, i + 1, text[start:i + 1], f"[{inner}]"))
    return out


def _keywords(text, rule, protected_spans=None):
    head = re.match(r"^\s*key\s?words?\s*:", text, re.I)
    if not head:
        return []
    return [
        _result(rule, m.start(), m.end(), m.group(0), m.group(1) + ";")
        for m in re.finditer(r"([^\s,;]+),(?= )", text) if m.start() >= head.end()
    ]


# Abbreviations that keep their own capitals when a heading was typed in capitals.
_HEADING_TERMS = {t.lower(): t for t in (
    "pH AC DC UV IR EF PEF COD BOD TOC PFAS DSA BDD MFC MFCs SACs NiFe DNA XRD SEM TEM "
    "Fenton Faraday Nernst Tafel").split()}


def _from_capitals(title):
    """An all-capitals title in lowercase (first letter and known terms kept); else None."""
    letters = [c for c in title if c.isalpha()]
    if len(letters) < 4 or not all(c.isupper() or not c.upper() != c for c in letters):
        return None

    def lower(m):
        word = m.group(0)
        if headings.term(word):
            return headings.term(word)
        if any(c.isdigit() for c in word):
            return word
        if word == "PH":
            return "pH"
        return _HEADING_TERMS.get(word.lower(), word.lower())

    low = re.sub(r"[^\W_]+", lower, title)
    low = re.sub(r"([—/])([^\W\d_])", lambda m: m.group(1) + m.group(2).upper(), low)
    return low if low.startswith("pH") else low[0].upper() + low[1:]


_PROPER = {w.lower() for w in (
    "Chinese Indian American European Japanese Korean German British Asia Europe Africa America China India Japan "
    "Korea United States Faraday Fenton Haber Bosch Fischer Tropsch Butler Volmer Langmuir Pourbaix Ohm Tafel "
    "Nernst Nafion Wiley Merriam Webster English French Spanish Italian Russian Australian Canadian").split()}
_SUFFIX = re.compile(r"(?:tion|sion|ing|ed|ive|ous|al|ic|ide|ate|ene|ane|ity|ment|ness|ysis|ation|ogen|ase)$")


def _lowerable(word):
    """A capitalized second half or title word that is an ordinary word, not a name."""
    w = word.lower()
    if w in _PROPER or len(w) < 3:
        return False
    try:
        from journal_engine.wiley.workbook_rules import _is_word
        return _is_word(w) or bool(_SUFFIX.search(w))
    except Exception:
        return bool(_SUFFIX.search(w))


def _sentence_case_fixes(title):
    """[(start, end, word, lower)] for title-cased words that should be lower case after the first word."""
    out = []
    first = True
    for m in re.finditer(r"[A-Za-z][A-Za-z]*(?:[-‐–][A-Za-z]+)*", title):
        word = m.group(0)
        prev = title[:m.start()].rstrip()
        if first or prev.endswith((":", "?", ".")):
            first = False
            continue
        small = len(word) == 2 and word[0].isupper() and word[1].islower() and word.lower() in _MINOR
        if (small or re.fullmatch(r"[A-Z][a-z]{2,}", word)) and (small or _lowerable(word)) \
                and headings.term(word) in (None, word.lower()):
            out.append((m.start(), m.end(), word, word.lower()))
    return out


def _title_case_heading(text, rule, protected_spans=None):
    styled = headings.is_styled_heading(text)
    if styled:
        # Word says it is a heading: the number is optional and no guessing is needed.
        m = re.match(r"^\s*((?:\d+(?:\.\d+)*\.?\s+)?)(\S.*?\S)\s*$", text)
    else:
        m = re.match(r"^\s*(\d+(?:\.\d+)+\.?)\s+(\S.*?\S)\s*$", text)
    if not m or len(text) > (250 if styled else 120) or m.group(2)[-1] in "!?:;,":
        return []
    title = m.group(2)
    period = title.endswith(".")
    if period:
        # Only a short line with every main word capitalized is certainly a heading.
        main = [w for w in title[:-1].split() if w.lower() not in _MINOR]
        if (not styled and len(title.split()) > 8) or title.endswith("..") or not all(w[0].isupper() for w in main) \
                or re.search(r"\b(?:etc|al)\.$", title):
            return []
        title = title[:-1]
    # A numbered line that reads like a sentence is not a heading.
    if not styled and (not title[0].isupper() or re.search(r"\b(?:is|are|was|were|has|have)\b", title)):
        return []
    typed_in_capitals = _from_capitals(title)
    if typed_in_capitals:
        title = typed_in_capitals
    words = title.split(" ")
    fixed = []
    for i, word in enumerate(words):
        core = word.strip("()[],:;“”\"'")
        parts = core.split("-")
        # Two words of equal weight: en dash, both capitalized ("Electrode–Electrolyte").
        if core.lower().replace("–", "-") in _PAIRS:
            joined = "–".join(p[:1].upper() + p[1:] for p in core.replace("–", "-").split("-"))
            fixed.append(word.replace(core, joined, 1))
            continue
        if len(parts) == 2 and parts[1][:1].isupper() and parts[1][1:].islower() and parts[0][:1].isalpha() \
                and (parts[1].lower() in _HYPHEN_TAILS or _lowerable(parts[1])):
            lowered = f"{parts[0][0].upper()}{parts[0][1:]}-{parts[1].lower()}"
            fixed.append(word.replace(core, lowered, 1))
            continue
        if typed_in_capitals and "—" in core:
            fixed.append(word.replace(core, core[0].upper() + core[1:], 1))
            continue
        # Leave acronyms, formulae and mixed-case names (pH, CO2, NiFe) alone.
        if not core or any(c.isdigit() for c in core) or any(c.isupper() for c in core[1:]):
            fixed.append(word)
        elif core.lower() in _MINOR and 0 < i < len(words) - 1 and not words[i - 1].endswith(":"):
            fixed.append(word.lower())
        elif core.lower() in _MINOR or (len(core) == 1) or core.lower() in ("in-situ",):
            fixed.append(word)
        else:
            fixed.append(word.replace(core, core[0].upper() + core[1:], 1))
    new = " ".join(fixed)
    original = m.group(2)
    if new == original:
        return []
    return [_result(rule, m.start(2), m.end(2), original, new)]


def _caption_period(text, rule, protected_spans=None):
    body = text.rstrip()
    if not re.match(r"^(?:Figure|Table)\s+\d+\.\d+[.:]?\s+[A-Z]", body) or len(body) > 400:
        return []
    if body[-1] in ".?!" or re.search(r"[.?!][”’\"')\]]$", body):
        return []
    m = re.search(r"\S+$", body)
    last = m.group(0)
    lowered = last
    mm = re.match(r"^\s*(?:Figure|Table)\s+\d+\.\d+[.:]?\s+", body)
    for a, b, word, low in _sentence_case_fixes(body[mm.end():]):
        if mm.end() + a == m.start() and word == last:
            lowered = low
    return [_result(rule, m.start(), m.end(), last, lowered + ".")]


def _affiliation(text, rule, protected_spans=None):
    if len(text) > 300 or not re.search(rf"\b{_ELEMENT_WORDS}\b", text):
        return []
    out = []
    state = re.search(rf"([A-Za-z]+)(?:\s?[-–]?\s?\d{{3}}\s?\d{{3}})?, (?:{_STATES})(?:\s?[-–]?\s?\d{{3}}\s?\d{{3}})?, (India|China)\.?\s*$", text)
    if state:
        old = state.group(0).rstrip()
        return [_result(rule, state.start(), state.start() + len(old), old, f"{state.group(1)}, {state.group(2)}",
                        "Affiliations: no state (except US, Canada, Australia), postal code or end period.")] + [
            _result(rule, m.start(), m.end(), m.group(0), m.group(1))
            for m in re.finditer(r"([A-Za-z]+)(?:\s?[-–]\s?|\s)\d{3}\s?\d{3}(?=\s*,)", text[:state.start()])
        ]
    # Postal code (India, China: 6 digits; "630 003" form included).
    for m in re.finditer(r"([A-Za-z]+)(?:\s?[-–]\s?|\s)\d{3}\s?\d{3}(?=\s*,)", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), m.group(1)))
    m = re.search(r"(India|China|USA|UK|Germany|Japan|Korea|Canada|Australia)\.\s*$", text)
    if m:
        out.append(_result(rule, m.start(), m.start() + len(m.group(1)) + 1,
                           m.group(1) + ".", m.group(1), "No end period after an affiliation."))
    return out


def _curly_quotes(text, rule, protected_spans=None):
    """Two separate, minimal edits per pair so run formatting inside survives."""
    out = []
    for m in re.finditer(r'(?<![\w])"(?=\S)([^"]{1,300}?)(?<=\S)"', text):
        inner = m.group(1)
        first = re.match(r"\S{1,30}", inner).group(0)
        last = re.search(r"\S{1,30}$", inner).group(0)
        out.append(_result(rule, m.start(), m.start() + 1 + len(first),
                           '"' + first, "“" + first))
        out.append(_result(rule, m.end() - 1 - len(last), m.end(),
                           last + '"', last + "”"))
    return out


def _state_symbols(text, rule, protected_spans=None):
    reaction = bool(re.search(r"[⇌→⟶↔]|\(aq\)", text))
    symbols = "aq|s|l|g" if reaction else "aq"
    out = []
    for m in re.finditer(rf"([A-Za-z0-9+−⁻⁺\-–)\]₀-₉]){SP}+\(({symbols})\)", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), f"{m.group(1)}({m.group(2)})"))
    for m in re.finditer(rf"\bH2{SP}+O(?=\b|\()", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), "H2O"))
    return out


def _arrow_spacing(text, rule, protected_spans=None):
    out = []
    for m in re.finditer(r"([^\s⇌→⟶↔])([⇌→⟶↔])(?=\s)", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), m.group(1) + THIN + m.group(2)))
    # No space on either side (H2O→H2CO3): add both in one change.
    # Only beside a "+", so a change of state such as Mn→M stays as written.
    reaction_line = re.search(r"\s\+\s", text)
    for m in re.finditer(r"([^\s⇌→⟶↔])([⇌→⟶↔])([^\s⇌→⟶↔])", text if reaction_line else ""):
        out.append(_result(rule, m.start(), m.end(), m.group(0),
                           m.group(1) + THIN + m.group(2) + THIN + m.group(3)))
    for m in re.finditer(r"(?<=\s)([⇌→⟶↔])([^\s⇌→⟶↔])", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), m.group(1) + THIN + m.group(2)))
    return out


_NUMBER_WORDS = dict(zip("123456789", "one two three four five six seven eight nine".split()))
# Stylesheet: units of time and "times" keep numerals (3 hours, 5 days, 1.6 times).
_KEEP_NUMERALS = r"(?:seconds|minutes|hours|days|weeks|months|years|times|wks|mins|hrs)"
# "Figure 2 shows": the digit labels an item, it does not count anything.
_LABELS = {"figure", "fig", "table", "chapter", "section", "step", "equation", "eq", "type", "phase",
           "stage", "case", "reaction", "group", "page", "level", "scheme", "reactor", "stream"}


def _number_word(m):
    previous = re.search(r"([A-Za-z]+) $", m.string[:m.start()])
    if previous and previous.group(1).lower() in _LABELS:
        return None
    return _NUMBER_WORDS[m.group(1)]


def _figure(m):
    # A caption label ("Fig. 2.1.") also loses the period after the number.
    return f"Figure{'s' if m.group(1) else ''} {m.group(2)}"


_MARK = r"(?:\*|\d|[a-z](?![a-z]))(?:\s?,\s?(?:\*|\d|[a-z](?![a-z]))|\*|(?<=\*)(?:\d|[a-z](?![a-z])))*"
_PERSON = rf"(?:[A-Z][\w'’\-]*\.?\s){{0,3}}[A-Z][a-z'’\-]+"


def _author_and(text, rule, protected_spans=None):
    """No "and" before the last author, only on a line that is just names and markers."""
    line = text.strip()
    if len(line) > 250 or not re.fullmatch(
            rf"(?:{_PERSON}\s?{_MARK}\s?,\s?)*{_PERSON}\s?(?:{_MARK})?,? and {_PERSON}\s?{_MARK}", line) \
            or not re.search(r"\*|\d|[a-z],[a-z]\b", line):     # real markers, not a word's last letter
        return []
    m = re.search(r"(\S+?),? and (\S+)", text)
    return [_result(rule, m.start(), m.end(), m.group(0), f"{m.group(1)}, {m.group(2)}")]


def _keyword_capitals(text, rule, protected_spans=None):
    head = re.match(r"^\s*key\s?words?\s*:", text, re.I)
    if not head:
        return []
    out = []
    for m in re.finditer(r"(?:(?<=[:;,])|^)(\s*)([a-z]+(?:-[a-z]+)*)(?![\w′'])", text[head.end():]):
        start = head.end() + m.start(2)
        word = m.group(2)
        out.append(_result(rule, start, start + len(word), word, word[0].upper() + word[1:]))
    return out


def _part_labels(text, rule, protected_spans=None):
    if looks_like_reference(text):
        return []
    out = []
    if re.match(r"^\s*Figure\s+\d+\.\d+", text):
        for m in re.finditer(r"\(([A-H])\)", text):
            out.append(_result(rule, m.start(), m.end(), m.group(0), f"({m.group(1).lower()})"))
        return out
    for m in re.finditer(r"\b(Figures?\s\d+\.\d+)\s?\(([a-hA-H])\)(?:(\s?(?:and|,|&)\s?|\s?[–-]\s?)\(([a-hA-H])\))?", text):
        new = m.group(1) + m.group(2).lower()
        if m.group(4):
            new += ("–" if re.search(r"[–-]", m.group(3)) else ",") + m.group(4).lower()
        out.append(_result(rule, m.start(), m.end(), m.group(0), new))
    return out


_RANGE_UNITS = r"(?:kWh|mV|kV|V|mA|µA|μA|nm|µm|μm|mm|cm|km|mg|kg|µg|μg|mL|µL|μL|mM|µM|μM|M|mol|°C|K|kHz|MHz|Hz|kPa|MPa|Pa|kJ|min|h|g|L|W|A|s|m)"

def _outside_repeated_ranges(handler):
    """"5 V to 10 V" is one change (the repeated unit), not three overlapping ones."""
    def wrapped(text, rule, protected_spans=None):
        spans = [(r.char_start, r.char_end)
                 for r in HANDLERS["WILEY_UNIT_REPEAT"](text, rule, protected_spans)]
        return [r for r in handler(text, rule, protected_spans)
                if not any(s <= r.char_start and r.char_end <= e for s, e in spans)]
    return wrapped


_PAIRS = ("structure-property structure-activity solid-liquid liquid-liquid gas-liquid liquid-solid solid-solid "
          "electrode-electrolyte charge-discharge oxidation-reduction current-voltage cost-benefit "
          "acid-base").split()


_JOURNALS = {
    "Can J of Chem Eng.": "Can. J. Chem. Eng.",
    "Angewandte Chemie-International Edition": "Angew. Chem. Int. Ed.",
    "Angewandte Chemie International Edition": "Angew. Chem. Int. Ed.",
    "Angewandte Chemie": "Angew. Chem.",
    "Chemical Reviews": "Chem. Rev.",
    "Journal of the American Chemical Society": "J. Am. Chem. Soc.",
    "Nature Communications": "Nat. Commun.",
    "Advanced Materials": "Adv. Mater.",
    "Canadian Journal of Chemical Engineering": "Can. J. Chem. Eng.",
    "ChemBioEng Reviews": "ChemBioEng Rev.",
    "Current Opinion in Electrochemistry": "Curr. Opin. Electrochem.",
    "Science of The Total Environment": "Sci. Total Environ.",
    "Science of the Total Environment": "Sci. Total Environ.",
    "Green and Sustainable Chemistry": "Green Sustainable Chem.",
    "Journal of Water Process Engineering": "J. Water Process Eng.",
    "Journal of Environmental Chemical Engineering": "J. Environ. Chem. Eng.",
    "Journal of Environmental Management": "J. Environ. Manage.",
    "Journal of Hazardous Materials": "J. Hazard. Mater.",
    "Journal of Cleaner Production": "J. Cleaner Prod.",
    "Journal of Power Sources": "J. Power Sources",
    "Journal of the Electrochemical Society": "J. Electrochem. Soc.",
    "Chemical Engineering Journal": "Chem. Eng. J.",
    "Electrochimica Acta": "Electrochim. Acta",
    "Separation and Purification Technology": "Sep. Purif. Technol.",
    "Environmental Science and Pollution Research": "Environ. Sci. Pollut. Res.",
    "Environmental Science and Technology": "Environ. Sci. Technol.",
    "Environmental Science & Technology": "Environ. Sci. Technol.",
    "International Journal of Hydrogen Energy": "Int. J. Hydrogen Energy",
    "Renewable and Sustainable Energy Reviews": "Renewable Sustainable Energy Rev.",
    "Water Research": "Water Res.",
    "Applied Catalysis B: Environmental": "Appl. Catal., B",
    "Advanced Materials": "Adv. Mater.",
    "Advanced Energy Materials": "Adv. Energy Mater.",
}
_AUTHORS = r"(?:(?:[A-ZÀ-ÞĀ-Ž]\.[\s-]?)+\s?[A-ZÀ-ÞĀ-Ž][\w'’\- ]*?)"


def _reference_and(text, rule, protected_spans=None):
    """Reference entries list authors with commas only."""
    m = re.match(rf"^\s*(?:\[?\d{{1,3}}[\].]?\s+)?(?:{_AUTHORS},\s)*{_AUTHORS}(?P<and>\s(?:and|&)\s)(?:[A-ZÀ-Þ]\.[\s-]?)+", text)
    if not m or not looks_like_reference(text):
        return []
    start = m.start("and")
    left = re.search(r"\S+$", text[:start]).start()
    right = m.end("and") + re.match(r"\S+", text[m.end("and"):]).end()
    old = text[left:right]
    return [_result(rule, left, right, old, old.replace(m.group("and"), ", "))]


def _reference_journal(text, rule, protected_spans=None):
    if not looks_like_reference(text):
        return []
    out = []
    for full, short in _JOURNALS.items():
        if full == short:
            continue
        for m in re.finditer(rf"(?<=, ){re.escape(full)}(?=,? (?:19|20)\d\d\b)", text):
            out.append(_result(rule, m.start(), m.end(), full, short))
    return out


def _bonds(text, rule, protected_spans=None):
    """"─" single and "═" double bonds, only inside something that reads as a structure."""
    if looks_like_reference(text) or "http" in text:
        return []
    out = []
    atom = r"(?:CH3|CH2|CH|COOH|OH|NH2|C|N|O|S|H)"
    for m in re.finditer(rf"(?<![\w\-–]){atom}(?:[=\-–]{atom})+(?![\w\-–])", text):
        chain = m.group(0)
        # "C-N" alone may be a compound name; require "=" or two or more bonds.
        if "=" not in chain and len(re.findall(r"[\-–]", chain)) < 2 and chain not in ("C-C", "C-H", "O-H", "N-H"):
            continue
        new = chain.replace("=", "═").replace("-", "─").replace("–", "─")
        out.append(_result(rule, m.start(), m.end(), chain, new))
    return out


def _sentence_case(text, rule, protected_spans=None):
    """Flag only: a rule cannot know which words are names."""
    m = re.match(r"^\s*(?:Figure|Table)\s+\d+\.\d+[.:]?\s+(.+)$", text)
    if not m or len(text) > 250:
        return []
    body = m.group(1)
    has_period = body.rstrip()[-1:] in ".?!"
    out = []
    for a, b, word, low in _sentence_case_fixes(body):
        if not has_period and b >= len(body.rstrip()):
            continue  # the caption-period rule fixes the last word
        if _protected(m.start(1) + a, m.start(1) + b, protected_spans or []):
            continue
        out.append(_result(rule, m.start(1) + a, m.start(1) + b, word, low))
    return out


_US_FORMS = {"towards": "toward", "Towards": "Toward", "Acknowledgements": "Acknowledgments",
             "acknowledgements": "acknowledgments", "ACKNOWLEDGEMENTS": "ACKNOWLEDGMENTS"}


HANDLERS = {
    "WILEY_REF_AUTHOR_AND": _reference_and,
    "WILEY_REF_JOURNAL": _reference_journal,
    "WILEY_REF_VOLUME": _sub_handler(
        r"(?<= (?:19|20)\d\d[,;] )0+([1-9]\d*)(?=,)", lambda m: m.group(1), when=looks_like_reference,
        use_protected=False),
    # "Journal 2024, 46" and "2026; 13" -> commas around the year.
    "WILEY_REF_YEAR": _sub_handler(
        r"(?<=[A-Za-z.]) ((?:19|20)\d\d)[,;](?= \d)|(?<=, )((?:19|20)\d\d);(?= \d)",
        lambda m: f", {m.group(1)}," if m.group(1) else f"{m.group(2)},", when=looks_like_reference),
    "WILEY_REF_PERIOD": _sub_handler(
        r"(?<=, )(\d{4,}|\d+[–-]\d+|e\d+)\s*$", lambda m: m.group(1) + ".",
        when=looks_like_reference, use_protected=False),
    "WILEY_BONDS": _bonds,
    "WILEY_SENTENCE_CASE": _sentence_case,
    "WILEY_AUTHOR_AND": _author_and,
    "WILEY_KEYWORD_CAPITAL": _keyword_capitals,
    "WILEY_PART_LABELS": _part_labels,
    "WILEY_EQ_CITATION": _sub_handler(
        r"(?<=[a-z,;] )(?:[Ee]quation|[Ee]qn?\.?)\s?\((\d+\.\d+)\)",
        lambda m: f"Eq. ({m.group(1)})", skip_refs=True),
    "WILEY_UNIT_REPEAT": _sub_handler(
        rf"(?<![\w.\-–/])(\d+(?:\.\d+)?)[  ]?({_RANGE_UNITS})(\s?[–-]\s?|\s+to\s+)(\d+(?:\.\d+)?)([  ]?)\2(?![\w/·⁻−-])",
        lambda m: f"{m.group(1)}{' to ' if 'to' in m.group(3) else '–'}{m.group(4)}{THIN}{m.group(2)}",
        skip_refs=True),
    "WILEY_WORD_PAIR_DASH": _sub_handler(
        r"(?i)(?<![\w\-–])(" + "|".join(_PAIRS) + r")(?![\w\-–])",
        lambda m: m.group(1).replace("-", "–"), skip_refs=True,
        when=lambda t: not (headings.is_styled_heading(t)
                            or (len(t) <= 120 and re.match(r"^\s*\d+(?:\.\d+)+\.?\s", t)))),
    "SERIAL_COMMA": _serial_comma,
    "WILEY_FOLD": _fold,
    "WILEY_CENTURY": _sub_handler(r"\b(\d{1,2})(?:st|nd|rd|th)([ -])century\b", _century, skip_refs=True),
    "WILEY_EM_DASH": _sub_handler(r"([^\s—])(?: +— *| *— +)(?=([^\s—]))", lambda m: m.group(1) + "—", skip_refs=True),
    "WILEY_NESTED_PARENTHESES": _nested_parentheses,
    "WILEY_KEYWORDS": _keywords,
    "WILEY_LABEL_RANGE": _sub_handler(
        r"\b((?:[Ss]amples|[Ff]igures|[Tt]ables|Eqs\.|[Ee]quations|[Ss]teps|[Dd]ays|[Cc]ycles|[Rr]uns|[Ss]ections|[Cc]hapters)\s)(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)(?![\w\-–,.]?\d)",
        lambda m: f"{m.group(1)}{m.group(2)}–{m.group(3)}", skip_refs=True),
    "WILEY_FIGURE": _sub_handler(
        r"\bFig(s)?\.[ \u00a0]?(\d+(?:\.\d+)*[a-z]?)(?:(?<=^Fig\. \d\.\d)\.|(?<=^Fig\. \d\.\d\d)\.)?",
        _figure, skip_refs=True),
    "WILEY_US_FORMS": _sub_handler(
        r"\b(?:[Tt]owards|[Aa]cknowledgements|ACKNOWLEDGEMENTS)\b", lambda m: _US_FORMS[m.group(0)], skip_refs=True),
    "WILEY_NUMBER_WORDS": _sub_handler(
        rf"(?<=[a-z] )([1-9])(?= (?!{_KEEP_NUMERALS}\b)[a-z]{{3,}}(?<!ss)(?<!us)(?<!is)s\b)",
        _number_word,
        skip_refs=True),
    # ── Spacing ───────────────────────────────────────────────────────────
    "WILEY_MULTIPLE_SPACES": _sub_handler(
        r"([^\s.!?]) {2,}(\S)", lambda m: m.group(1) + " " + m.group(2)),
    "WILEY_SPACE_BEFORE_PUNCT": _sub_handler(
        r"([\w)\]%]) +([,;:.])(?=\s|$)", lambda m: m.group(1) + m.group(2)),
    "WILEY_UNIT_SPACE": _outside_repeated_ranges(_sub_handler(
        rf"(?<![\w./\-])(?<!\d,)(\d+(?:\.\d+)?)([  ]?)({_UNITS})(?![\w])", _unit_space, skip_refs=True)),
    "WILEY_UNIT_SPACE_SECONDS": _sub_handler(
        r"(?<![\w./\-])(\d+(?:\.\d+)?)([  ])(s)(?![\w’'])", _unit_space, skip_refs=True),
    "WILEY_STATE_SYMBOLS": _state_symbols,
    "WILEY_REACTION_ARROW_SPACE": _arrow_spacing,
    "WILEY_MULTIPLICATION": _sub_handler(
        rf"(?<![A-Za-z.])(?!0x)(\d+(?:\.\d+)?){SP}?[x×]{SP}?(?=(\d))",
        lambda m: f"{m.group(1)}{THIN}×{THIN}", skip_refs=True),
    # ── Numbers ───────────────────────────────────────────────────────────
    "WILEY_PERCENT_WORD": _sub_handler(
        rf"(\d){SP}*(?:per cent|percent)\b", lambda m: m.group(1) + "%"),
    "WILEY_PERCENT_SPACE": _sub_handler(rf"(\d){SP}+%", lambda m: m.group(1) + "%"),
    "WILEY_PERCENT_RANGE": _sub_handler(
        rf"(\d+(?:\.\d+)?)%{SP}?[-–]{SP}?(\d+(?:\.\d+)?)%",
        lambda m: f"{m.group(1)}–{m.group(2)}%"),
    "WILEY_RANGE_EN_DASH": _sub_handler(
        rf"(?<![\w.\-–/])(\d+(?:\.\d+)?){SP}?-{SP}?(\d+(?:\.\d+)?)(?={SP}?(?:%|{_UNITS}(?![\w])))",
        lambda m: f"{m.group(1)}–{m.group(2)}", skip_refs=True),
    "WILEY_PAGE_RANGE": _sub_handler(
        r"\b(pp\.\s*\d+)-(?=(\d))", lambda m: m.group(1) + "–"),
    "WILEY_THOUSANDS": _sub_handler(
        r"(?<![\w,.\-–/])\d{1,3}(?:,\d{3})+(?![\w\-–]|,\d)", _thousands, skip_refs=True),
    "WILEY_DECADES": _sub_handler(
        r"\b((?:18|19|20)\d0)['’]s\b", lambda m: m.group(1) + "s"),
    # ── Words and punctuation ─────────────────────────────────────────────
    "WILEY_EG_IE_COMMA": _sub_handler(
        r"\b(e\.g\.|i\.e\.)(?=\s+[\w(])", lambda m: m.group(1) + ","),
    "WILEY_VS": _sub_handler(r"\bvs\b(?!\.)", lambda m: "vs."),
    "WILEY_ET_AL": _sub_handler(r"\bet al\b(?!\.)", lambda m: "et al."),
    "WILEY_NON_PREFIX": _sub_handler(
        r"\b([Nn])on-([a-mo-z][a-z]{2,})\b(?!-)", _nonprefix, skip_refs=True),
    "WILEY_CO_PREFIX": _sub_handler(
        r"\b([Cc])o-(operat|ordinat)(?=([a-z]*))", lambda m: f"{m.group(1)}o{m.group(2)}",
        skip_refs=True),
    "WILEY_IN_SITU": _sub_handler(
        r"\b([Ii]n|[Ee]x)-(situ)\b", lambda m: f"{m.group(1)} {m.group(2)}", skip_refs=True),
    "WILEY_PRIME": _sub_handler(
        r"(\d)['’](?=[,\-][\dA-Za-z])", lambda m: m.group(1) + "′"),
    "WILEY_CURLY_QUOTES": _curly_quotes,
    "WILEY_DOI": _sub_handler(r"\b(?:doi|DOI):\s*(10\.\S+)", _doi, use_protected=False),
    "WILEY_CITATION_FORMAT": _sub_handler(
        r"\[(\s*\d+(?:\s*[,–-]\s*\d+)+\s*)\]", _citation),
    # ── Structure ─────────────────────────────────────────────────────────
    "WILEY_HEADING_TITLE_CASE": _title_case_heading,
    "WILEY_CAPTION_PERIOD": _caption_period,
    "WILEY_AFFILIATION": _affiliation,
    "WILEY_CORRESPONDING_AUTHOR": _sub_handler(
        r"^\*\s?E-?mail\b(?=\s*:)", lambda m: "*Corresponding author",
        use_protected=False),  # the address makes the whole line "protected"
    # ── Author queries (the only ones this profile raises from rules) ─────
    "WILEY_AQ_PAGE_XREF": _query_handler(
        r"\b[Ss]ee (?:p\.|pp\.|page)\s*\d+",
        "Page cross-references do not work in digital formats. Please give a section number "
        "instead of “{match}”, or delete it."),
    "WILEY_AQ_VAGUE_XREF": _query_handler(
        r"\b(?:in|see) the (?:following|next|previous|preceding) (?:chapters?|sections?)\b",
        "Please give the chapter or section number for “{match}”."),
    "WILEY_AQ_UNPUBLISHED": _query_handler(
        r"\b(?:in press|submitted for publication|forthcoming)\b",
        "Please update this reference with the published details, or confirm that the work "
        "has been accepted for publication.",
        when=looks_like_reference),
    "WILEY_AQ_ACCESS_DATE": _query_handler(
        r"https?://(?!(?:dx\.)?doi\.org)\S+?(?=[.,;)]?(?:\s|$))",
        "Please provide the date on which this web page was accessed.",
        when=lambda t: looks_like_reference(t) and "accessed" not in t.lower()),
}

from journal_engine.wiley.workbook_rules import HANDLERS as _WORKBOOK_HANDLERS  # noqa: E402
HANDLERS.update(_WORKBOOK_HANDLERS)
