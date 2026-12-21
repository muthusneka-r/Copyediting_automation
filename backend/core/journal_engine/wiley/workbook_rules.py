"""
Wiley rules added from the "Corrected Style Rules 26-2499" workbook.

Each rule is a handler(text, rule, protected_spans) -> list of results, like text_rules.
They only change text that is clearly covered by a rule; ambiguous cases become AU queries.
"""
import re
from functools import lru_cache

from journal_engine.wiley import headings
from journal_engine.wiley.text_rules import (
    THIN, _protected, _query_handler, _result, _sub_handler, looks_like_reference,
)

_MONTHS = "January February March April May June July August September October November December".split()
_MONTH_RE = "|".join(_MONTHS)
_DAYS = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_ONES = "zero one two three four five six seven eight nine".split()
_TEENS = ("ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _words(n):
    if n < 10:
        return _ONES[n]
    if n < 20:
        return _TEENS[n - 10]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + ("-" + _ONES[ones] if ones else "")


@lru_cache(maxsize=1)
def _dictionary():
    from journal_engine.language.handlers import _new_spell_checker
    return _new_spell_checker("en", 1)


def _is_word(word):
    return bool(_dictionary().known([word.lower()]))


def _plain_paragraph(text):
    """Not a reference, heading, caption, keyword line or metadata."""
    return not (
        looks_like_reference(text) or headings.is_styled_heading(text)
        or re.match(r"^\s*(?:Figure|Table|Fig\.|Keywords?)\b", text)
        or re.match(r"^\s*\d+(?:\.\d+)+\.?\s", text)
    )


# ── Capitals ──────────────────────────────────────────────────────────────

def _heading_number_period(text, rule, protected_spans=None):
    m = re.match(r"^\s*(\d+(?:\.\d+)+)\.(?=\s+[A-Z])", text)
    if not m or len(text) > 200 or text.rstrip().endswith(".") and len(text.split()) > 9:
        return []
    return [_result(rule, m.start(1), m.end(), m.group(0).lstrip(), m.group(1))]


_COLON_SKIP_LABELS = re.compile(r"^\s*[A-Z][A-Za-z ]{0,14}:")


def _after_colon(text, rule, protected_spans=None):
    """Two methods: Oxidation → oxidation. Proper nouns, labels, questions and several sentences stay."""
    if not _plain_paragraph(text) or len(text) > 700 or text.rstrip().endswith(":"):
        return []
    out = []
    for m in re.finditer(r"(?<=[a-z\)\]]): ([A-Z][a-z]{3,})\b", text):
        before = text[:m.start()]
        sentence = re.split(r"[.!?] ", before)[-1].strip()
        if " " not in sentence:  # "Note: This ..." or "Source: Reproduced ..." label
            continue
        titled = [w for w in sentence.split() if w[:1].isupper()]
        if len(titled) >= 0.6 * len(sentence.split()) or re.search(r"https?://|www\.", text):
            continue  # a title, or a web reference
        rest = text[m.start(1):]
        if re.search(r"[.!?]\s+[A-Z]", rest) or "?" in rest or rest.count("“") or rest.count('"'):
            continue
        word = m.group(1)
        if not _is_word(word) or word.lower() in {d.lower() for d in _DAYS + _MONTHS}:
            continue
        if headings.term(word) not in (None, word.lower(), word):  # document spells it with capitals
            continue
        out.append(_result(rule, m.start(1), m.end(1), word, word.lower()))
    return out


_TRADE = {"xerox": "Xerox", "teflon": "Teflon", "kevlar": "Kevlar", "nafion": "Nafion", "kapton": "Kapton",
          "mylar": "Mylar", "styrofoam": "Styrofoam", "velcro": "Velcro", "plexiglas": "Plexiglas",
          "lycra": "Lycra", "gore-tex": "Gore-Tex", "photoshop": "Photoshop", "matlab": "MATLAB"}
_GENERA = ("escherichia staphylococcus bacillus pseudomonas saccharomyces clostridium aspergillus "
           "acidithiobacillus geobacter shewanella chlorella lactobacillus streptomyces candida "
           "trichoderma penicillium rhodococcus corynebacterium synechocystis").split()


def _trade_names(text, rule, protected_spans=None):
    out = []
    for m in re.finditer(r"\b(" + "|".join(map(re.escape, _TRADE)) + r")\b", text):
        if not _protected(m.start(), m.end(), protected_spans or []):
            out.append(_result(rule, m.start(), m.end(), m.group(0), _TRADE[m.group(0)]))
    return out


def _genus_capital(text, rule, protected_spans=None):
    out = []
    for m in re.finditer(r"\b(" + "|".join(_GENERA) + r")(?= [a-z]{4,}\b)", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), m.group(0).capitalize()))
    return out


