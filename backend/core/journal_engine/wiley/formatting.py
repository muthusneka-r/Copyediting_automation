"""
Wiley checks that change formatting (roman/italic, subscript, superscript).

The server only proposes. The add-in reads the current formatting in Word, drops
what is already right and applies what the copyeditor accepts as a tracked change.
Each action: {index, kind, find, nth, sub, sub_nth, format, label}
  find/nth      the nth whole occurrence of `find` in paragraph `index`
  sub/sub_nth   optionally a part of it (the digits of a formula)
  format        {"italic": bool} | {"subscript": True} | {"superscript": True}
"""
import re

from journal_engine.wiley.text_rules import looks_like_reference

_FORMULAE = ("H2O2 H2SO4 H2O HNO3 H3PO4 CO2 NH3 NH4 CH4 H2 O2 N2 Cl2 SO4 NO3 PO4 MnO2 TiO2 SiO2 "
             "Al2O3 Fe2O3 Fe3O4 Co3O4 NiO2 Li2CO3 Na2SO4 CuSO4 NiSO4 CoSO4 ZnSO4 MoS2 CaCO3 "
             "Na2CO3 MgCl2 CaCl2 FeCl3 FeSO4 K2SO4 H4TBC").split()
_IONS = "Cu2+ Ni2+ Co2+ Zn2+ Fe2+ Fe3+ Mn2+ Pb2+ Cd2+ Ca2+ Mg2+ Al3+ Cr3+ Cr6+".split()
_SPECIES = [
    "Escherichia coli", "E. coli", "Staphylococcus aureus", "S. aureus", "Bacillus subtilis", "B. subtilis",
    "Pseudomonas aeruginosa", "P. aeruginosa", "Saccharomyces cerevisiae", "S. cerevisiae",
    "Clostridium acetobutylicum", "C. acetobutylicum", "Aspergillus niger", "A. niger",
    "Acidithiobacillus ferrooxidans", "A. ferrooxidans", "Geobacter sulfurreducens", "G. sulfurreducens",
    "Shewanella oneidensis", "S. oneidensis", "Chlorella vulgaris", "C. vulgaris",
]
_UNIT = (r"(?:kWh|mV|kV|V|mA|µA|A|nm|µm|mm|cm|mg|kg|µg|g|mL|µL|L|mM|µM|M|mol|°C|K|MHz|kHz|Hz|"
         r"kPa|MPa|Pa|kJ|min|h|s)")


def _word(term):
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])")


def _nth(text, find, start):
    """Which occurrence (0-based) of `find`, counted as Word's search does, begins at `start`."""
    return len([m for m in re.finditer(re.escape(find), text[:start])])


def _action(index, text, kind, start, find, fmt, label, sub=None, sub_nth=0):
    return {"index": index, "kind": kind, "find": find, "nth": _nth(text, find, start),
            "sub": sub, "sub_nth": sub_nth, "format": fmt, "label": label}


def _formulae(index, text):
    out = []
    for ion in _IONS:
        for m in re.finditer(rf"(?<![A-Za-z0-9]){re.escape(ion)}", text):
            out.append(_action(index, text, "superscript", m.start(), ion, {"superscript": True},
                               f"{ion}: set the charge as superscript", sub=ion[-2:]))
    for formula in _FORMULAE:
        for m in _word(formula).finditer(text):
            out.append(_action(index, text, "roman", m.start(), formula, {"italic": False},
                               f"{formula}: chemical formulae are roman"))
            for digit in re.finditer(r"\d", formula):
                out.append(_action(index, text, "subscript", m.start(), formula, {"subscript": True},
                                   f"{formula}: set {digit.group(0)} as subscript", sub=digit.group(0),
                                   sub_nth=formula[:digit.start()].count(digit.group(0))))
    return out


def _roman_and_italic(index, text):
    out = []
    for m in re.finditer(rf"(?<![\w.])\d+(?:\.\d+)?[  ]?{_UNIT}(?![A-Za-z])", text):
        unit = re.search(_UNIT + "$", m.group(0)).group(0)
        out.append(_action(index, text, "roman", m.start(), m.group(0), {"italic": False},
                           f"{m.group(0)}: units are roman", sub=unit))
    for m in re.finditer(r"\b(?:[Ii]n|[Ee]x) situ\b", text):
        out.append(_action(index, text, "roman", m.start(), m.group(0), {"italic": False},
                           f"{m.group(0)}: roman"))
    for m in re.finditer(r"^\s*(Source:)", text):
        out.append(_action(index, text, "roman", m.start(1), "Source:", {"italic": False},
                           "“Source:” is roman"))
    for name in _SPECIES:
        for m in _word(name).finditer(text):
            out.append(_action(index, text, "italic", m.start(), name, {"italic": True},
                               f"{name}: genus and species names are italic"))
    return out


def _affiliation_markers(paragraphs):
    """Superscript a, b -> 1, 2 on the author line and at the start of each affiliation."""
    for i, text in enumerate(paragraphs[:8]):
        if " and " not in text and "," not in text:
            continue
        marks = re.findall(r"(?<=[a-z])([a-h](?:,[a-h])*)(?=\*|,| and |\s*$)|\*([a-h](?:,[a-h])*)", text)
        letters = [c for pair in marks for group in pair for c in group.split(",") if c]
        follow = [(j, t) for j, t in enumerate(paragraphs[i + 1:i + 8], i + 1) if re.match(r"^[a-h]\s?[A-Z]", t)]
        if not letters or not follow:
            continue
        out = []
        for j, affiliation in [(i, text)] + follow:
            targets = [affiliation[0]] if j != i else sorted(set(letters))
            for letter in targets:
                positions = [m.start() for m in re.finditer(letter, affiliation)]
                for nth, _ in enumerate(positions if j == i else positions[:1]):
                    number = str(ord(letter) - ord("a") + 1)
                    out.append({"index": j, "kind": "marker", "find": letter, "nth": nth, "sub": None,
                                "sub_nth": 0, "format": {}, "replace": number, "only_superscript": True,
                                "label": f"Affiliation marker {letter} → {number}"})
        return out
    return []


