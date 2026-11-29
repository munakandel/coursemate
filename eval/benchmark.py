"""
Benchmark: can CourseMate answer questions that need a comparison, a caveat from
another page, or a plain definition, and does it refuse what the files don't cover?

Each answerable question runs in two modes:

  search  the normal pipeline: CourseMate's own retrieval picks the evidence
  given   retrieval is skipped: the model gets exactly the pages the answer needs

Good with "given" but poor with "search"  -> retrieval is the bottleneck.
Poor with both                            -> the prompt or the model is.

Questions, the pages each one needs, and the key points a good answer contains are
in benchmark_questions.json. Key points are matched with simple patterns, so read the
cards in the .md report too; the scores are a guide, not a verdict.

Runs in-process on demo_files/, indexed once into eval/.benchmark_data/ (never the
app's own data). Needs Ollama running. From the eval folder:

    ..\\backend\\venv\\Scripts\\python benchmark.py
    ..\\backend\\venv\\Scripts\\python benchmark.py --models llama3.2:3b qwen2.5:7b
    ..\\backend\\venv\\Scripts\\python benchmark.py --only astar_vs_lcfs --modes given
    ..\\backend\\venv\\Scripts\\python benchmark.py --rescore results\\benchmark-<stamp>.json

--rescore applies the current key-point patterns to a saved run, without calling a model.
--set NAME=VALUE changes a config setting for one run, e.g. --set CHECK_SUPPORT=False.
"""
import argparse
import ast
import csv
import json
import re
import sys
import time
from pathlib import Path

import ollama

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "backend"))

from coursemate import config  # noqa: E402

config.DATA_DIR = HERE / ".benchmark_data"
config.CHROMA_DIR = config.DATA_DIR / "chroma"
config.COLLECTION_NAME = "benchmark"

from coursemate.llm import generator  # noqa: E402
from coursemate.rag import ingest, retriever, understand  # noqa: E402
from coursemate.services import pipeline  # noqa: E402

DEMO_DIR = ROOT / "demo_files"
OUT_DIR = HERE / "results"
_SOURCE = re.compile(r"^(?P<file>.+), page (?P<page>\d+)$")


# ---------------------------------------------------------------- index and evidence
def build_index():
    """Index every demo PDF once; file ids are the file names without .pdf."""
    files = sorted(DEMO_DIR.glob("*.pdf"))
    ids = [f.stem for f in files]
    missing = [f for f in files if f.stem not in set(retriever.indexed_file_ids(ids))]
    for f in missing:
        print(f"Indexing {f.name}...")
        retriever.add_chunks(f.stem, ingest.make_chunks(f))
    return ids


def page_hits(file, first, last):
    """The indexed chunks for pages first..last of `file`, as retrieval hits."""
    res = retriever.get_collection().get(
        where={"$and": [{"filename": file}, {"num": {"$gte": first}}, {"num": {"$lte": last}}]},
        include=["documents", "metadatas"])
    hits = [retriever._hit(i, d, m, None) for i, d, m in zip(res["ids"], res["documents"], res["metadatas"])]
    return sorted(hits, key=lambda h: (page_of(h["source"])[1], h["id"]))


def given_evidence(question):
    """The fullest build of each needed slide: the last indexed page in each range."""
    hits = []
    for need in question["needs"]:
        found = page_hits(need["file"], *need["pages"])
        if not found:
            raise SystemExit(f"{question['id']}: no indexed text on {need['file']} pages {need['pages']}")
        last = page_of(found[-1]["source"])[1]
        hits += [h for h in found if page_of(h["source"])[1] == last]
    return hits


def page_of(source):
    m = _SOURCE.match(source or "")
    return (m["file"], int(m["page"])) if m else (source, -1)


def covers(need, sources):
    """Is any page of the need's range among these source labels?"""
    first, last = need["pages"]
    return any(f == need["file"] and first <= p <= last for f, p in map(page_of, sources))


