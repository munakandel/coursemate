"""
Stage 3: choose RELEVANCE_THRESHOLD using your test questions (no LLM needed, runs fast).
Upload the course files first (through the app), then from the backend folder run:
    python ../eval/tune_threshold.py
It prints the best similarity of every question and the cutoff that best separates
in-content from out-of-content questions. Put that value in backend/config.py.
"""
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
import retriever  # noqa: E402

rows = list(csv.DictReader(open(Path(__file__).parent / "test_questions.csv", encoding="utf-8")))
scored = []
for r in rows:
    hits = retriever.search(r["question"], k=1)
    best = hits[0]["similarity"] if hits else 0.0
    scored.append((best, r["in_content"].strip().lower() == "yes", r["question"]))

print(f"{'best_sim':>8}  in_content  question")
for s, inc, q in sorted(scored, reverse=True):
    print(f"{s:8.3f}  {'yes' if inc else 'no ':>10}  {q}")

best_t, best_acc = None, -1
for t in [x / 100 for x in range(10, 91)]:
    acc = sum((s >= t) == inc for s, inc, _ in scored) / len(scored)
    if acc > best_acc:
        best_t, best_acc = t, acc
print(f"\nBest threshold: {best_t:.2f}  (correctly separates {best_acc:.0%} of questions)")
