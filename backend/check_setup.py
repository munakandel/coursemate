"""
Stage 1 setup checker for CourseMate.
Run from the backend folder (with your virtual environment active):
    python check_setup.py
Every line should say OK. If something says FAIL, read the hint printed next to it.
"""
import sys

from coursemate.config import LLM_MODEL as MODEL   # one place to change the model: config.py
results = []


def check(name, fn, hint):
    try:
        detail = fn()
        results.append(True)
        print(f"[ OK ] {name}" + (f"  ->  {detail}" if detail else ""))
    except Exception as e:
        results.append(False)
        print(f"[FAIL] {name}  ->  {e}\n       Hint: {hint}")


def python_version():
    v = sys.version_info
    if v < (3, 10):
        raise RuntimeError(f"Python {v.major}.{v.minor} found, need 3.10 or newer")
    return f"Python {v.major}.{v.minor}.{v.micro}"


def fastapi_ok():
    import fastapi, uvicorn  # noqa: F401
    return f"fastapi {fastapi.__version__}"


def pymupdf_ok():
    try:
        import pymupdf as fitz  # newer versions
    except ImportError:
        import fitz             # older versions
    doc = fitz.open()            # make a tiny PDF in memory
    page = doc.new_page()
    page.insert_text((72, 72), "CourseMate test page")
    text = doc[0].get_text().strip()
    assert "CourseMate" in text, "could not read back text"
    return f"read back: '{text}'"


def pptx_ok():
    from pptx import Presentation
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "A* search"
    return f"made a slide titled '{slide.shapes.title.text}'"


def embeddings_ok():
    from sentence_transformers import SentenceTransformer
    from coursemate.config import EMBED_MODEL
    m = SentenceTransformer(EMBED_MODEL)  # downloads ~130 MB the first time (free)
    vec = m.encode("What is a heuristic?")
    return f"embedding size {len(vec)}"


def chroma_ok():
    import chromadb
    client = chromadb.Client()  # in-memory, just for testing
    col = client.create_collection("setup_test")
    col.add(ids=["1"], documents=["A* uses a heuristic"], embeddings=[[0.1, 0.2, 0.3]])
    return f"collection has {col.count()} item"


def ollama_ok():
    import ollama
    r = ollama.chat(model=MODEL, messages=[{"role": "user", "content": "Reply with just the word: ready"}])
    reply = r["message"]["content"].strip()
    return f"{MODEL} replied: '{reply[:40]}'"


print("CourseMate - Stage 1 setup check\n")
check("Python version", python_version, "Install Python 3.10-3.12 from python.org")
check("FastAPI + Uvicorn", fastapi_ok, "Run: pip install -r requirements.txt")
check("PyMuPDF (PDF reading)", pymupdf_ok, "Run: pip install pymupdf")
check("python-pptx (PPTX reading)", pptx_ok, "Run: pip install python-pptx")
check("Sentence-transformers (embeddings)", embeddings_ok,
      "Run: pip install sentence-transformers. First run needs internet to download the model.")
check("ChromaDB (vector database)", chroma_ok, "Run: pip install chromadb")
check(f"Ollama LLM ({MODEL})", ollama_ok,
      f"Install Ollama from ollama.com, make sure it is running, then: ollama pull {MODEL}")

print(f"\n{sum(results)}/{len(results)} checks passed.")
if all(results):
    print("Setup complete. You are ready for Stage 2 (document ingestion).")