# ── Spaces, operators, units ──────────────────────────────────────────────

_UNIT_WORD = r"(?:mmol|mol|mg|kg|g|mL|L|mV|V|mA|A|W|kW|J|kJ|Pa|kPa|MPa|cm|mm|m|nm|µm|s|h|min|K|Hz|C)"
_POWER = {"1": "⁻¹", "2": "⁻²", "3": "⁻³"}


def _solidus_units(text, rule, protected_spans=None):
    """m/s → m s⁻¹, mA/cm2 → mA cm⁻²: only when both sides are real units."""
    if looks_like_reference(text) or re.search(r"https?://|@", text):
        return []
    out = []
    for m in re.finditer(rf"(?<![\w/.])(?:(\d+(?:\.\d+)?)[{THIN} ]?)?({_UNIT_WORD})/({_UNIT_WORD})([23]?)(?![\w/])", text):
        if _protected(m.start(), m.end(), protected_spans or []):
            continue
        power = {"": "⁻¹", "2": "⁻²", "3": "⁻³"}[m.group(4)]
        lead = f"{m.group(1)}{THIN}" if m.group(1) else ""
        out.append(_result(rule, m.start(), m.end(), m.group(0), f"{lead}{m.group(2)}{THIN}{m.group(3)}{power}"))
    return out


def _operator_space(text, rule, protected_spans=None):
    """97±1 → 97 ± 1, pH=7 → pH = 7 (thin space on both sides)."""
    if looks_like_reference(text) or not text.strip():
        return []
    out = []
    for m in re.finditer(r"(?<=[\w\)\]%])([±=])(?=[\w\(\-−+])", text):
        start = text.rfind(" ", 0, m.start()) + 1
        end = text.find(" ", m.end())
        token = text[start:end if end >= 0 else len(text)]
        if re.search(r"://|@|\?|&|\\|_|\{|\}|/", token) or text[m.start() - 1:m.end() + 1] in ("==",):
            continue
        if re.search(r"\s\d+\.\d+\s*$", text) and len(text.split()) <= 8:  # a numbered equation
            continue
        left = re.search(r"[\w)\]%]+$", text[:m.start()]).group(0)
        right = re.match(r"[\w(\-−+]+", text[m.end():]).group(0)
        if len(left) == 1 and len(right) == 1:  # a bare equation such as i=1 or A=j
            continue
        if _protected(m.start(), m.end(), protected_spans or []):
            continue
        out.append(_result(rule, m.start() - 1, m.end() + 1, text[m.start() - 1:m.end() + 1],
                           f"{text[m.start() - 1]}{THIN}{m.group(1)}{THIN}{text[m.end()]}"))
    return out


_ELEMENTS = set("H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br "
                "Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho "
                "Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi".split())


def _is_formula(token):
    parts = re.findall(r"[A-Z][a-z]?\d*", token)
    return "".join(parts) == token and len(parts) >= 2 and all(re.match(r"[A-Z][a-z]?", p).group(0) in _ELEMENTS for p in parts)


def _molecule_count(text, rule, protected_spans=None):
    """3KCl → 3 KCl (thin space after the count). Equations keep 2H2O as written."""
    if looks_like_reference(text) or re.search(r"[→⇌=]|\s\+\s", text):
        return []
    out = []
    for m in re.finditer(r"(?<![\w.,/-])(\d{1,2})([A-Z][A-Za-z]{1,12})(?![\w])", text):
        token = m.group(2)
        if re.search(r"\d", token) or not _is_formula(token):
            continue
        out.append(_result(rule, m.start(), m.end(), m.group(0), f"{m.group(1)}{THIN}{token}"))
    return out


def _reference_initials(text, rule, protected_spans=None):
    """L.T. Mika → L. T. Mika in reference entries."""
    if not looks_like_reference(text):
        return []
    out = []
    for m in re.finditer(r"(?<![A-Za-z])([A-Z])\.([A-Z])\.(?=[ \-]|[A-Z][a-z])", text):
        out.append(_result(rule, m.start(), m.end(), m.group(0), f"{m.group(1)}. {m.group(2)}."))
    return out


