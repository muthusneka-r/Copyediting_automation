import re
import docx
from typing import Optional, List, Tuple
from journal_engine.dom import DocumentDOM, Paragraph, Run


def _parse_paragraph_revisions(p) -> Tuple[str, List[Run], List[int]]:
    """
    Parse paragraph to get the current/effective text and runs.
    Specifically:
    - Includes normal runs (<w:r>).
    - Includes inserted runs (<w:ins>/<w:r>).
    - Ignores deleted runs (<w:del>).
    """
    runs = []
    text_parts = []
    
    # We map characters to original source runs to allow validation.
    # source_map[char_index] = run_index
    source_map = []
    
    def _traverse(element):
        tag = element.tag.split('}')[-1]
        
        # Non-text structural boundaries that should separate words
        if tag in ('oMath', 'hyperlink', 'fldSimple', 'fldChar'):
            # Explicit boundary marker BEFORE element
            runs.append(Run(
                text=" ",
                is_protected=True,
                node_type='boundary'
            ))
            text_parts.append(" ")
            source_map.append(len(runs) - 1)

            if tag == 'oMath':
                # Extract math text manually because DocxRun.text ignores m:t
                math_text_parts = []
                for t_node in element.xpath('.//m:t', namespaces={'m': 'http://schemas.openxmlformats.org/officeDocument/2006/math'}):
                    if t_node.text:
                        math_text_parts.append(t_node.text)
                math_str = "".join(math_text_parts)
                
                if math_str:
                    runs.append(Run(
                        text=math_str,
                        is_protected=True, # Protect math text from spelling checks
                        node_type='m:oMath'
                    ))
                    text_parts.append(math_str)
                    # Map these characters to the newly appended run
                    source_map.extend([len(runs) - 1] * len(math_str))
            else:
                # Traverse into hyperlinks and fields to get their child runs
                for child in element:
                    _traverse(child)
            
            # Explicit boundary marker AFTER element
            runs.append(Run(
                text=" ",
                is_protected=True,
                node_type='boundary'
            ))
            text_parts.append(" ")
            source_map.append(len(runs) - 1)
            return

        if tag == 'del':
            # Skip deleted text entirely
            return
            
        if tag == 'r':
            # This matches w:r. (m:r is inside oMath which we handled above).
            from docx.text.run import Run as DocxRun
            r_obj = DocxRun(element, p)
            if r_obj.text:
                runs.append(Run(
                    text=r_obj.text,
                    is_bold=r_obj.bold or False,
                    is_italic=r_obj.italic or False,
                    is_superscript=r_obj.font.superscript or False,
                    is_subscript=r_obj.font.subscript or False,
                    node_type='w:r'
                ))
                start_idx = len("".join(text_parts))
                text_parts.append(r_obj.text)
                source_map.extend([len(runs) - 1] * len(r_obj.text))
            return

        for child in element:
            _traverse(child)

    _traverse(p._element)
    
    effective_text = "".join(text_parts)
    return effective_text, runs, source_map


