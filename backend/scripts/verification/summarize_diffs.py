import json
import difflib

with open('scratch/diff_report.json', 'r', encoding='utf-8') as f:
    diffs = json.load(f)

with open('scratch/diff_summary.txt', 'w', encoding='utf-8') as out:
    for d in diffs:
        idx = d['idx']
        orig = d['orig']
        proc = d['proc']
        s = difflib.SequenceMatcher(None, orig, proc)
        changes = []
        for tag, i1, i2, j1, j2 in s.get_opcodes():
            if tag != 'equal':
                changes.append(f'[{tag}: "{orig[i1:i2]}" -> "{proc[j1:j2]}"]')
        out.write(f"Para {idx}: {' '.join(changes)}\n")

print("Saved diff summary to scratch/diff_summary.txt")