_INORG_A = "sodium potassium calcium magnesium lithium ammonium barium zinc copper nickel cobalt iron aluminium aluminum silver".split()
_INORG_B = ("hydroxide chloride sulfate sulphate nitrate carbonate bicarbonate phosphate oxide sulfide "
            "bromide iodide fluoride acetate bisulfate peroxide permanganate").split()


def _inorganic_hyphen(text, rule, protected_spans=None):
    return _sub_handler(
        r"(?i)\b(" + "|".join(_INORG_A) + r")[-–](" + "|".join(_INORG_B) + r")(?= (?:solutions?|electrolytes?|aqueous|baths?|salts?|precipitate|powder|concentration|ions?)\b)",
        lambda m: f"{m.group(1)} {m.group(2)}", skip_refs=True)(text, rule, protected_spans)


def _spaced_hyphen_dash(text, rule, protected_spans=None):
    """resources - instead → resources—instead (closed em dash). Number ranges are left to the range rule."""
    if looks_like_reference(text):
        return []
    out = []
    for m in re.finditer(r"(?<=\S) +- +(?=\S)", text):
        left = text[:m.start()].split()[-1]
        right = text[m.end():].split()[0]
        if re.match(r"^[\d.]+", right) or (re.search(r"\d", left) and re.search(r"\d", right)):
            continue
        if re.match(r"^[A-Z][a-z]?\d*$", left) and re.match(r"^[A-Z][a-z]?\d*$", right):
            continue
        out.append(_result(rule, m.start(), m.end(), m.group(0), "—"))
    return out


def _range_unit_dash(text, rule, protected_spans=None):
    """70 mV - 150 mV → 70–150 mV."""
    return _sub_handler(
        rf"(?<![\w.])(\d+(?:\.\d+)?)[{THIN} ]?({_UNIT_WORD}) [-–] (\d+(?:\.\d+)?)[{THIN} ]?\2(?![\w/])",
        lambda m: f"{m.group(1)}–{m.group(3)}{THIN}{m.group(2)}", skip_refs=True)(text, rule, protected_spans)


def _negative_charge(text, rule, protected_spans=None):
    """Ca++ → Ca²⁺, S2- → S²⁻ (charge at the upper right)."""
    out = []
    sup = {"2": "²", "3": "³", "4": "⁴"}
    for m in re.finditer(r"(?<![A-Za-z0-9])((?:Ca|Mg|Cu|Zn|Fe|Ni|Co|Mn|Pb|Cd|Ba|Sr|Hg|Sn|S|O|Se))(\+\+|--|\d[+-])(?![\w+-])", text):
        el, ch = m.group(1), m.group(2)
        if ch == "++":
            new = "²⁺"
        elif ch == "--":
            new = "²⁻"
        else:
            new = sup[ch[0]] + ("⁺" if ch[1] == "+" else "⁻") if ch[0] in sup else None
        if new:
            out.append(_result(rule, m.start(), m.end(), m.group(0), el + new))
    return out


def _hydrate_dot(text, rule, protected_spans=None):
    return _sub_handler(r"(?<=[A-Za-z0-9\)])\.(?=\d*(?:H2O|H₂O)\b)",
                        lambda m: "·", skip_refs=True)(text, rule, protected_spans)


_METALS = ("iron copper nickel cobalt manganese chromium titanium vanadium lead tin mercury gold platinum "
           "palladium ruthenium iridium rhodium cerium uranium molybdenum tungsten sulfur sulphur phosphorus "
           "nitrogen chlorine bromine iodine carbon").split()


def _oxidation_state(text, rule, protected_spans=None):
    return _sub_handler(
        r"(?i)\b(" + "|".join(_METALS) + r"|[A-Z][a-z]?) \(((?:I{1,3}|IV|VI{0,3}|IX|X|0|[+−-]?\d))\)(?=[ ,.;]|$)",
        lambda m: f"{m.group(1)}({m.group(2)})" if re.fullmatch(r"I{1,3}|IV|VI{0,3}|IX|X", m.group(2)) else None,
        skip_refs=True)(text, rule, protected_spans)


