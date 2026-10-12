import docx
import difflib
import re

orig_path = 'reference materials/SI/JSD/JSD1455966_unedited.docx'
proc_path = 'output_reference/JSD1455966_final_processed.docx'

doc_orig = docx.Document(orig_path)
doc_proc = docx.Document(proc_path)

diffs = []
for i, (po, pp) in enumerate(zip(doc_orig.paragraphs, doc_proc.paragraphs)):
    to = po.text
    tp = pp.text
    if to != tp:
        diffs.append({
            'idx': i,
            'orig': to,
            'proc': tp
        })

print(f"Total paragraphs with differences: {len(diffs)} / {len(doc_orig.paragraphs)}\n")

for d in diffs:
    print(f"=== Paragraph {d['idx']} ===")
    print(f"ORIG: {d['orig']}")
    print(f"PROC: {d['proc']}\n")