# ---------------------------------------------------------------- stage timing
# The pipeline's three model steps are wrapped so one run reports how long each took,
# and which cards existed before the support check (step 2 alone) and after (step 3).
STAGE = {}


def _timed(name, fn):
    def wrapper(*args, **kwargs):
        start = time.time()
        try:
            out = fn(*args, **kwargs)
        finally:
            STAGE[f"{name}_s"] = round(STAGE.get(f"{name}_s", 0) + time.time() - start, 1)
        if name == "check":
            STAGE["unchecked_cards"] = list(args[0])
        return out
    return wrapper


generator.explain = _timed("explain", generator.explain)
generator.generate_cards = _timed("cards", generator.generate_cards)
generator.check_support = _timed("check", generator.check_support)


# ---------------------------------------------------------------- one run
def run(question, mode, model, file_ids):
    """Evidence, then the explanation and cards, as pipeline.ask() does without a conversation."""
    text = question["question"]
    request = understand.parse(text)
    query = request.topic or text
    STAGE.clear()
    start = time.time()
    hits = given_evidence(question) if mode == "given" else pipeline.retrieve(request, query, file_ids)
    result = {"answerable": False}
    if hits:
        result = pipeline.write(request, text, query, hits, model)
    return hits, result, round(time.time() - start, 1)


def score(question, mode, hits, result):
    cards = result.get("cards", []) if result.get("answerable") else []
    answer_text = " ".join(f"{c['front']} {c['back']}" for c in cards)
    explanation = result.get("explanation") or ""
    needs = question["needs"]
    hit_sources = [h["source"] for h in hits]
    cited = [s for c in cards for s in c.get("sources") or c["source"].split("; ")]

    def matched(text):
        return [p["point"] for p in question["points"]
                if any(re.search(pattern, text, re.I) for pattern in p["patterns"])]
    # Known wrong claims, e.g. "arc costs are equal" for A* versus lowest-cost-first.
    wrong = [w for w in question.get("wrong", []) if re.search(w, f"{answer_text} {explanation}", re.I)]
    # Before the support check: what step 2 alone produced (None when no check ran).
    unchecked = result.get("unchecked_cards", STAGE.get("unchecked_cards"))
    before = None
    if unchecked is not None:
        before_text = " ".join(f"{c['front']} {c['back']}" for c in unchecked)
        before = {"cards": len(unchecked), "points_hit": matched(before_text),
                  "wrong": sum(bool(re.search(w, before_text, re.I)) for w in question.get("wrong", []))}
    return {
        "answered": bool(cards),
        "correct_decision": bool(cards) == bool(needs),
        "found": sum(covers(n, hit_sources) for n in needs) if mode == "search" else None,
        "cited": sum(covers(n, cited) for n in needs),
        "needs": len(needs),
        "points_hit": matched(answer_text),
        "explanation_points_hit": matched(explanation) if explanation else None,
        "points": len(question["points"]),
        "wrong": len(wrong),
        "before_check": before,
        "stage_seconds": {k: v for k, v in STAGE.items() if k.endswith("_s")},
        "cards": cards,
        "explanation": explanation,
        "unchecked_cards": unchecked,
        "evidence": hit_sources,
    }


# ---------------------------------------------------------------- report
def pct(values):
    return f"{100 * sum(values) / len(values):.0f}%" if values else "-"


def summarize(rows):
    lines = ["| model | mode | right answer/refusal | needed pages found | needed pages cited "
             "| key points (cards) | key points (explanation) | known wrong claims | avg seconds |",
             "|---|---|---|---|---|---|---|---|---|"]
    for model in dict.fromkeys(r["model"] for r in rows):
        for mode in ("search", "given"):
            rs = [r for r in rows if r["model"] == model and r["mode"] == mode]
            if not rs:
                continue
            answerable = [r for r in rs if r["needs"]]
            found = [r["found"] / r["needs"] for r in answerable if r["found"] is not None]
            cited = [r["cited"] / r["needs"] for r in answerable]
            pts = [len(r["points_hit"]) / r["points"] for r in answerable if r["points"]]
            expl = [len(r["explanation_points_hit"]) / r["points"] for r in answerable
                    if r["points"] and r.get("explanation_points_hit") is not None]
            lines.append(f"| {model} | {mode} | {sum(r['correct_decision'] for r in rs)}/{len(rs)} "
                         f"| {pct(found)} | {pct(cited)} | {pct(pts)} | {pct(expl)} "
                         f"| {sum(r.get('wrong', 0) for r in rs)} "
                         f"| {sum(r['seconds'] for r in rs) / len(rs):.0f} |")
    return "\n".join(lines)