_ISOTOPES = {"C14": "¹⁴C", "C13": "¹³C", "N15": "¹⁵N", "O18": "¹⁸O", "P32": "³²P", "S35": "³⁵S", "I125": "¹²⁵I",
             "I131": "¹³¹I", "H3": "³H", "U235": "²³⁵U", "U238": "²³⁸U", "Tc99": "⁹⁹Tc"}


def _isotope(text, rule, protected_spans=None):
    out = []
    for m in re.finditer(r"(?<![A-Za-z0-9])(" + "|".join(_ISOTOPES) + r")(?![A-Za-z0-9])", text):
        if m.group(1) in ("H3", "C13") and not re.search(r"label|isotope|NMR|enrich|tracer|decay|radio", text, re.I):
            continue
        out.append(_result(rule, m.start(), m.end(), m.group(1), _ISOTOPES[m.group(1)]))
    return out


_POLY = "styrene ethylene propylene vinyl acrylate methacrylate lactide glycol siloxane acetylene aniline pyrrole thiophene".split()


def _polymer(text, rule, protected_spans=None):
    return _sub_handler(r"\bpoly[ -](" + "|".join(_POLY) + r")\b", lambda m: "poly" + m.group(1),
                        skip_refs=True)(text, rule, protected_spans)


def _methyl(text, rule, protected_spans=None):
    return _sub_handler(r"(?<![A-Za-z])Me(Cl|Br|I|OH|NH2|CN)(?![a-z])", lambda m: "CH3" + m.group(1),
                        skip_refs=True)(text, rule, protected_spans)


_SYMBOL_NAMES = {
    "KCl": "potassium chloride", "NaCl": "sodium chloride", "NaOH": "sodium hydroxide",
    "KOH": "potassium hydroxide", "H2SO4": "sulfuric acid", "HCl": "hydrochloric acid",
    "HNO3": "nitric acid", "H3PO4": "phosphoric acid", "H2O2": "hydrogen peroxide",
    "Na2SO4": "sodium sulfate", "K2SO4": "potassium sulfate", "CuSO4": "copper sulfate",
    "NiSO4": "nickel sulfate", "CoSO4": "cobalt sulfate", "ZnSO4": "zinc sulfate", "FeCl3": "ferric chloride",
    "NaHCO3": "sodium bicarbonate", "Na2CO3": "sodium carbonate", "CaCl2": "calcium chloride",
    "MgCl2": "magnesium chloride", "NH4Cl": "ammonium chloride", "KNO3": "potassium nitrate",
    "NaNO3": "sodium nitrate", "TiO2": "titanium dioxide", "KHCO3": "potassium bicarbonate",
}


def _symbol_name(text, rule, protected_spans=None):
    """Spell out the name after the first use of a chemical symbol in the chapter."""
    if looks_like_reference(text):
        return []
    full = headings.document_text() or ""
    out = []
    for symbol, name in _SYMBOL_NAMES.items():
        m = re.search(r"(?<![A-Za-z0-9])" + re.escape(symbol) + r"(?![A-Za-z0-9a-z])", text)
        if not m or re.match(r"\s*\(" , text[m.end():]) or name in text.lower():
            continue
        if full:
            first = re.search(r"(?<![A-Za-z0-9])" + re.escape(symbol) + r"(?![A-Za-z0-9a-z])", full)
            where = full.find(text)
            if not first or where < 0 or not (where <= first.start() < where + len(text)):
                continue
            if re.search(re.escape(name), full[:first.start() + 80], re.I):
                continue
        out.append(_result(rule, m.start(), m.end(), symbol, f"{symbol} ({name})",
                           "Spell out the name after the first occurrence of a chemical symbol in the chapter."))
    return out


# ── Colon, comma, dates, references ───────────────────────────────────────

def _abstract_colon(text, rule, protected_spans=None):
    m = re.match(r"^\s*(Abstract):\s*$", text)
    return [_result(rule, m.start(1), m.end(), m.group(0).strip(), "Abstract")] if m else []


def _orcid_label(text, rule, protected_spans=None):
    out = []
    m = re.match(r"^\s*(?:ORCID ID|Orcid ID|ORCiD|Orcid|ORCID iD|ORCID id)\s*:?\s*(?=\S)", text)
    if m and m.group(0).strip().rstrip(":").strip() != "ORCID" or (m and not m.group(0).strip().endswith(":")):
        label = m.group(0)
        out.append(_result(rule, m.start(), m.end(), label, "ORCID: "))
    for m in re.finditer(r"([A-Z][A-Za-z.\- ]{2,40}?) (0000-\d{4}-\d{4}-\d{3}[\dX])", text):
        if text[:m.start()].rstrip().endswith("ORCID:") or True:
            out.append(_result(rule, m.start(1), m.end(1), m.group(1), m.group(1) + ":"))
    return out


