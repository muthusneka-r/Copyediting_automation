"""
Wiley checks that need the whole document: cited author names, figure and table
citation order, one-paragraph abstract and the chapter title.

Input is the list of paragraph texts in document order. Output uses the issue
format of the Word add-in. Every finding except the title is an author query.
"""
import re
import unicodedata

from journal_engine.wiley.text_rules import _title_case_heading

_TAG = re.compile(r"^\s*\{\|.*\|\}\s*$")
_REF_HEAD = re.compile(r"^\s*(?:\d+(?:\.\d+)*\.?\s+)?References\s*$", re.I)
_NAME = r"[A-Z][a-zà-öø-ÿ]+(?:[-'’][A-Z]?[a-zà-öø-ÿ]+)*"
_CITED = re.compile(rf"\b({_NAME})(?:\s+and\s+({_NAME})|\s+(et al\.?))\s*\[(\d{{1,3}})\]")
_CAPTION = re.compile(r"^\s*(Figure|Fig\.|Table)\s+(\d+)\.(\d+)[a-z]?[.:]?(?:\s+[A-Z(]|\s*$)")
_ITEM = r"\d+\.\d+(?:[a-z](?![a-z])|\([a-z]\))?"
_JOIN = r"(?:\s*(?:,|and|&|–|-|to)\s*)+"
# "Figure 2.1", "Figs. 2.2 and 2.3", "Figures 2.4–2.6"
_CITE = re.compile(rf"\b(Figures?|Figs?\.|Tables?)\s+({_ITEM}(?:{_JOIN}{_ITEM})*)")


class _Rule:
    rule_id = "WILEY_HEADING_TITLE_CASE"
    description = "Chapter title in title case."
    category = "Capitalization"
    severity = "Warning"
    auto_fix = True


def _issue(rule_id, index, original, message, start, corrected="", category="References"):
    return {
        "rule_id": rule_id, "category": category, "severity": "Warning", "message": message,
        "original": original, "corrected": corrected, "status": "Auto-fixed" if corrected else "Fail",
        "para_index": index, "global_para_index": index, "is_document_level": False,
        "char_start": start, "char_end": start + len(original),
    }


def _plain(word):
    return "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c)).lower()


def _split(paragraphs):
    """(index of the References heading, or len; {number: entry text})."""
    heads = [i for i, t in enumerate(paragraphs) if _REF_HEAD.match(t)]
    if not heads:
        return len(paragraphs), {}
    head, entries, position = heads[-1], {}, 0
    for text in paragraphs[head + 1:]:
        text = text.strip()
        if not text:
            continue
        if _TAG.match(text):
            break
        position += 1
        numbered = re.match(r"^\[?(\d{1,3})(?:\]|\.|\s)\s*(.+)$", text)
        entries[int(numbered.group(1)) if numbered else position] = numbered.group(2) if numbered else text
    return head, entries


def _surnames(entry):
    """Surnames in the author part of 'N. Wang and Q. Zhou, Journal, ...'."""
    # The list ends with the name after "and"; with no "and" there is one author.
    authors = re.match(r"^(.*?\s(?:and|&)\s[^,]+),", entry)
    part = authors.group(1) if authors else entry.split(",")[0]
    found = []
    for piece in re.split(r",|\sand\s|&", part):
        m = re.match(r"^\s*(?:[A-ZÀ-Þ]\.[\s-]*)+(\S.*?)\s*$", piece)
        if not m:
            return []          # not a list of initials and surnames: say nothing
        found.append(_plain(m.group(1).split()[-1]))
    return found


def _cited_names(paragraphs, head, entries):
    out = []
    for i, text in enumerate(paragraphs[:head]):
        for m in _CITED.finditer(text):
            first, second, et_al, number = m.groups()
            names = _surnames(entries.get(int(number), ""))
            if not names:
                continue
            # "et al." is wrong for a two-author work; a shortened entry may list just one.
            ok = names[0] == _plain(first) and (
                len(names) != 2 if et_al else names[1:] == [_plain(second)])
            if not ok:
                listed = " and ".join(n.title() for n in names[:2]) + (" et al." if len(names) > 2 else "")
                out.append(_issue(
                    "WILEY_AQ_CITED_NAMES", i, m.group(0),
                    f"AU: The text says “{m.group(0)}”, but reference [{number}] is by {listed}. "
                    "Please check the names and the citation number.", m.start()))
    return out