def stage_summary(rows):
    """What the support check changed, and how long each model step took."""
    lines = ["| model | mode | cards before → after check | key points before → after "
             "| known wrong claims before → after | avg s: explain / cards / check |",
             "|---|---|---|---|---|---|"]
    for model in dict.fromkeys(r["model"] for r in rows):
        for mode in ("search", "given"):
            rs = [r for r in rows if r["model"] == model and r["mode"] == mode]
            checked = [r for r in rs if r.get("before_check")]
            if not checked:
                continue
            answerable = [r for r in checked if r["points"]]
            before_pts = pct([len(r["before_check"]["points_hit"]) / r["points"] for r in answerable])
            after_pts = pct([len(r["points_hit"]) / r["points"] for r in answerable])

            def avg(stage):
                return sum(r["stage_seconds"].get(stage, 0) for r in rs) / len(rs)
            lines.append(
                f"| {model} | {mode} | {sum(r['before_check']['cards'] for r in checked)} → "
                f"{sum(len(r['cards']) for r in checked)} | {before_pts} → {after_pts} "
                f"| {sum(r['before_check']['wrong'] for r in checked)} → {sum(r['wrong'] for r in checked)} "
                f"| {avg('explain_s'):.0f} / {avg('cards_s'):.0f} / {avg('check_s'):.0f} |")
    return "\n".join(lines) if len(lines) > 2 else ""


def details(rows, questions):
    by_id = {q["id"]: q for q in questions}
    out = []
    for r in rows:
        q = by_id[r["id"]]
        out.append(f"### {r['id']} · {r['model']} · {r['mode']}\n")
        out.append(f"**Q:** {q['question']}  \n")
        status = "answered" if r["answered"] else "refused"
        found = f", found {r['found']}/{r['needs']}" if r["found"] is not None else ""
        out.append(f"{status}{found}, cited {r['cited']}/{r['needs']}, key points "
                   f"{len(r['points_hit'])}/{r['points']}, {r['seconds']}s  \n")
        missed = [p["point"] for p in q["points"] if p["point"] not in r["points_hit"]]
        if missed:
            out.append(f"missed: {'; '.join(missed)}  \n")
        if r.get("wrong"):
            out.append(f"**known wrong claims: {r['wrong']}**  \n")
        out.append(f"evidence: {'; '.join(r['evidence']) or '-'}\n")
        if r.get("explanation"):
            out.append("> " + r["explanation"].replace("\n", "\n> ") + "\n")
        for c in r["cards"]:
            out.append(f"- **{c['front']}** {c['back']} _[{c['source']}]_")
        out.append("")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--models", nargs="+", default=[config.LLM_MODEL])
    parser.add_argument("--modes", nargs="+", default=["search", "given"], choices=["search", "given"])
    parser.add_argument("--only", nargs="+", help="question ids to run")
    parser.add_argument("--label", default="", help="added to the output file names")
    parser.add_argument("--rescore", type=Path, help="a saved benchmark-*.json to score again")
    parser.add_argument("--set", nargs="+", default=[], metavar="NAME=VALUE",
                        help="override config settings for this run, e.g. CHECK_SUPPORT=False")
    parser.add_argument("--timeout", type=float, default=600,
                        help="seconds before one model call counts as failed (default 600)")
    args = parser.parse_args()
    for setting in args.set:
        name, value = setting.split("=", 1)
        if not hasattr(config, name):
            raise SystemExit(f"Unknown setting {name}")
        setattr(config, name, ast.literal_eval(value))

    questions = json.loads((HERE / "benchmark_questions.json").read_text(encoding="utf-8"))
    if args.rescore:
        rescore(args.rescore, questions)
        return
    if args.only:
        questions = [q for q in questions if q["id"] in args.only]
    file_ids = build_index()
    for q in questions:                          # fail fast on a wrong page number
        if q["needs"]:
            given_evidence(q)

    # A hung model call becomes an error for that question instead of a silent stall.
    generator.ollama = ollama.Client(timeout=args.timeout)
    stamp = time.strftime("%Y%m%d-%H%M") + (f"-{args.label}" if args.label else "")
    rows = []
    for model in args.models:
        generator._chat("Reply with OK.", model=model)      # load the model before timing
        for q in questions:
            for mode in args.modes:
                if mode == "given" and not q["needs"]:
                    continue                     # nothing to give for an unanswerable question
                try:
                    hits, result, seconds = run(q, mode, model, file_ids)
                except generator.GenerationError as exc:
                    print(f"{model:>14} {mode:>6} {q['id']:<30} ERROR {exc}", flush=True)
                    continue
                row = {"id": q["id"], "kind": q["kind"], "model": model, "mode": mode,
                       "seconds": seconds, **score(q, mode, hits, result)}
                rows.append(row)
                found = f" found {row['found']}/{row['needs']}" if row["found"] is not None else ""
                print(f"{model:>14} {mode:>6} {q['id']:<30} "
                      f"{'answer' if row['answered'] else 'REFUSE':<6}{found} "
                      f"cited {row['cited']}/{row['needs']} points {len(row['points_hit'])}/{row['points']} "
                      f"({seconds}s)", flush=True)
                write_outputs(rows, questions, stamp, quiet=True)   # nothing lost if it stops

    write_outputs(rows, questions, stamp)


