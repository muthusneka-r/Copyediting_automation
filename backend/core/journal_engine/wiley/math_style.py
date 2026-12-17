"""
Roman/italic styling inside Word equations (OMML), per ACT v6.9.1 §14.1, the
project style sheet and reviewer feedback. Text rules cannot reach equations, so
this works on the OOXML returned by Range.getOoxml() (or a .docx part).

Upright: chemical symbols and formulae, state symbols, the electron e, words and
abbreviations, multi-letter and most single-letter sub/superscripts, capital Greek.
Italic (left as typed): single-letter variables, running indices, lowercase Greek.
A full stop used as a product sign between letters becomes a mid dot.
"""
import copy
import re
import unicodedata

from lxml import etree

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _m(tag):
    return f"{{{M}}}{tag}"


_ELEMENTS = set("""H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn
Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu
Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu""".split())
_WORDS = {
    "rate", "sin", "cos", "tan", "log", "ln", "exp", "max", "min", "lim", "det", "const",
    "cell", "anode", "cathode", "total", "eff", "app", "red", "ox", "eq", "ref", "avg",
}
_STATES = {"aq", "s", "l", "g"}
_ITALIC_INDICES = {"i", "j", "k", "n", "m", "x", "y", "z", "P", "V", "T"}
_ARROWS = "→⇌⟶↔⇄"
# ƞ (U+019E) is often typed for the Greek eta.
_LETTERS = re.compile(r"[A-Za-zΑ-Ωα-ωƞ]+")


def _formula(token):
    """Element symbols making up `token`, or None if it is not a formula."""
    parts, i = [], 0
    while i < len(token):
        if token[i:i + 2] in _ELEMENTS and len(token[i:i + 2]) == 2:
            parts.append(token[i:i + 2])
            i += 2
        elif token[i] in _ELEMENTS:
            parts.append(token[i])
            i += 1
        else:
            return None
    return parts


def _plain(text):
    """Fold mathematical-alphanumeric letters (𝐹, 𝑒) to ordinary letters for classification."""
    return "".join(
        unicodedata.normalize("NFKC", c) if 0x1D400 <= ord(c) <= 0x1D7FF else c for c in text
    )


def _script_position(run, root):
    node = run.getparent()
    while node is not None and node is not root:
        if node.tag in (_m("sub"), _m("sup")):
            return True
        node = node.getparent()
    return False


def _followed_by_subscript(run):
    parent = run.getparent()
    if parent.tag != _m("e"):
        return False
    holder = parent.getparent()
    sub = holder.find(_m("sub")) if holder.tag in (_m("sSub"), _m("sSubSup")) else None
    return sub is not None and "".join(sub.itertext()).strip().isdigit()


def _is_reaction(text):
    if not any(a in text for a in _ARROWS):
        return False
    for token in _LETTERS.findall(text):
        parts = _formula(token)
        if parts and any(len(p) == 2 for p in parts):
            return True
    return bool(re.search(r"e[−\-⁻]|OH|H2", text))


def _upright_flags(text, in_script, reaction, before_subscript):
    """One boolean per character: True where it must be set roman."""
    flags = [False] * len(text)
    for match in _LETTERS.finditer(text):
        token, start = match.group(0), match.start()
        mark = start
        parts = _formula(token)
        chemical = parts is not None and (
            reaction or before_subscript or any(len(p) == 2 for p in parts))
        if all("Α" <= c <= "Ω" for c in token):
            roman = True
        elif any("α" <= c <= "ω" or c == "ƞ" for c in token):
            roman = False
        elif reaction and len(token) > 1 and token[0] in "nxz" and (
                token[1:] == "e" or _formula(token[1:])):
            mark, roman = start + 1, True          # "ne" = italic n + roman e
        elif in_script:
            roman = len(token) > 1 or token not in _ITALIC_INDICES
        elif reaction:
            roman = chemical or token in _STATES or token in ("e", "M")
        else:
            roman = token.lower() in _WORDS or (len(token) > 1 and chemical)
        if roman:
            for i in range(mark, match.end()):
                flags[i] = True
        for i in range(start, match.end()):
            if "Α" <= text[i] <= "Ω":          # capital Greek stays roman inside ΔG too
                flags[i] = True
    return flags


def _already_upright(run):
    rpr = run.find(_m("rPr"))
    if rpr is None:
        return False
    if rpr.find(_m("nor")) is not None:
        return True
    sty = rpr.find(_m("sty"))
    return sty is not None and sty.get(_m("val")) in ("p", "b")