def _email_label(text, rule, protected_spans=None):
    """Email: a, b → *Corresponding author: a; b"""
    m = re.match(r"^\s*E-?mail\s?:\s*(\S.*)$", text, re.I)
    if not m or "@" not in text or len(text) > 250:
        return []
    out = [_result(rule, m.start(), m.start(1), text[:m.start(1)], "*Corresponding author: ")]
    for s in re.finditer(r"(?<=\w),\s+(?=[\w.\-]+@)", text):
        out.append(_result(rule, s.start(), s.end(), s.group(0), "; "))
    return out


def _several_emails(text, rule, protected_spans=None):
    if not re.match(r"^\s*\*Corresponding author", text):
        return []
    return [_result(rule, s.start(), s.end(), s.group(0), "; ")
            for s in re.finditer(r"(?<=[A-Za-z]),\s+(?=[\w.\-]+@[\w.\-]+)", text)]


def _date_order(text, rule, protected_spans=None):
    """October 2, 2007 → 2 October 2007 (not for web 'accessed' dates)."""
    out = []
    for m in re.finditer(rf"\b({_MONTH_RE}) (\d{{1,2}}),? (\d{{4}})\b", text):
        if re.search(r"accessed\s*$", text[max(0, m.start() - 12):m.start()]):
            continue
        out.append(_result(rule, m.start(), m.end(), m.group(0), f"{m.group(2)} {m.group(1)} {m.group(3)}"))
    return out


def _weekday_comma(text, rule, protected_spans=None):
    return _sub_handler(rf"\b({'|'.join(_DAYS)}) (?=\d{{1,2}} (?:{_MONTH_RE}))", lambda m: m.group(1) + ", ",
                        skip_refs=True)(text, rule, protected_spans)


def _reference_parts(text, rule, protected_spans=None):
    """Chem. Rev. 2018; 118: 505-613 → Chem. Rev., 2018, 118, 505–613."""
    if not looks_like_reference(text):
        return []
    out = []
    m = re.search(r"(?<=[A-Za-z.]) ((?:19|20)\d\d); (\d+): (\d+|e\d+)(?:[-–](\d+))?(\.?)\s*$", text)
    if m:
        pages = m.group(3) + ("–" + m.group(4) if m.group(4) else "")
        out.append(_result(rule, m.start(), m.end(), m.group(0), f", {m.group(1)}, {m.group(2)}, {pages}."))
    return out


def _reference_pages(text, rule, protected_spans=None):
    """Page ranges in references take an en dash."""
    if not looks_like_reference(text):
        return []
    return [_result(rule, m.start(), m.end(), m.group(0), m.group(1) + "–" + m.group(2))
            for m in re.finditer(r"(?<=, )(\d+)-(\d+)(?=[.,]?\s*$|[.,] )", text)]


def _et_al(text, rule, protected_spans=None):
    out = []
    for m in re.finditer(r"\bet al\b(?!\.)", text):
        out.append(_result(rule, m.start(), m.end(), "et al", "et al."))
    for m in re.finditer(r"\bet al\.? (\d{1,3})(?=[ ,;.])", text):
        if not looks_like_reference(text):
            out.append(_result(rule, m.start(1), m.end(1), m.group(1), f"[{m.group(1)}]"))
    return out


def _label_period(text, rule, protected_spans=None):
    m = re.match(r"^\s*((?:Table|Figure)\s+\d+\.\d+)\.\s*$", text)
    return [_result(rule, m.start(1), m.end(1) + 1, m.group(1) + ".", m.group(1))] if m else []


# ── Time, numbers ─────────────────────────────────────────────────────────

_TIME = {"h": ("hour", "hours"), "min": ("minute", "minutes")}


def _time_in_text(text, rule, protected_spans=None):
    """Running text spells time out (8 h → 8 hours); short table cells keep h and min."""
    if looks_like_reference(text) or len(text.split()) < 6:
        return []
    out = []
    for m in re.finditer(rf"(?<![\w.\-–/])(\d+(?:\.\d+)?)[{THIN} ]?(h|min)(?![\w/·⁻−-])", text):
        if _protected(m.start(), m.end(), protected_spans or []) or re.search(r"[A-Za-z]\s*$", text[:m.start()]) and \
                text[max(0, m.start() - 1)] not in " (":
            continue
        one, many = _TIME[m.group(2)]
        word = one if m.group(1) == "1" else many
        out.append(_result(rule, m.start(), m.end(), m.group(0), f"{m.group(1)} {word}"))
    return out


