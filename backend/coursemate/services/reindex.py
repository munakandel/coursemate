"""
Rebuild the vector index from the files already in backend/data/uploads.

Run this after changing chunking or cleaning in ingest.py:
    python -m coursemate.services.reindex   (from backend/)
Flashcards, conversations and file attachments are kept; only chunks are rebuilt.

Switching the embedding model (config.EMBED_MODEL) needs no manual step: the new model
gets its own index, and main.py calls index_missing() on start to fill it.
"""
from coursemate import config
from coursemate.storage import database as db
from coursemate.rag import ingest
from coursemate.rag import retriever


def index_file(entry):
    """(Re-)index one stored file. Returns its chunk count (0 if the file is gone)."""
    matches = list(config.UPLOAD_DIR.glob(f"{entry['file_id']}_*"))
    if not matches:
        print(f"[skip] {entry['filename']}: uploaded file is missing")
        return 0
    url = entry["external_id"] if entry["origin"] == "web" else None
    retriever.delete_file_chunks(entry["file_id"])
    chunks = ingest.make_chunks(matches[0], display_name=entry["filename"], source_url=url)
    entry["chunks"] = retriever.add_chunks(entry["file_id"], chunks)
    entry["status"] = "ready" if entry["chunks"] else "error"
    db.update_file(entry)
    print(f"[{entry['status']:>5}] {entry['filename']}: {entry['chunks']} chunks")
    return entry["chunks"]


def index_missing():
    """Index ready files that have no chunks in the current embedding model's index
    (after switching models, or on a teammate's first start with a new model)."""
    files = [f for f in db.list_files() if f["status"] == "ready"]
    have = retriever.indexed_file_ids([f["file_id"] for f in files])
    missing = [f for f in files if f["file_id"] not in have]
    if missing:
        print(f"Indexing {len(missing)} file(s) for embedding model {config.EMBED_MODEL}...")
    for entry in missing:
        index_file(entry)
    return len(missing)


def main():
    db.init_db()
    retriever.reset_collection()
    for entry in db.list_files():
        index_file(entry)


if __name__ == "__main__":
    main()