def _order(paragraphs, head):
    cited, captions = {}, {}
    for i, text in enumerate(paragraphs[:head]):
        caption = _CAPTION.match(text)
        if caption:
            captions.setdefault((caption.group(1)[0], int(caption.group(2)), int(caption.group(3))), i)
            continue
        for m in _CITE.finditer(text):
            previous = None
            for item in re.finditer(r"(\d+)\.(\d+)", m.group(2)):
                chapter, number = int(item.group(1)), int(item.group(2))
                between = m.group(2)[previous[2]:item.start()] if previous else ""
                first = number
                if previous and previous[0] == chapter and re.search(r"–|-|to", between):
                    first = previous[1] + 1          # a range cites everything inside it
                for n in range(first, number + 1):
                    cited.setdefault((m.group(1)[0], chapter, n), (i, m.group(0), m.start()))
                previous = (chapter, number, item.end())
    out, highest = [], {}
    label = {"F": "Figure", "T": "Table"}
    for (kind, chapter, number), (i, original, start) in sorted(cited.items(), key=lambda kv: (kv[1][0], kv[1][2])):
        top = highest.get((kind, chapter), 0)
        if number < top:
            out.append(_issue(
                "WILEY_AQ_CITATION_ORDER", i, original,
                f"AU: {label[kind]} {chapter}.{number} is first cited after {label[kind]} {chapter}.{top}. "
                "Please cite them in numerical order or renumber.", start))
        highest[(kind, chapter)] = max(top, number)
    for key, i in captions.items():
        if key not in cited:
            kind, chapter, number = key
            original = paragraphs[i].strip().split("\n")[0][:40].rstrip()
            out.append(_issue(
                "WILEY_AQ_NOT_CITED", i, original,
                f"AU: {label[kind]} {chapter}.{number} is not cited in the text. Please add a citation.", 0))
    return out


def _abstract(paragraphs):
    start = next((i for i, t in enumerate(paragraphs) if re.match(r"^\s*Abstract:?\s*$", t)), None)
    if start is None:
        return []
    body = []
    for i in range(start + 1, len(paragraphs)):
        text = paragraphs[i].strip()
        if re.match(r"^(?:key\s?words?\b|\d+(?:\.\d+)*\.?\s+\S)", text, re.I) or "Abstract-End" in text:
            break
        if text and not _TAG.match(text):
            body.append(i)
    else:
        return []
    if len(body) < 2:
        return []
    original = paragraphs[body[1]].strip()[:40].rstrip()
    return [_issue("WILEY_AQ_ABSTRACT", body[1], original,
                   "AU: The abstract should be one paragraph. May we combine these paragraphs?", 0,
                   category="Structure")]


def _chapter_title(paragraphs):
    front = [(i, t) for i, t in enumerate(paragraphs[:8]) if t.strip() and not _TAG.match(t)]
    if len(front) < 3 or not re.match(r"^\s*Chapter\s+\d+\s*$", front[0][1]):
        return []
    index, title = front[1]
    title = title.strip()
    if len(title) > 100 or title.endswith((".", ":", "?")):
        return []
    fixed = _title_case_heading("1.1 " + title, _Rule())
    if not fixed:
        return []
    start = paragraphs[index].index(title)
    return [_issue("WILEY_HEADING_TITLE_CASE", index, title, "Chapter title in title case.", start,
                   corrected=fixed[0].corrected, category="Capitalization")]


def _keyword_line(paragraphs):
    """Keywords typed on the line under "Keywords:"."""
    out = []
    for i, text in enumerate(paragraphs[:-1]):
        if not re.match(r"^\s*Key\s?words?\s*:?\s*$", text, re.I):
            continue
        j = next((k for k in range(i + 1, min(i + 4, len(paragraphs))) if paragraphs[k].strip()), None)
        if j is None:
            break
        line = paragraphs[j]
        items = [x.strip() for x in re.split(r"[,;]", line.strip().rstrip(".")) if x.strip()]
        if len(items) < 2 or any(len(x.split()) > 6 for x in items):
            break
        new = "; ".join(x[0].upper() + x[1:] if re.match(r"[a-z]+(?:[-\s]|$)", x) else x for x in items)
        if new != line.strip():
            out.append(_issue("WILEY_KEYWORDS", j, line.strip(),
                              "Keywords: capital first letter, separated by semicolons, no end period.",
                              line.index(line.strip()), corrected=new, category="Punctuation"))
    return out


def check_document(paragraphs):
    head, entries = _split(paragraphs)
    return (_chapter_title(paragraphs) + _abstract(paragraphs) + _keyword_line(paragraphs)
            + _cited_names(paragraphs, head, entries) + _order(paragraphs, head))
