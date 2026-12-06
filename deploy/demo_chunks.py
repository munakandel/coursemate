"""Step 1 of preparing the online demo's sample lectures: chunk demo_files/*.pdf with the
backend's own ingestion code, so the demo searches exactly what the local app would.
Writes deploy/.build/demo_chunks.json; deploy/embed_demo.mjs adds the embeddings.

    pip install pymupdf python-pptx certifi && python deploy/demo_chunks.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from coursemate.rag import ingest  # noqa: E402

out = {"files": []}
for path in sorted((ROOT / "demo_files").glob("*.pdf")):
    chunks = ingest.make_chunks(path)
    out["files"].append({"filename": path.name, "chunks": [
        {k: c[k] for k in ("text", "filename", "location", "num", "part", "source", "low_value")} for c in chunks]})
    print(f"{path.name}: {len(chunks)} chunks")
build = ROOT / "deploy" / ".build"
build.mkdir(exist_ok=True)
(build / "demo_chunks.json").write_text(json.dumps(out))