_CAPS_GREEK = "ΔΩΣΓΦΨΠΛΘΞ"
_NEG_UNITS = r"(?:cm|mm|nm|m|s|h|min|g|mg|µg|kg|L|mL|mol|mmol|V|mV|A|mA|W|Pa|K|Hz|J)"


def _marker(index, text, start, find, sub, replace, fmt, label, **extra):
    a = _action(index, text, "marker", start, find, fmt, label, sub=sub,
                sub_nth=0)
    a["replace"] = replace
    a.update(extra)
    return a


def _bracket_citations(index, text):
    """Superscript citation numbers → [n] on the baseline (only when they really are superscript)."""
    out = []
    for m in re.finditer(r"(?:(?<=[a-z)])|(?<=[A-Za-z]\.))(\d{1,3}(?:[,–-]\d{1,3})*)(?=[\s.,;:)]|$)", text):
        number = m.group(1).replace("-", "–")
        out.append(_marker(index, text, m.start(), m.group(1), None, f"[{number}]", {},
                           f"Citation {m.group(1)} → [{number}]", only_superscript=True, clear_superscript=True))
    return out


def _charges_and_powers(index, text):
    out = []
    for m in re.finditer(r"(?<![A-Za-z0-9])(Ca|Mg|Cu|Zn|Fe|Ni|Co|Mn|Pb|Cd|Ba|Sr|Hg|Sn|S|O|Se)(\+\+|--|\d-)(?![A-Za-z0-9+-])", text):
        charge = m.group(2)
        new = "2+" if charge == "++" else "2−" if charge == "--" else charge[0] + "−"
        out.append(_marker(index, text, m.start(), m.group(0), charge, new, {"superscript": True},
                           f"{m.group(0)} → charge at the upper right", always=True))
    for m in re.finditer(rf"(?<![A-Za-z0-9]){_NEG_UNITS}(-[1-3])(?!\d|\.\d)", text):
        out.append(_marker(index, text, m.start(), m.group(0), m.group(1), "−" + m.group(1)[1:], {"superscript": True},
                           f"{m.group(0)}: negative power as superscript", always=True))
    return out


def _variables(index, text):
    out = []
    for m in re.finditer(r"(?<![\w.])([A-Za-z])(?= ?[=≈<>≥≤])", text):
        out.append(_action(index, text, "italic", m.start(), m.group(1), {"italic": True},
                           f"{m.group(1)}: a single-letter variable is italic"))
    for m in re.finditer(r"(?<![\w])([α-ωϕϑ])(?![\w])", text):
        out.append(_action(index, text, "italic", m.start(), m.group(1), {"italic": True},
                           f"{m.group(1)}: lowercase Greek variables are italic"))
    for m in re.finditer(rf"([{_CAPS_GREEK}])", text):
        out.append(_action(index, text, "roman", m.start(), m.group(1), {"italic": False},
                           f"{m.group(1)}: capital Greek letters are roman"))
    for m in re.finditer(r"(?<![\w])([NOSP])(?=,[NOSP]?'?-|-)(?:[NOSP]?'?-)?[a-z]{3,}", text):
        word = re.match(r"\S+", text[m.start():]).group(0).rstrip(".,;)")
        out.append(_action(index, text, "italic", m.start(), word, {"italic": True},
                           f"{word}: element symbol used as a locant is italic", sub=m.group(1)))
    return out


def _callouts_not_bold(index, text):
    if re.match(r"^\s*(?:Figure|Fig\.|Table)\b", text):
        return []
    out = []
    for m in re.finditer(r"\b(?:Figures?|Figs?\.|Tables?) ?\d+(?:\.\d+)?[a-z]?\b", text):
        out.append(_action(index, text, "roman", m.start(), m.group(0), {"bold": False},
                           f"{m.group(0)}: callouts in running text are roman, not bold"))
    return out


def _reference_italics(index, text):
    out = []
    for m in re.finditer(r"(?:^|, )((?:[A-Z][A-Za-z]*\.? ?){1,6}?), ((?:19|20)\d\d, \d+(?:\(\d+\))?, [eE]?\d+(?:[–-]\d+)?)", text):
        journal = m.group(1).strip()
        if "." not in journal and journal not in ("Heliyon", "Nature", "Science", "Small", "Joule", "Chem", "Matter"):
            continue
        out.append(_action(index, text, "italic", m.start(1), journal, {"italic": True},
                           f"{journal}: journal names are italic"))
        out.append(_action(index, text, "roman", m.start(2), m.group(2), {"italic": False},
                           "Year, volume and pages are roman"))
    return out


def find_formatting(paragraphs):
    actions = _affiliation_markers(paragraphs)
    for index, text in enumerate(paragraphs):
        if not text.strip():
            continue
        if looks_like_reference(text):
            actions += _reference_italics(index, text)
            continue
        if re.search(r"https?://|@", text):
            continue
        actions += (_formulae(index, text) + _roman_and_italic(index, text) + _bracket_citations(index, text)
                    + _charges_and_powers(index, text) + _variables(index, text) + _callouts_not_bold(index, text))
    return actions