def _table_time(text, rule, protected_spans=None):
    """5h → 5 h in a short table cell."""
    if looks_like_reference(text) or len(text.split()) >= 6:
        return []
    return _sub_handler(rf"(?<![\w.\-–/])(\d+(?:\.\d+)?)(h|min|s|d|wk|mo|yr)(?![\w/·⁻−-])",
                        lambda m: f"{m.group(1)}{THIN}{m.group(2)}")(text, rule, protected_spans)


def _million(text, rule, protected_spans=None):
    out = []
    for m in re.finditer(r"(?<![\w.,])(\d{1,3}(?:[,  ]\d{3}){2,3})(?![\d,])", text):
        digits = re.sub(r"[,  ]", "", m.group(1))
        if len(digits) < 7 or not digits.endswith("0000"):
            continue
        n = int(digits)
        scale, word = (10 ** 9, "billion") if n >= 10 ** 9 else (10 ** 6, "million")
        value = n / scale
        if len(digits.rstrip("0")) > 4:
            continue
        shown = ("%g" % round(value, 3))
        out.append(_result(rule, m.start(), m.end(), m.group(1), f"{shown} {word}"))
    return out


def _fold_words(text, rule, protected_spans=None):
    return _sub_handler(r"\b(two|three|four|five|six|seven|eight|nine|ten)-fold\b", lambda m: m.group(1) + "fold",
                        skip_refs=True)(text, rule, protected_spans)


_UNIT_VERB = r"(?:mmol|mol|mg|kg|g|mL|L|mV|V|mA|A|W|kW|J|kJ|Pa|kPa|MPa|cm|mm|m|nm|µm|min|h|K)"


def _unit_verb(text, rule, protected_spans=None):
    """12 kg are → 12 kg is."""
    return _sub_handler(rf"(?<![\w.])(\d+(?:\.\d+)?)[{THIN} ]?({_UNIT_VERB}) (are|were)\b",
                        lambda m: f"{m.group(1)}{THIN}{m.group(2)} {'is' if m.group(3) == 'are' else 'was'}",
                        skip_refs=True)(text, rule, protected_spans)


def _sentence_start_number(text, rule, protected_spans=None):
    """5 catalysts were tested. → Five catalysts were tested."""
    if not _plain_paragraph(text):
        return []
    out = []
    for m in re.finditer(r"(?:^|(?<=[.!?] ))(\d{1,2}) (?=[a-z]{3,})", text):
        nxt = re.match(r"[a-z]+", text[m.end():]).group(0)
        if re.fullmatch(_UNIT_VERB.strip("()?:") + "|M|mM|wt|vol|mol|at|times|fold|years|days|hours", nxt):
            continue
        word = _words(int(m.group(1)))
        out.append(_result(rule, m.start(1), m.end(1), m.group(1), word[0].upper() + word[1:]))
    return out


def _eq_callout(text, rule, protected_spans=None):
    return _sub_handler(r"(?<![(\w])\b(Eqs?\.) (\d+(?:\.\d+)?)(?![\d.)]|\))(?!\))",
                        lambda m: f"{m.group(1)} ({m.group(2)})", skip_refs=True)(text, rule, protected_spans)


def _eq_punctuation(text, rule, protected_spans=None):
    """A displayed chemical equation is not punctuated as text."""
    t = text.strip()
    if len(t) > 160 or not re.search(r"[,.;]$", t) or not re.search(r"→|⇌|⟶|->", t):
        return []
    if len(re.findall(r"\b[a-z]{4,}\b", t)) > 2:
        return []
    k = text.rstrip().rfind(t[-1])
    return [_result(rule, k - 1, k + 1, text[k - 1:k + 1], text[k - 1])]


def _missing_bracket(text, rule, protected_spans=None):
    if len(text) > 200 or not re.search(r"[=+±×]", text) or len(re.findall(r"\b[a-z]{4,}\b", text)) > 3:
        return []
    for o, c in ("()", "[]", "{}"):
        if text.count(o) != text.count(c):
            return [_result(rule, 0, len(text), text, "", f"AU: Possible missing closing bracket “{c}” in this equation. Please check.")]
    return []