def _set_upright(run):
    rpr = run.find(_m("rPr"))
    if rpr is None:
        rpr = etree.Element(_m("rPr"))
        run.insert(0, rpr)
    sty = rpr.find(_m("sty"))
    if sty is None:
        sty = etree.Element(_m("sty"))
        # Schema order inside m:rPr: lit, scr, sty, brk, aln.
        after = [c for c in rpr if c.tag in (_m("brk"), _m("aln"))]
        if after:
            after[0].addprevious(sty)
        else:
            rpr.append(sty)
    # bold italic stays bold, loses italic
    sty.set(_m("val"), "b" if sty.get(_m("val")) == "bi" else "p")


def _set_text(run, text):
    nodes = run.findall(_m("t"))
    nodes[0].text = text
    if text != text.strip():
        nodes[0].set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    for extra in nodes[1:]:
        run.remove(extra)


def _run_text(run):
    return "".join(t.text or "" for t in run.findall(_m("t")))


def _sibling_groups(equation):
    """Adjacent m:r siblings, so a formula split over runs ("M" + "n") is read whole."""
    for parent in equation.iter():
        group = []
        for child in parent:
            if child.tag == _m("r") and child.find(_m("t")) is not None:
                group.append(child)
            elif group:
                yield group
                group = []
        if group:
            yield group


def _equation_text(equation):
    return _plain("".join(t.text or "" for t in equation.iter(_m("t"))))


def _queries(equation, text):
    """"Mn^{n+} + ne → M": the product is probably Mn — ask, do not change."""
    if not _is_reaction(text):
        return []
    arrow = max(text.find(a) for a in _ARROWS)
    left, right = text[:arrow], text[arrow + 1:]
    if not re.search(r"(?<![A-Za-z])M(?![a-z])(?!n\d)", right):
        return []
    for token in re.findall(r"M[a-z]", left):
        if token in _ELEMENTS:
            return [f"AU: Please check whether “M” should be “{token}” in this equation."]
    return []


def _fix_equation(equation):
    text = _equation_text(equation)
    reaction = _is_reaction(text)
    roman, dots = [], 0

    for group in list(_sibling_groups(equation)):
        texts = [_run_text(r) for r in group]
        joined = _plain("".join(texts))
        # NFKC is one-to-one for math alphanumerics, so offsets still line up.
        flags = _upright_flags(
            joined, _script_position(group[0], equation), reaction,
            _followed_by_subscript(group[-1]))
        dot_at = {m.start() for m in re.finditer(
            r"(?<=[A-Za-zΑ-ω𝐴-𝜛])\.(?=[A-Za-zΑ-ω𝐴-𝜛])", "".join(texts))}

        offset = 0
        for run, run_text in zip(group, texts):
            length = len(run_text)
            run_flags = flags[offset:offset + length]
            chars = list(run_text)
            for i in range(length):
                if offset + i in dot_at:
                    chars[i] = "·"
                    dots += 1
            new_text = "".join(chars)
            offset += length

            if _already_upright(run) or not any(run_flags):
                if new_text != run_text:
                    _set_text(run, new_text)
                continue

            # Split the run where the style changes.
            pieces, start = [], 0
            for i in range(1, length + 1):
                if i == length or run_flags[i] != run_flags[start]:
                    pieces.append((new_text[start:i], run_flags[start]))
                    start = i
            anchor = run
            template = copy.deepcopy(run)
            for n, (piece, upright) in enumerate(pieces):
                target = run if n == 0 else copy.deepcopy(template)
                if upright:
                    piece = _plain(piece)
                    _set_upright(target)
                    roman.append(piece)
                _set_text(target, piece)
                if n:
                    anchor.addnext(target)
                    anchor = target

    changes = []
    if roman:
        changes.append("Set in roman: " + ", ".join(dict.fromkeys(roman)))
    if dots:
        changes.append("Full stop used as a product sign changed to a mid dot (·)")
    return changes, _queries(equation, text)


def _segments(equation):
    """[[text, italic], ...] for the before/after preview in the add-in."""
    out = []
    for run in equation.iter(_m("r")):
        text = _run_text(run)
        if not text:
            continue
        shown = _plain(text)
        italic = not _already_upright(run)
        if out and out[-1][1] == italic:
            out[-1][0] += shown
        else:
            out.append([shown, italic])
    return out


def fix_ooxml(ooxml: str) -> dict:
    """Return {"ooxml", "changes": [{"equation", "changes"}], "queries": [str]}."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    root = etree.fromstring(ooxml.encode("utf-8"), parser)
    report, queries = [], []
    for equation in root.iter(_m("oMath")):
        before = _equation_text(equation)
        shown = _segments(equation)
        changes, asks = _fix_equation(equation)
        if changes:
            report.append({"equation": before, "changes": changes,
                           "before": shown, "after": _segments(equation)})
        queries.extend(asks)
    # Keep the XML declaration and processing instructions that Word sent.
    fixed = etree.tostring(root.getroottree(), encoding="UTF-8", xml_declaration=True,
                           standalone=True).decode("utf-8") if report else ooxml
    return {"ooxml": fixed, "changes": report, "queries": queries}