def rescore(path, questions):
    """Score a saved run again with the current patterns (no model calls)."""
    by_id = {q["id"]: q for q in questions}
    saved = json.loads(path.read_text(encoding="utf-8"))
    rows = [{**r, **score(by_id[r["id"]], r["mode"], [{"source": s} for s in r["evidence"]],
                          {"answerable": bool(r["cards"]), "cards": r["cards"],
                           "explanation": r.get("explanation"),
                           "unchecked_cards": r.get("unchecked_cards")}),
             "stage_seconds": r.get("stage_seconds", {})}
            for r in saved if r["id"] in by_id]
    write_outputs(rows, questions, path.stem.removeprefix("benchmark-") + "-rescored")


def write_outputs(rows, questions, stamp, quiet=False):
    """benchmark-<stamp>.json (every card, for --rescore), .csv (scores) and .md (report)."""
    OUT_DIR.mkdir(exist_ok=True)
    (OUT_DIR / f"benchmark-{stamp}.json").write_text(
        json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(OUT_DIR / f"benchmark-{stamp}.csv", "w", newline="", encoding="utf-8") as f:
        fields = ["id", "kind", "model", "mode", "answered", "correct_decision", "found", "cited",
                  "needs", "points", "wrong", "seconds"]
        writer = csv.DictWriter(f, fieldnames=fields + ["points_hit"], extrasaction="ignore")
        writer.writeheader()
        writer.writerows({**r, "points_hit": " | ".join(r["points_hit"])} for r in rows)
    summary = summarize(rows)
    stages = stage_summary(rows)
    if stages:
        summary += "\n\n" + stages
    (OUT_DIR / f"benchmark-{stamp}.md").write_text(
        f"# Benchmark {stamp}\n\n{summary}\n\n{details(rows, questions)}\n", encoding="utf-8")
    if quiet:
        return
    print("\n" + summary)
    print(f"\nCards and evidence for every run: {OUT_DIR / f'benchmark-{stamp}.md'}")


if __name__ == "__main__":
    main()