def _edited_by(text, rule, protected_spans=None):
    m = re.match(r"^\s*(Editors?)\s*:?\s*$", text)
    return [_result(rule, m.start(1), m.end(), m.group(0).strip(), "Edited by")] if m else []


def _percent_basis(text, rule, protected_spans=None):
    return _query_handler(
        r"\b\d+(?:\.\d+)? ?% (?:HCl|NaOH|KOH|H2SO4|HNO3|H3PO4|NH3|NH4OH|H2O2|HF|HClO4|ethanol|methanol|acetic acid) ?(?=[a-z])",
        "Please specify the basis for “{match}” (w/v, v/v or w/w).",
        when=lambda t: not looks_like_reference(t) and not re.search(r"w/[vw]|v/v|wt|vol", t))(text, rule, protected_spans)


def _document_spelling(text, rule, protected_spans=None):
    """A word that is not a word but is one letter from a word used elsewhere in the chapter."""
    full = headings.document_text()
    if not full or looks_like_reference(text):
        return []
    from collections import Counter
    counts = _counts(full)
    out = []
    for m in re.finditer(r"\b[A-Za-z]{6,}\b", text):
        w = m.group(0)
        lw = w.lower()
        if counts[lw] > 1 or _is_word(lw) or any(c.isupper() for c in w[1:]):
            continue
        if re.search(r"[@/]", text[max(0, m.start() - 1):m.start()] + text[m.end():m.end() + 1]):
            continue
        near = [c for c, n in counts.items() if n >= 6 and len(lw) < len(c) <= len(lw) + 2 and len(c) >= 10
                and _is_subsequence(lw, c) and not c.startswith(lw)]
        near += [c for c, n in counts.items() if n >= 6 and len(c) == len(lw) and len(c) >= 7 and _swap(lw, c)]
        if len(near) == 1:
            fix = near[0].capitalize() if w[0].isupper() else near[0]
            out.append(_result(rule, m.start(), m.end(), w, fix, f"Possible spelling mistake: “{w}” → “{fix}”."))
    return out


@lru_cache(maxsize=4)
def _counts_cached(key):
    from collections import Counter
    return Counter(re.findall(r"[a-z]{4,}", key))


def _counts(full):
    return _counts_cached(full.lower())


def _is_subsequence(a, b):
    it = iter(b)
    return all(ch in it for ch in a)


def _swap(a, b):
    diffs = [i for i in range(len(a)) if a[i] != b[i]]
    return len(diffs) == 2 and diffs[1] == diffs[0] + 1 and a[diffs[0]] == b[diffs[1]] and a[diffs[1]] == b[diffs[0]]


def _close(a, b):
    """One edit, or two edits in a long word."""
    if _one_edit(a, b):
        return True
    if len(a) < 9 or a == b:
        return False
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1] <= 2


def _one_edit(a, b):
    if a == b:
        return False
    if len(a) == len(b):
        diffs = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diffs) == 1 or (len(diffs) == 2 and diffs[1] == diffs[0] + 1 and a[diffs[0]] == b[diffs[1]] and a[diffs[1]] == b[diffs[0]])
    if len(a) > len(b):
        a, b = b, a
    return any(a == b[:i] + b[i + 1:] for i in range(len(b)))


_STREET = re.compile(r"\b(?:Road|Rd|Street|St|Avenue|Ave|Lane|Block|District|Beilu|Nanlu|Dajie|Jie|Lu|Campus|Park|"
                     r"Building|Floor|Sector|Nagar|Post Box|P\.?O\.? Box)\b|^No\.?\s?\d|\d")
_INSTITUTION = re.compile(r"\b(?:University|Institute|Laboratory|Academy|Department|Division|College|School|Centre|Center|"
                          r"Faculty|Key Laboratory|Technology|Research|Hospital|Polytechnic|Council)\b")
_COUNTRY = re.compile(r"(?:India|China|Japan|Korea|Germany|France|Italy|Spain|UK|United Kingdom|USA|Canada|Australia|"
                      r"Singapore|Malaysia|Pakistan|Iran|Saudi Arabia|Egypt|Brazil|Netherlands|Sweden|Switzerland|"
                      r"Taiwan|Thailand|Vietnam|Qatar|Turkey|Poland|Portugal|Mexico|Russia|Norway|Denmark|Finland|"
                      r"Belgium|Austria|Ireland|New Zealand|South Africa|Hong Kong|Indonesia|Bangladesh)\.?$")


