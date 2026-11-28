"""Adding and removing sources: uploaded files, pasted webpages and Google Drive files.

Every source goes through ingest_file(): save -> extract -> index -> attach to the chat.
If no text can be extracted, nothing is left behind.
"""
import json
import re
import threading
import uuid
from pathlib import Path

from coursemate import config
from coursemate.errors import NotFound, UserError
from coursemate.integrations import google_drive
from coursemate.rag import retriever, webpage
from coursemate.services import reindex
from coursemate.storage import database as db

# Duplicate check + insert happen together, so two copies arriving at once can't both get in.
_add_lock = threading.Lock()


def safe_filename(name):
    """Keep only the base name and replace characters Windows/macOS cannot store."""
    name = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[<>:"/\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "untitled"


def ingest_file(conversation_id, name, write, origin="upload", external_id=None, disk_name=None):
    """Save -> extract -> index one source and attach it to the chat.

    `write(path)` writes the file's bytes to `path`. `name` is what the library shows;
    `disk_name` (default: `name`) is how it is stored in data/uploads. Returns the file
    record, or raises UserError after removing the partial record, file and chunks.
    """
    file_id = "f_" + uuid.uuid4().hex[:8]
    saved = config.UPLOAD_DIR / f"{file_id}_{disk_name or name}"
    entry = {"file_id": file_id, "filename": name, "status": "indexing", "chunks": 0,
             "origin": origin, "external_id": external_id}
    try:
        write(saved)
    except UserError:                       # e.g. the size limit: keep its message
        saved.unlink(missing_ok=True)
        raise
    entry["content_hash"] = db.file_hash(saved)
    with _add_lock:
        same = db.find_file_by_hash(entry["content_hash"])
        if not same:
            db.add_file(entry)
    if same:                                # the library already has these exact bytes
        saved.unlink(missing_ok=True)
        if same["file_id"] in db.conversation_file_ids(conversation_id):
            raise UserError(f"{same['filename']} is already in this conversation.", status=409)
        db.attach_file(conversation_id, same["file_id"])
        return {**same, "already_in_library": True}
    try:
        chunks = reindex.index_file(entry)
    except Exception as exc:
        print(f"Ingest failed for {name}:", repr(exc))
        chunks = 0
    if not chunks:
        retriever.delete_file_chunks(file_id)
        saved.unlink(missing_ok=True)
        db.delete_file(file_id)
        raise UserError(f"Could not read any text from {name} (is it a scanned PDF?).")
    db.attach_file(conversation_id, file_id)
    return db.get_file(file_id)


def add_upload(conversation_id, filename, stream):
    """An uploaded PDF/PPTX, read from `stream` in 1 MB blocks up to MAX_UPLOAD_MB."""
    db.require_conversation(conversation_id)
    name = safe_filename(filename)
    if Path(name).suffix.lower() not in config.ALLOWED_EXTENSIONS:
        raise UserError("Only PDF and PPTX files are supported.")

    def write(path):
        limit, written = config.MAX_UPLOAD_MB * 1024 * 1024, 0
        with path.open("wb") as out:
            while block := stream.read(1024 * 1024):
                written += len(block)
                if written > limit:
                    raise UserError(f"Files larger than {config.MAX_UPLOAD_MB} MB are not supported.",
                                    status=413)
                out.write(block)

    return ingest_file(conversation_id, name, write)


def add_webpage(conversation_id, url):
    """Fetch one pasted URL and index it as a source of this chat.

    HTML pages are reduced to their readable text, split at headings, so cards cite
    "Page title, section "Heading"" and link back to the page. A URL that serves a PDF
    goes through the normal PDF pipeline.
    """
    db.require_conversation(conversation_id)
    final_url, content_type, body, charset = webpage.fetch(url)
    if content_type == "application/pdf":
        stem = safe_filename(Path(final_url.split("?")[0]).name or "webpage")
        name = stem if stem.lower().endswith(".pdf") else stem + ".pdf"
        return ingest_file(conversation_id, name, lambda path: path.write_bytes(body),
                           origin="web", external_id=final_url)
    if content_type not in ("text/html", "application/xhtml+xml", "text/plain"):
        raise UserError(f"CourseMate can read web pages and PDFs, not {content_type}")

    text = body.decode(charset, errors="replace")
    if content_type == "text/plain":
        document = {"url": final_url, "title": Path(final_url.split("?")[0]).name or final_url,
                    "sections": [{"heading": "", "text": text}]}
    else:
        document = webpage.to_document(final_url, text)
    return ingest_file(
        conversation_id, document["title"],
        lambda path: path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8"),
        origin="web", external_id=final_url,
        disk_name=safe_filename(document["title"])[:80] + webpage.WEBPAGE_SUFFIX)


def add_drive_file(conversation_id, file_id, access_token):
    """One file picked in the Google Picker, downloaded with the browser's short-lived token."""
    db.require_conversation(conversation_id)
    name, content = google_drive.download_file(file_id, access_token)
    return ingest_file(conversation_id, safe_filename(name), lambda path: path.write_bytes(content),
                       origin="google_drive", external_id=file_id)


def delete_file(file_id):
    """Remove a source from the library, its chunks and its stored copy."""
    if not db.get_file(file_id):
        raise NotFound("File not found")
    retriever.delete_file_chunks(file_id)
    for path in config.UPLOAD_DIR.glob(f"{file_id}_*"):
        path.unlink()
    db.delete_file(file_id)
