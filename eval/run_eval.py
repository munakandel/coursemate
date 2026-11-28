"""
Stage 7: evaluate the full system through the API.
1. Start the backend (uvicorn main:app) and upload the course files.
2. From the eval folder run:  python run_eval.py
Writes results.csv and prints refusal accuracy, precision/recall/F1 and source hit rate.
Uses only the Python standard library.
"""
import csv
import json
import time
import urllib.request
from pathlib import Path

API = "http://localhost:8000"
HERE = Path(__file__).parent


def call(method, path, body=None, timeout=300):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def eval_conversation():
    """A fresh conversation with every ready file attached, so results don't depend
    on which files happen to be attached to the app's oldest conversation."""
    file_ids = [f["file_id"] for f in call("GET", "/files")["files"] if f["status"] == "ready"]
    if not file_ids:
        raise SystemExit("No ready files. Upload the course files through the app first.")
    conversation = call("POST", "/conversations", {"title": f"Eval {time.strftime('%Y-%m-%d %H:%M')}"})
    call("PUT", f"/conversations/{conversation['id']}/files", {"file_ids": file_ids})
    print(f"Evaluating in {conversation['id']} with {len(file_ids)} files\n")
    return conversation["id"]


CONVERSATION_ID = eval_conversation()


def ask(question):
    return call("POST", "/ask", {"question": question, "conversation_id": CONVERSATION_ID})


rows = list(csv.DictReader(open(HERE / "test_questions.csv", encoding="utf-8")))
results = []
for i, r in enumerate(rows, 1):
    start = time.time()
    resp = ask(r["question"])
    secs = round(time.time() - start, 1)
    sources = [c["source"] for c in resp.get("cards", [])]
    exp = r.get("expected_source", "").strip()
    results.append({
        "question": r["question"],
        "in_content": r["in_content"].strip().lower() == "yes",
        "answered": resp["answerable"],
        "num_cards": len(sources),
        # expected_source is a file name; any page of that file counts as a hit
        # (slides are built up over several PDF pages, so exact pages are unreliable)
        "source_hit": any(s.startswith(exp) for s in sources) if (exp and resp["answerable"]) else "",
        "seconds": secs,
        "cards": " || ".join(f"{c['front']}: {c['back']} [{c['source']}]" for c in resp.get("cards", [])),
    })
    print(f"[{i}/{len(rows)}] {'ANSWER' if resp['answerable'] else 'REFUSE'} ({secs}s) {r['question']}")

with open(HERE / "results.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.DictWriter(f, fieldnames=results[0].keys())
    w.writeheader()
    w.writerows(results)

# "positive" = the system answers. A correct answer = in-content question answered.
tp = sum(r["in_content"] and r["answered"] for r in results)
fp = sum((not r["in_content"]) and r["answered"] for r in results)
fn = sum(r["in_content"] and not r["answered"] for r in results)
tn = sum((not r["in_content"]) and not r["answered"] for r in results)
precision = tp / (tp + fp) if tp + fp else 0
recall = tp / (tp + fn) if tp + fn else 0
f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
hits = [r["source_hit"] for r in results if r["source_hit"] != ""]
print("\n=== Results ===")
print(f"Accuracy (answer vs refuse): {(tp + tn) / len(results):.0%}")
print(f"Answered in-content: {tp}/{tp + fn}   Wrongly answered out-of-content: {fp}/{fp + tn}")
print(f"Precision {precision:.2f}  Recall {recall:.2f}  F1 {f1:.2f}")
if hits:
    print(f"Expected source among the cards: {sum(hits)}/{len(hits)} ({sum(hits) / len(hits):.0%})")
print(f"Average response time: {sum(r['seconds'] for r in results) / len(results):.1f}s")
print("Per-question details saved to eval/results.csv (use the 'cards' column for faithfulness scoring)")