class DocxParser:
    def __init__(self, file_path: str):
        self.file_path = file_path
        self.doc = docx.Document(file_path)
        # Map: paragraph id -> (table_obj, row, col, cell_para_index)
        # used so save_corrected_document can write table cell text back
        self._table_cell_map: dict = {}

    def parse(self) -> DocumentDOM:
        """
        Parse the DOCX into the internal DocumentDOM structure.

        Covers:
        - All body paragraphs (including whitespace-only ones that may
          be relevant to spacing rules)
        - All table cell paragraphs
        """
        dom = DocumentDOM()
        uid = 0  # monotonic counter for unique paragraph IDs

        # ── 0. Core Document Properties (Metadata) ─────────────────────────
        try:
            core_props = self.doc.core_properties
            if core_props:
                dom.document_metadata = {
                    "title": getattr(core_props, "title", None) or "",
                    "author": getattr(core_props, "author", None) or "",
                    "subject": getattr(core_props, "subject", None) or "",
                    "keywords": getattr(core_props, "keywords", None) or "",
                    "comments": getattr(core_props, "comments", None) or "",
                    "category": getattr(core_props, "category", None) or "",
                }
                # Pre-populate front_matter fields if available from metadata
                if dom.document_metadata.get("keywords") and not dom.front_matter.keywords:
                    kw_raw = dom.document_metadata["keywords"]
                    dom.front_matter.keywords = [k.strip() for k in re.split(r'[,;]', kw_raw) if k.strip()]
                if not dom.front_matter.abstract:
                    subj = dom.document_metadata.get("subject", "").strip()
                    comm = dom.document_metadata.get("comments", "").strip()
                    if subj and len(subj.split()) >= 15:
                        dom.front_matter.abstract = subj
                    elif comm and len(comm.split()) >= 15:
                        dom.front_matter.abstract = comm
        except Exception:
            pass

        # ── 1. Body paragraphs ──────────────────────────────────────────────
        # We iterate the raw XML child order so that we get the exact
        # python-docx paragraph index needed for save_corrected_document.
        for p_idx, p in enumerate(self.doc.paragraphs):
            text, runs, source_map = _parse_paragraph_revisions(p)
            style_name = p.style.name if p.style and p.style.name else ""
            style_low = style_name.lower()
            is_list = False
            if "list" in style_low or "bullet" in style_low:
                is_list = True
            elif hasattr(p, "_p") and p._p.pPr is not None and getattr(p._p.pPr, "numPr", None) is not None:
                is_list = True
            elif re.match(r'^\s*(?:[•–\-\*]|\d+\.|\([0-9a-zA-Z]+\))\s+', text):
                is_list = True

            para = Paragraph(
                id=f"p_{uid}",
                style_name=style_name,
                text=text,
                runs=runs,
                is_list_item=is_list,
                source="body",
                docx_para_index=p_idx,
                source_map=source_map
            )
            dom.raw_paragraphs.append(para)
            uid += 1

        # ── 2. Table cell paragraphs ─────────────────────────────────────────
        for tbl_idx, table in enumerate(self.doc.tables):
            for row_idx, row in enumerate(table.rows):
                trPr = row._tr.find('{http://schemas.openxmlformats.org/wordprocessingml/2006/main}trPr')
                is_row_header = False
                if trPr is not None:
                    is_row_header = any(child.tag.endswith('tblHeader') for child in trPr)

                for col_idx, cell in enumerate(row.cells):
                    for cp_idx, cp in enumerate(cell.paragraphs):
                        text, runs, source_map = _parse_paragraph_revisions(cp)
                        if not text.strip():
                            continue  # truly empty table cells are safe to skip

                        pid = f"p_{uid}"
                        source_tag = f"table:{tbl_idx}:r{row_idx}c{col_idx}"
                        style_name = cp.style.name if cp.style and cp.style.name else ""
                        is_head_style = any(k in style_name.lower() for k in ("table header", "table head", "header"))
                        is_cell_heading = is_row_header or is_head_style

                        para = Paragraph(
                            id=pid,
                            style_name=style_name,
                            text=text,
                            runs=runs,
                            is_heading=is_cell_heading,
                            source=source_tag,
                            docx_para_index=cp_idx,
                            source_map=source_map
                        )
                        dom.raw_paragraphs.append(para)

                        # Store reference so we can write back during save
                        self._table_cell_map[pid] = (table, row_idx, col_idx, cp_idx)
                        uid += 1

        return dom

    def save_corrected_document(self, dom: DocumentDOM, output_path: str):
        """Write modified text back into the python-docx Document and save."""
        for dom_p in dom.raw_paragraphs:

            if dom_p.source == "body" and dom_p.docx_para_index is not None:
                # ── Body paragraph: look up by stored exact index ──────────
                docx_p = self.doc.paragraphs[dom_p.docx_para_index]

                # Apply heading style if detected
                if dom_p.is_heading and dom_p.heading_level:
                    try:
                        docx_p.style = f'Heading {dom_p.heading_level}'
                    except KeyError:
                        pass

                _write_runs_back(docx_p, dom_p)

            elif dom_p.id in self._table_cell_map:
                # ── Table cell paragraph ──────────────────────────────────
                table, row_idx, col_idx, cp_idx = self._table_cell_map[dom_p.id]
                docx_cell_p = table.rows[row_idx].cells[col_idx].paragraphs[cp_idx]
                _write_runs_back(docx_cell_p, dom_p)

        self.doc.save(output_path)


