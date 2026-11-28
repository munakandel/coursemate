"""
Compare embedding models on the demo lectures (no LLM needed).

    cd backend
    python ../eval/compare_embeddings.py all-MiniLM-L6-v2 BAAI/bge-small-en-v1.5

For each model it indexes demo_files/ into a temporary folder and reports, using
eval/demo_questions.csv:
  - hit@1 / hit@5: the expected lecture is the top result / among the top 5
  - refusal: the best threshold separating in-content from off-topic questions,
    how many questions it classifies correctly, and the gap between the two groups
"""
import csv
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
from coursemate import config  # noqa: E402
from coursemate.rag import ingest  # noqa: E402
from coursemate.rag import retriever  # noqa: E402

QUERY_PREFIXES = {name: p["query_prefix"] for name, p in config.EMBEDDING_PROFILES.items()
                  if p["query_prefix"]}


def check_keywords(rows, chunks_by_file):
    for r in rows:
        if r["in_content"] == "yes":
            text = " ".join(chunks_by_file[r["expected_file"]]).lower()
            assert r["keyword"].lower() in text, f"{r['keyword']!r} not in {r['expected_file']}"


def evaluate(model, prefix, rows, files, tmp):
    config.EMBED_MODEL, config.EMBED_QUERY_PREFIX = model, prefix
    config.CHROMA_DIR = tmp / f"chroma_{len(list(tmp.iterdir()))}"
    retriever._model = retriever._collection = None
    retriever._lexical_cache.clear()
    ids = {}
    for f in files:
        ids[f.name] = f.stem[:2]
        retriever.add_chunks(ids[f.name], ingest.make_chunks(f))
    hit1 = hit5 = 0
    scores = []
    for r in rows:
        hits = retriever.search(r["question"], k=5, file_ids=list(ids.values()))
        best = retriever.best_similarity(hits)
        scores.append((best, r["in_content"] == "yes"))
        if r["in_content"] == "yes":
            sources = [h["source"].split(",")[0] for h in hits]
            # source labels use the stored file name; map back via the id prefix
            files_found = [s for s in sources]
            hit1 += bool(files_found) and files_found[0] == r["expected_file"]
            hit5 += r["expected_file"] in files_found
    n_in = sum(1 for r in rows if r["in_content"] == "yes")
    best_t, best_acc = 0, -1
    for t in [x / 1000 for x in range(100, 950, 5)]:
        acc = sum((s >= t) == inc for s, inc in scores)
        if acc > best_acc:
            best_t, best_acc = t, acc
    ins = sorted(s for s, inc in scores if inc)
    outs = sorted(s for s, inc in scores if not inc)
    return {"model": model + (" +prefix" if prefix else ""), "hit1": f"{hit1}/{n_in}", "hit5": f"{hit5}/{n_in}",
            "threshold": best_t, "classified": f"{best_acc}/{len(rows)}",
            "lowest_in": round(ins[0], 3), "highest_out": round(outs[-1], 3)}


def main(models):
    rows = list(csv.DictReader(open(ROOT / "eval" / "demo_questions.csv", encoding="utf-8")))
    files = sorted((ROOT / "demo_files").glob("*.pdf"))
    check_keywords(rows, {f.name: [c["text"] for c in ingest.make_chunks(f)] for f in files})
    tmp = pathlib.Path(tempfile.mkdtemp())
    results = []
    for model in models:
        results.append(evaluate(model, "", rows, files, tmp))
        if model in QUERY_PREFIXES:
            results.append(evaluate(model, QUERY_PREFIXES[model], rows, files, tmp))
    print(f"\n{'model':45} {'hit@1':>6} {'hit@5':>6} {'thresh':>7} {'refusal ok':>10} {'lowest in':>9} {'highest out':>11}")
    for r in results:
        print(f"{r['model']:45} {r['hit1']:>6} {r['hit5']:>6} {r['threshold']:>7} {r['classified']:>10} "
              f"{r['lowest_in']:>9} {r['highest_out']:>11}")


if __name__ == "__main__":
    main(sys.argv[1:] or ["all-MiniLM-L6-v2", "BAAI/bge-small-en-v1.5"])
