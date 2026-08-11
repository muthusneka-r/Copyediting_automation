import docx
from typing import Optional, List, Tuple
from journal_engine.dom import DocumentDOM, Paragraph, Run


def _parse_paragraph_revisions(p) -> Tuple[str, List[Run]]:
    """
    Parse paragraph to get the current/effective text and runs.
    Specifically:
    - Includes normal runs (<w:r>).
    - Includes inserted runs (<w:ins>/<w:r>).
    - Ignores deleted runs (<w:del>).
    """
    runs = []
    text_parts = []
    
    def _traverse(element):
        tag = element.tag.split('}')[-1]
        if tag == 'del':
            # Skip deleted text entirely
            return
            
        if tag == 'r':
            from docx.text.run import Run as DocxRun
            r_obj = DocxRun(element, p)
            if r_obj.text:
                runs.append(Run(
                    text=r_obj.text,
                    is_bold=r_obj.bold or False,
                    is_italic=r_obj.italic or False,
                    is_superscript=r_obj.font.superscript or False,
                    is_subscript=r_obj.font.subscript or False
                ))
                text_parts.append(r_obj.text)
            return

        for child in element:
            _traverse(child)

    _traverse(p._element)
    
    effective_text = "".join(text_parts)
    return effective_text, runs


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

        # ── 1. Body paragraphs ──────────────────────────────────────────────
        # We iterate the raw XML child order so that we get the exact
        # python-docx paragraph index needed for save_corrected_document.
        for p_idx, p in enumerate(self.doc.paragraphs):
            text, runs = _parse_paragraph_revisions(p)

            para = Paragraph(
                id=f"p_{uid}",
                style_name=p.style.name,
                text=text,
                runs=runs,
                source="body",
                docx_para_index=p_idx          # exact index for save
            )
            dom.raw_paragraphs.append(para)
            uid += 1

        # ── 2. Table cell paragraphs ─────────────────────────────────────────
        for tbl_idx, table in enumerate(self.doc.tables):
            for row_idx, row in enumerate(table.rows):
                for col_idx, cell in enumerate(row.cells):
                    for cp_idx, cp in enumerate(cell.paragraphs):
                        text, runs = _parse_paragraph_revisions(cp)
                        if not text.strip():
                            continue  # truly empty table cells are safe to skip

                        pid = f"p_{uid}"
                        source_tag = f"table:{tbl_idx}:r{row_idx}c{col_idx}"

                        para = Paragraph(
                            id=pid,
                            style_name=cp.style.name,
                            text=text,
                            runs=runs,
                            source=source_tag,
                            docx_para_index=None   # table cells tracked separately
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


def _write_runs_back(docx_p, dom_p: Paragraph):
    """
    Update runs in a python-docx paragraph from a DOM Paragraph in-place,
    preserving all original font properties.
    """
    dom_run_idx = 0
    for docx_run in docx_p.runs:
        if docx_run.text:
            if dom_run_idx < len(dom_p.runs):
                docx_run.text = dom_p.runs[dom_run_idx].text
                dom_run_idx += 1
            else:
                docx_run.text = ""
