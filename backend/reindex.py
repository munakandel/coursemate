"""
Rebuild the vector index from the files already in backend/data/uploads.

Run this after changing chunking or the embedding model in config.py:
    python reindex.py
Flashcards, conversations and file attachments are kept; only chunks are rebuilt.
"""
import config
import database as db
import ingest
import retriever


def main():
    db.init_db()
    retriever.reset_collection()
    for entry in db.list_files():
        matches = list(config.UPLOAD_DIR.glob(f"{entry['file_id']}_*"))
        if not matches:
            print(f"[skip] {entry['filename']}: uploaded file is missing")
            continue
        url = entry["external_id"] if entry["origin"] == "web" else None
        chunks = ingest.make_chunks(matches[0], display_name=entry["filename"], source_url=url)
        entry["chunks"] = retriever.add_chunks(entry["file_id"], chunks)
        entry["status"] = "ready" if entry["chunks"] else "error"
        db.update_file(entry)
        print(f"[{entry['status']:>5}] {entry['filename']}: {entry['chunks']} chunks")


if __name__ == "__main__":
    main()
