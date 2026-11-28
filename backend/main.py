"""CourseMate FastAPI application."""
import json
import re
import uuid
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import config
import database as db
import generator
import google_drive
import ingest
import retriever
import models
import understand
import webpage

app = FastAPI(title="CourseMate API", version="2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.FRONTEND_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
config.CHROMA_DIR.mkdir(parents=True, exist_ok=True)
db.init_db()


def require_conversation(conversation_id):
    conversation = db.get_conversation(conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


class ModelChoice(BaseModel):
    name: str


@app.get("/models")
def list_models():
    """Catalog of chat models with installed flags, guidance and the current choice."""
    return models.list_models()


@app.put("/models/selected")
def select_model(body: ModelChoice):
    try:
        return {"selected": models.select(body.name)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/health")
def health():
    return {"status": "ok"}


class ConversationCreate(BaseModel):
    title: str = "New conversation"


class ConversationUpdate(BaseModel):
    title: Optional[str] = None


class ConversationFiles(BaseModel):
    file_ids: list[str] = Field(default_factory=list)


@app.get("/conversations")
def conversations():
    return {"conversations": db.list_conversations()}


@app.post("/conversations")
def create_conversation(body: ConversationCreate):
    return db.create_conversation(body.title.strip() or "New conversation")


@app.get("/conversations/{conversation_id}")
def conversation_detail(conversation_id: str):
    conversation = require_conversation(conversation_id)
    return {
        **conversation,
        "attached_file_ids": db.conversation_file_ids(conversation_id),
        "messages": db.list_messages(conversation_id),
        "cards": db.list_cards(conversation_id),
    }


@app.patch("/conversations/{conversation_id}")
def patch_conversation(conversation_id: str, body: ConversationUpdate):
    require_conversation(conversation_id)
    return db.update_conversation(conversation_id, title=body.title)


@app.put("/conversations/{conversation_id}/files")
def set_files(conversation_id: str, body: ConversationFiles):
    require_conversation(conversation_id)
    existing = {item["file_id"] for item in db.list_files()}
    if any(file_id not in existing for file_id in body.file_ids):
        raise HTTPException(status_code=400, detail="One or more files do not exist")
    db.set_conversation_files(conversation_id, body.file_ids)
    return {"attached_file_ids": db.conversation_file_ids(conversation_id)}


def safe_filename(name):
    """Keep only the base name and replace characters Windows/macOS cannot store."""
    name = str(name or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[<>:"/\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "untitled"


def ingest_file(conversation_id, name, write, origin="upload", external_id=None,
                disk_name=None):
    """Save -> extract -> index one file. On failure nothing is left behind.

    `write(path)` writes the file's bytes to `path`. `name` is what the library shows;
    `disk_name` (default: `name`) is how it is stored in data/uploads. Returns the
    stored file record, or raises HTTPException(400) after removing the partial
    record, file and chunks.
    """
    file_id = "f_" + uuid.uuid4().hex[:8]
    saved = config.UPLOAD_DIR / f"{file_id}_{disk_name or name}"
    entry = {"file_id": file_id, "filename": name, "status": "indexing", "chunks": 0,
             "origin": origin, "external_id": external_id}
    try:
        write(saved)
    except HTTPException:                   # e.g. 413 from the size check: keep its message
        saved.unlink(missing_ok=True)
        raise
    try:
        db.add_file(entry)
        chunks = ingest.make_chunks(saved, display_name=name,
                                    source_url=external_id if origin == "web" else None)
        entry["chunks"] = retriever.add_chunks(file_id, chunks)
    except Exception as exc:
        print(f"Ingest failed for {name}:", repr(exc))
        entry["chunks"] = 0
    if not entry["chunks"]:
        retriever.delete_file_chunks(file_id)
        saved.unlink(missing_ok=True)
        db.delete_file(file_id)
        raise HTTPException(status_code=400,
                            detail=f"Could not read any text from {name} (is it a scanned PDF?).")
    entry["status"] = "ready"
    db.update_file(entry)
    db.attach_file(conversation_id, file_id)
    return db.get_file(file_id)


@app.post("/upload")
def upload(file: UploadFile = File(...), conversation_id: Optional[str] = Form(None)):
    if conversation_id:
        require_conversation(conversation_id)
    else:
        conversation_id = db.ensure_conversation()["id"]

    name = safe_filename(file.filename)
    if Path(name).suffix.lower() not in config.ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only PDF and PPTX files are supported.")

    def write(path):
        limit, written = config.MAX_UPLOAD_MB * 1024 * 1024, 0
        with path.open("wb") as out:
            while block := file.file.read(1024 * 1024):
                written += len(block)
                if written > limit:
                    raise HTTPException(status_code=413,
                                        detail=f"Files larger than {config.MAX_UPLOAD_MB} MB are not supported.")
                out.write(block)

    return ingest_file(conversation_id, name, write)


class WebpageAdd(BaseModel):
    url: str
    conversation_id: str


def add_webpage(conversation_id, url):
    """Fetch one pasted URL and index it as a source of this conversation.

    HTML pages are reduced to their readable text, split at headings, so cards cite
    "Page title, section "Heading"" and link back to the page. A URL that serves a
    PDF goes through the normal PDF pipeline.
    """
    try:
        final_url, content_type, body, charset = webpage.fetch(url)
    except webpage.WebpageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if content_type == "application/pdf":
        stem = safe_filename(Path(final_url.split("?")[0]).name or "webpage")
        name = stem if stem.lower().endswith(".pdf") else stem + ".pdf"
        return ingest_file(conversation_id, name, lambda path: path.write_bytes(body),
                           origin="web", external_id=final_url)
    if content_type not in ("text/html", "application/xhtml+xml", "text/plain"):
        raise HTTPException(status_code=400,
                            detail=f"CourseMate can read web pages and PDFs, not {content_type}")

    text = body.decode(charset, errors="replace")
    if content_type == "text/plain":
        document = {"url": final_url, "title": Path(final_url.split("?")[0]).name or final_url,
                    "sections": [{"heading": "", "text": text}]}
    else:
        document = webpage.to_document(final_url, text)
    name = safe_filename(document["title"])
    return ingest_file(
        conversation_id, document["title"],
        lambda path: path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8"),
        origin="web", external_id=final_url, disk_name=name[:80] + webpage.WEBPAGE_SUFFIX)


@app.post("/webpages")
def webpages(body: WebpageAdd):
    require_conversation(body.conversation_id)
    return add_webpage(body.conversation_id, body.url)


@app.get("/files")
def list_files():
    return {"files": db.list_files()}


@app.delete("/files/{file_id}")
def delete_file(file_id: str):
    if not db.get_file(file_id):
        raise HTTPException(status_code=404, detail="File not found")
    retriever.delete_file_chunks(file_id)
    for path in config.UPLOAD_DIR.glob(f"{file_id}_*"):
        path.unlink()
    db.delete_file(file_id)
    return {"deleted": file_id}


# ---------------------------------------------------------------- Google Drive (optional)
class DriveImport(BaseModel):
    conversation_id: str
    file_id: str


@app.get("/google/status")
def google_status():
    return google_drive.status()


@app.get("/google/connect")
def google_connect():
    try:
        return {"authorization_url": google_drive.authorization_url()}
    except google_drive.DriveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/google/callback", response_class=HTMLResponse)
def google_callback(code: str, state: str):
    try:
        google_drive.finish_authorization(code, state)
    except google_drive.DriveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return """<!doctype html><html><body style="font-family:system-ui;padding:2rem">
        <h2>Google Drive connected</h2><p>You can close this window and return to CourseMate.</p>
        <script>
          // Tell only the CourseMate app (never "*": any page that opened this popup
          // would hear it). A message to a non-matching origin is silently dropped.
          for (const origin of ORIGINS) {
            try { window.opener && window.opener.postMessage('coursemate-google-connected', origin) } catch (e) {}
          }
        </script>
        </body></html>""".replace("ORIGINS", json.dumps(config.FRONTEND_ORIGINS))


@app.get("/google/files")
def google_files(q: str = ""):
    try:
        return {"files": google_drive.list_files(q)}
    except google_drive.DriveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/google/import")
def google_import(body: DriveImport):
    require_conversation(body.conversation_id)
    try:
        name, content = google_drive.download_file(body.file_id)
    except google_drive.DriveError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return ingest_file(body.conversation_id, safe_filename(name), lambda path: path.write_bytes(content),
                       origin="google_drive", external_id=body.file_id)


@app.delete("/google/connection")
def google_disconnect():
    google_drive.disconnect()
    return {"connected": False}


class CardUpdate(BaseModel):
    status: str


@app.get("/flashcards")
def flashcards(conversation_id: Optional[str] = None):
    if conversation_id:
        require_conversation(conversation_id)
    return {"cards": db.list_cards(conversation_id)}


@app.patch("/flashcards/{card_id}")
def patch_card(card_id: str, body: CardUpdate):
    """Mark reviewed ("done"), back to "unread", or restore a removed card ("unread")."""
    if body.status not in {"unread", "done"}:
        raise HTTPException(status_code=400, detail="status must be 'unread' or 'done'")
    card = db.update_card_status(card_id, body.status)
    if not card:
        raise HTTPException(status_code=404, detail="Flashcard not found")
    return card


@app.delete("/flashcards/{card_id}")
def remove_card(card_id: str):
    """Hide a card the student doesn't want. It is kept as 'removed' so later requests in
    this chat treat it as a repeat and don't generate it again."""
    card = db.update_card_status(card_id, "removed")
    if not card:
        raise HTTPException(status_code=404, detail="Flashcard not found")
    return card


@app.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str):
    require_conversation(conversation_id)
    db.delete_conversation(conversation_id)
    return {"deleted": conversation_id}


@app.delete("/conversations/{conversation_id}/flashcards")
def clear_flashcards(conversation_id: str):
    require_conversation(conversation_id)
    return {"deleted": db.clear_cards(conversation_id)}


class Question(BaseModel):
    question: str
    conversation_id: Optional[str] = None


def _quote(text, limit=80):
    text = " ".join(text.split())
    return f"\u201c{text[:limit]}{'…' if len(text) > limit else ''}\u201d"


def help_message(file_names):
    sources = (f"Sources in this chat: {', '.join(file_names)}." if file_names else
               "This chat has no sources yet: upload a PDF or PPTX, or paste a webpage link, "
               "in the Library.")
    return ("I turn your sources into flashcards. Try:\n"
            "\u2022 a question: \u201cWhat is A* search?\u201d\n"
            "\u2022 a topic and a number: \u201cMake 5 flashcards about heuristics\u201d\n"
            "\u2022 everything attached: \u201cGenerate flashcards for these files\u201d\n"
            "\u2022 a follow-up: \u201cIs it optimal?\u201d or \u201cGive me 3 more\u201d\n"
            + sources)


def not_found_message(search_query, file_names):
    if not file_names:
        return ("This chat has no sources yet. Upload a PDF or PPTX, or paste a webpage link, "
                "in the Library, then ask again.")
    return (f"I couldn't find anything about {_quote(search_query)} in "
            f"{', '.join(file_names)}. Try other words, or add a source that covers it.")


def previous_topic(history):
    """The topic of the latest earlier request that had one ("give me 3 more" continues it)."""
    for text in reversed(history):
        earlier = understand.parse(text)
        if earlier.kind in ("question", "topic_set") and earlier.topic:
            return earlier.topic
    return ""


@app.post("/ask")
def ask(body: Question):
    conversation = (require_conversation(body.conversation_id) if body.conversation_id
                    else db.ensure_conversation())
    conversation_id = conversation["id"]
    question = body.question.strip()
    if not question:
        return {"answerable": False, "question": question, "message": config.REFUSAL_MESSAGE,
                "conversation_id": conversation_id}

    def reply(text, kind, **extra):
        db.add_message(conversation_id, "assistant", text, kind)
        return {"answerable": False, "kind": kind, "question": question, "message": text,
                "conversation_id": conversation_id, **extra}

    # Only the student's own questions: assistant lines are "Created 3 flashcards
    # from ..." and carry nothing the model can use.
    history = [m["content"] for m in db.recent_messages(conversation_id, limit=20)
               if m["role"] == "user"][-config.HISTORY_QUESTIONS:]
    db.add_message(conversation_id, "user", question)
    if conversation["title"] == "New conversation":
        db.update_conversation(conversation_id, title=question[:60])

    file_ids = db.conversation_file_ids(conversation_id)
    file_names = [f["filename"] for f in db.list_files() if f["file_id"] in set(file_ids)]

    # 1. What is being asked? (no LLM: instant)
    request = understand.parse(question)
    if request.kind == "help":
        return reply(help_message(file_names), "help")
    if request.more and request.kind == "file_set":
        topic = previous_topic(history)            # "give me 3 more" after "...about AI security"
        if topic:
            request = understand.Request("topic_set", question, topic=topic, count=request.count,
                                         more=True, clamped_from=request.clamped_from)

    model = models.current()

    # 2. Resolve follow-ups. History is used ONLY for real follow-ups: handing the
    #    model "History of AI" while it answers "AI security" made it drift back.
    follow_up = request.kind != "file_set" and generator.needs_rewrite(
        request.topic, history, short_is_follow_up=request.kind == "question")
    search_query = (generator.standalone_question(request.topic, history,
                                                  short_is_follow_up=request.kind == "question",
                                                  model=model)
                    if follow_up else request.topic)
    generation_history = history if follow_up else None

    # 3. Retrieve evidence: enough for the number of cards asked for.
    count = request.count
    if request.kind == "file_set":
        per_file = max(config.BROAD_CHUNKS_PER_FILE,
                       -(-(count or 0) // max(len(file_ids), 1)) + 1)
        hits = retriever.representative_chunks(
            file_ids, per_file=per_file, max_chunks=max(config.BROAD_MAX_CHUNKS, (count or 0) + 4))
        hits = [h for h in hits if not h["low_value"]] or hits
    else:
        k = max(config.TOP_K, (count or 0) + 3)
        # Topic sets search a wider pool, then focus() keeps what is really on-topic.
        pool = 2 * k if request.kind == "topic_set" else k
        course_hits = retriever.search(search_query, k=pool, file_ids=file_ids)
        # Relevance is judged on everything, but exercise slides and contents pages
        # are not handed to the model as evidence.
        hits = ([h for h in course_hits if not h["low_value"]]
                if retriever.is_relevant(course_hits) else [])
        if request.kind == "topic_set":
            hits = retriever.focus(hits, search_query, want=k)[:k]   # drop pages that only say "AI"
    if not hits:
        return reply(not_found_message(search_query, file_names), "refusal",
                     search_query=search_query)

    # 4. Generate, avoiding cards this chat already has.
    # Cards the chat has, and cards the student removed: neither should come back.
    existing = [{"front": c["front"], "back": c["back"]}
                for c in db.list_cards(conversation_id, include_removed=True)]
    # The set's name in the deck: the topic, the question, or "All attached files".
    label = {"topic_set": search_query, "file_set": "All attached files"}.get(request.kind, question)
    try:
        result = generator.generate_cards(
            search_query if request.kind == "question" else question, hits,
            history=generation_history, mode=request.kind, count=count, avoid=existing,
            topic=search_query if request.kind == "topic_set" else "", model=model)
    except generator.GenerationError as exc:
        print("Generation failed:", exc)
        message = (f"The local model ({model}) is not responding. Start Ollama "
                   f"(`ollama serve`), check `ollama list` shows {model}, and try again.")
        db.add_message(conversation_id, "assistant", message, "error")
        raise HTTPException(status_code=503, detail=message) from exc
    if not result["answerable"]:
        return reply(not_found_message(search_query, file_names), "refusal",
                     search_query=search_query)

    made = len(result["cards"])
    sources = sorted({card["source"] for card in result["cards"]})
    text = f"Created {made} flashcard{'s' if made != 1 else ''}"
    if request.kind != "question":
        text += f" about {_quote(label)}" if request.kind == "topic_set" else " from the attached files"
    if count and made < count:
        text += f" (you asked for {count}; the sources only supported {made} distinct ones)"
    if request.clamped_from:
        text += f" (I make at most {config.MAX_REQUESTED_CARDS} at a time)"
    text += ". Sources: " + "; ".join(sources)
    assistant = db.add_message(conversation_id, "assistant", text, "success")
    cards = db.add_cards(conversation_id, assistant["id"], result["cards"], label=label)
    return {"answerable": True, "kind": "success", "question": question,
            "search_query": search_query, "request": request.kind, "requested": count,
            "label": label, "cards": cards, "message": text, "conversation_id": conversation_id,
            "model": model}
