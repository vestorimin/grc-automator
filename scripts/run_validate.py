"""Run rmit_summaries.validate() against parser output."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rmit_summaries import validate, SUMMARIES, SECTION_COUNTS, G_CLAUSES

clauses = json.loads(Path(r"C:\Users\khesv\AppData\Local\Temp\opencode\rmit_clauses.json").read_text(encoding="utf-8"))
clause_ids = [c["clause_id"] for c in clauses]
types = {c["clause_id"]: c["type"] for c in clauses}

problems = validate(clause_ids, types)
print(f"Summaries written: {len(SUMMARIES)}")
print(f"Parser clauses:    {len(clauses)}")
print(f"Expected total:    {sum(SECTION_COUNTS.values())}")
print(f"G-clauses expected: {len(G_CLAUSES)}, parser G count: {sum(1 for t in types.values() if t == 'G')}")
if problems:
    print("PROBLEMS:")
    for p in problems:
        print("  -", p)
else:
    print("VALIDATION PASSED: zero problems.")