def _affiliation_address(text, rule, protected_spans=None):
    """Delete street, district and postal code; keep department, institution, city and country."""
    t = text.rstrip()
    if len(t) > 400 or not _INSTITUTION.search(t) or not _COUNTRY.search(t):
        return []
    lead = re.match(r"^\s*[0-9a-h]\s?", t).end() if re.match(r"^\s*[0-9a-h]\s?[A-Z]", t) else 0
    body = t[lead:]
    parts = [p.strip() for p in body.split(", ")]
    if len(parts) < 3:
        return []
    last_inst = max((i for i, p in enumerate(parts[:-1]) if _INSTITUTION.search(p)), default=None)
    if last_inst is None:
        return []
    postal = re.compile(r"(?<=[A-Za-z])[ ]\d{3}-\d{3,4}$|(?<=[A-Za-z])[ -]\d{5,6}$")
    tail, dropped = [], False
    for p in parts[last_inst + 1:-1]:
        clean = postal.sub("", p)
        if _STREET.search(clean) or not clean:
            dropped = True
            continue
        if clean != p:
            dropped = True
        tail.append(clean)
    if not dropped:
        return []
    city = tail[-1:] if len(tail) > 1 and dropped and any(_STREET.search(p) for p in parts[last_inst + 1:-1]) else tail
    kept = parts[:last_inst + 1] + city + [parts[-1]]
    if kept == parts:
        return []
    return [_result(rule, lead, len(t), body, ", ".join(kept),
                    "Affiliations: delete street and postal code; keep department, institution, city and country.")]


HANDLERS = {
    "WILEY_HEADING_NUMBER_PERIOD": _heading_number_period,
    "WILEY_AFTER_COLON": _after_colon,
    "WILEY_TRADE_NAME": _trade_names,
    "WILEY_GENUS_CAPITAL": _genus_capital,
    "WILEY_SOLIDUS_UNIT": _solidus_units,
    "WILEY_OPERATOR_SPACE": _operator_space,
    "WILEY_MOLECULE_COUNT": _molecule_count,
    "WILEY_REF_INITIALS": _reference_initials,
    "WILEY_INORGANIC_HYPHEN": _inorganic_hyphen,
    "WILEY_SPACED_HYPHEN_DASH": _spaced_hyphen_dash,
    "WILEY_RANGE_UNIT_DASH": _range_unit_dash,
    "WILEY_HYDRATE_DOT": _hydrate_dot,
    "WILEY_OXIDATION_STATE": _oxidation_state,
    "WILEY_ISOTOPE": _isotope,
    "WILEY_POLYMER": _polymer,
    "WILEY_METHYL": _methyl,
    "WILEY_SYMBOL_NAME": _symbol_name,
    "WILEY_ABSTRACT_COLON": _abstract_colon,
    "WILEY_ORCID_LABEL": _orcid_label,
    "WILEY_EMAIL_LABEL": _email_label,
    "WILEY_SEVERAL_EMAILS": _several_emails,
    "WILEY_DATE_ORDER": _date_order,
    "WILEY_WEEKDAY_COMMA": _weekday_comma,
    "WILEY_REF_PARTS": _reference_parts,
    "WILEY_REF_PAGES": _reference_pages,
    "WILEY_ET_AL": _et_al,
    "WILEY_LABEL_PERIOD": _label_period,
    "WILEY_TIME_TEXT": _time_in_text,
    "WILEY_TABLE_TIME": _table_time,
    "WILEY_MILLION": _million,
    "WILEY_FOLD_WORDS": _fold_words,
    "WILEY_UNIT_VERB": _unit_verb,
    "WILEY_SENTENCE_START_NUMBER": _sentence_start_number,
    "WILEY_EQ_CALLOUT": _eq_callout,
    "WILEY_EQ_PUNCTUATION": _eq_punctuation,
    "WILEY_AQ_MISSING_BRACKET": _missing_bracket,
    "WILEY_EDITED_BY": _edited_by,
    "WILEY_AQ_PERCENT_BASIS": _percent_basis,
    "WILEY_DOC_SPELLING": _document_spelling,
    "WILEY_AFFIL_ADDRESS": _affiliation_address,
}