def _collect_wr_elements(docx_p):
    """
    Collect all w:r XML elements from a paragraph in document order,
    including those nested inside w:hyperlink and w:ins elements,
    but excluding any w:r elements that are direct children of w:del.

    python-docx's .runs property only returns w:r elements that are
    *direct* children of the paragraph element (w:p).  Runs that live
    inside a w:hyperlink wrapper are therefore invisible to .runs, which
    causes an index mismatch when the DOM's real_dom_runs list (built by
    _parse_paragraph_revisions, which *does* traverse into hyperlinks) is
    zipped against docx_p.runs.

    By walking the raw XML we get the same set of w:r elements that the
    parser saw, giving a true 1-to-1 mapping.
    """
    from lxml import etree

    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    TAG_R   = f"{{{W_NS}}}r"
    TAG_DEL = f"{{{W_NS}}}del"

    result = []

    def _walk(element):
        # Never descend into deleted-text wrappers
        if element.tag == TAG_DEL:
            return
        if element.tag == TAG_R:
            result.append(element)
            return          # w:r elements are leaf nodes for our purposes
        for child in element:
            _walk(child)

    _walk(docx_p._element)
    return result


def _write_runs_back(docx_p, dom_p: Paragraph):
    """
    Update runs in a python-docx paragraph from a DOM Paragraph in-place,
    preserving all original font properties.

    The DOM may contain virtual 'boundary' and 'm:oMath' runs that were
    inserted by the parser but have no corresponding w:r XML element.
    We skip those so that we never write math/boundary placeholder text
    back into a real Word run.

    We iterate the raw XML w:r elements (via _collect_wr_elements) rather
    than docx_p.runs so that runs nested inside w:hyperlink wrappers are
    included in the mapping.  python-docx's .runs property omits those,
    which was causing URL text to be written onto the wrong run slot and
    duplicated in the output.
    """
    from docx.oxml.ns import qn
    from docx.text.run import Run as DocxRun

    # Build a list of DOM runs that correspond to real DOCX w:r elements
    real_dom_runs = [
        r for r in dom_p.runs
        if r.node_type not in ("boundary", "m:oMath")
    ]

    if not real_dom_runs:
        return

    # Collect all w:r XML elements in document order (including hyperlink children)
    wr_elements = _collect_wr_elements(docx_p)

    W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    dom_run_idx = 0
    for wr_el in wr_elements:
        # Wrap the raw element so we can read/write .text via python-docx
        run_obj = DocxRun(wr_el, docx_p._element)
        if run_obj.text:  # only touch runs that carry visible text
            if dom_run_idx < len(real_dom_runs):
                new_text = real_dom_runs[dom_run_idx].text
                if run_obj.text != new_text:
                    # Preserve any w:lastRenderedPageBreak elements if present in the run
                    lpbs = wr_el.findall(f"{{{W_NS}}}lastRenderedPageBreak")
                    run_obj.text = new_text
                    if lpbs:
                        t_el = wr_el.find(f"{{{W_NS}}}t")
                        if t_el is not None:
                            t_idx = list(wr_el).index(t_el)
                            for lpb_el in lpbs:
                                wr_el.insert(t_idx, lpb_el)
                dom_run_idx += 1
            else:
                # More real w:r elements than DOM runs — clear the surplus
                if run_obj.text != "":
                    run_obj.text = ""

