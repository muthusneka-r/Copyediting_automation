import docx
import json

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

with open('scratch/diff_report.json', 'w', encoding='utf-8') as f:
    json.dump(diffs, f, indent=2, ensure_ascii=False)

print(f"Total diffs: {len(diffs)}")
