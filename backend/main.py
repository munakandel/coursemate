"""
CourseMate API (follows docs/API_CONTRACT.md).
Run:   uvicorn main:app --reload
Docs:  http://localhost:8000/docs
"""
import hashlib
import json
import threading
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

import config
import generator
import ingest
import retriever

app = FastAPI(title="CourseMate API", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
config.CHROMA_DIR.mkdir(parents=True, exist_ok=True)


# ---------------------------------------------------------------- file registry
# Uploads run in parallel threads, so every read-modify-write of files.json
# holds this lock. Otherwise two uploads at once can corrupt the file.
_files_lock = threading.Lock()


def load_files():
    if config.FILES_DB.exists():
        return json.loads(config.FILES_DB.read_text())
    return []


def save_files(files):
    tmp = config.FILES_DB.with_suffix(".tmp")      # write a temp file, then swap it in
    tmp.write_text(json.dumps(files, indent=2))
    tmp.replace(config.FILES_DB)


def add_file(entry):
    with _files_lock:
        save_files(load_files() + [entry])
def update_file(entry):
    with _files_lock:
        save_files([entry if f["file_id"] == entry["file_id"] else f for f in load_files()])


def remove_file(file_id):
    with _files_lock:
        save_files([f for f in load_files() if f["file_id"] != file_id])



# ---------------------------------------------------------------- duplicate check
def file_hash(path):
    """Fingerprint of the file's bytes: identical files give the same hash, even if renamed."""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def add_missing_hashes():
    """Files uploaded before the duplicate check get their fingerprint once, at startup."""
    files = load_files()
    changed = False
    for f in files:
        saved = config.UPLOAD_DIR / f"{f['file_id']}_{f['filename']}"
        if "hash" not in f and saved.exists():
            f["hash"] = file_hash(saved)
            changed = True
    if changed:
        save_files(files)


add_missing_hashes()

# ---------------------------------------------------------------- endpoints
@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/upload")
def upload(file: UploadFile = File(...)):
    name = Path(file.filename or "").name
    if Path(name).suffix.lower() not in config.ALLOWED_EXTENSIONS:
        return JSONResponse(status_code=400, content={"error": "Only PDF and PPTX files are supported."})

    file_id = "f_" + uuid.uuid4().hex[:6]
    saved = config.UPLOAD_DIR / f"{file_id}_{name}"
    digest = hashlib.sha256()
    with saved.open("wb") as out:                  # save the file and fingerprint it at the same time
        for block in iter(lambda: file.file.read(1024 * 1024), b""):
            digest.update(block)
            out.write(block)

    entry = {"file_id": file_id, "filename": name, "status": "indexing", "chunks": 0,
             "hash": digest.hexdigest()}
    with _files_lock:                              # check and add in one step, so two copies can't both get in
        files = load_files()
        same = next((f for f in files if f.get("hash") == entry["hash"]
                     and f["status"] in ("ready", "indexing")), None)
        if not same:
            save_files(files + [entry])
    if same:
        saved.unlink()                             # throw away the duplicate copy
        return JSONResponse(status_code=409, content={
            "error": f"Already uploaded as {same['filename']}."})
    try:
        chunks = ingest.make_chunks(saved)
        for c in chunks:  # show the original file name in sources, not the saved name
            c["filename"] = name
            c["source"] = f"{name}, {c['location']}"
        entry["chunks"] = retriever.add_chunks(file_id, chunks)
        entry["status"] = "ready" if entry["chunks"] else "error"
    except Exception as e:
        print("Upload failed:", repr(e))
        entry["status"] = "error"
    update_file(entry)

    if entry["status"] == "error":
        return JSONResponse(status_code=400, content={
            "error": "Could not read any text from this file (is it a scanned PDF?).", **entry})
    return entry


@app.get("/files")
def list_files():
    with _files_lock:
        return {"files": load_files()}

@app.get("/files/{file_id}/content")
def file_content(file_id: str):
    """Send the uploaded file itself, so a flashcard's source can open it.
    PDFs open in the browser (inline); PPTX files are downloaded."""
    with _files_lock:
        entry = next((f for f in load_files() if f["file_id"] == file_id), None)
    path = config.UPLOAD_DIR / f"{file_id}_{entry['filename']}" if entry else None
    if not path or not path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    is_pdf = path.suffix.lower() == ".pdf"
    return FileResponse(
        path,
        filename=entry["filename"],
        media_type="application/pdf" if is_pdf else
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        content_disposition_type="inline" if is_pdf else "attachment",
    )

@app.delete("/files/{file_id}")
def delete_file(file_id: str):
        with _files_lock:
           files = load_files()
        if not any(f["file_id"] == file_id for f in files):
           raise HTTPException(status_code=404, detail="File not found")
        retriever.delete_file_chunks(file_id)
        for p in config.UPLOAD_DIR.glob(f"{file_id}_*"):
            p.unlink()
        remove_file(file_id)    
        return {"deleted": file_id}


class Question(BaseModel):
    question: str
    exclude: list[str] = []     # "more cards": cards the student already has ("title: content")


@app.post("/ask")
def ask(q: Question):
    question = q.question.strip()
    refusal = {"answerable": False, "question": question, "message": config.REFUSAL_MESSAGE}
    if not question:
        return refusal

    more = bool(q.exclude)
    hits = retriever.search(question, k=config.MORE_TOP_K if more else config.TOP_K)
    if not retriever.is_relevant(hits):          # Layer 1: similarity threshold
        return refusal

    result = generator.generate_cards(question, hits, exclude=q.exclude)
    if more and result["answerable"]:            # drop any card whose title the student already has
        have = {c.split(":")[0].strip().lower() for c in q.exclude}
        result["cards"] = [c for c in result["cards"] if c["title"].strip().lower() not in have]
        result["cards"] = result["cards"][:config.MORE_MAX_CARDS]           
        result["answerable"] = bool(result["cards"])
    if not result["answerable"]:                 # Layer 2: LLM finds no answer in the context
        return {**refusal, "message": config.NO_MORE_MESSAGE} if more else refusal

    file_ids = {h["source"]: h["file_id"] for h in hits}   # which file each source came from
    cards = [{"id": "c_" + uuid.uuid4().hex[:8], **c, "file_id": file_ids.get(c["source"])}
             for c in result["cards"]]
    return {"answerable": True, "question": question, "cards": cards}