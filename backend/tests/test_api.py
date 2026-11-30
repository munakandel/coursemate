"""API tests through FastAPI's TestClient. The LLM is always mocked; the embedding
model runs for real (it is local), so the first test takes a few seconds."""
import sqlite3

import pytest

from coursemate import config
from coursemate.storage import database as db
from conftest import LECTURE, make_pdf

def test_upload_indexes_and_attaches_the_file(client, conversation, lecture):
    assert lecture["status"] == "ready" and lecture["chunks"] == 2
    detail = client.get(f"/conversations/{conversation}").json()
    assert detail["attached_file_ids"] == [lecture["file_id"]]


def test_unreadable_upload_leaves_nothing_behind(client, conversation):
    before = {f["file_id"] for f in client.get("/files").json()["files"]}
    response = client.post("/upload", data={"conversation_id": conversation},
                           files={"file": ("scan.pdf", b"not really a pdf", "application/pdf")})
    assert response.status_code == 400
    assert {f["file_id"] for f in client.get("/files").json()["files"]} == before
    assert not list(config.UPLOAD_DIR.glob("*_scan.pdf"))


def test_unsupported_and_oversized_uploads_are_rejected(client, conversation, monkeypatch):
    response = client.post("/upload", data={"conversation_id": conversation},
                           files={"file": ("notes.docx", b"x", "application/octet-stream")})
    assert response.status_code == 400
    monkeypatch.setattr(config, "MAX_UPLOAD_MB", 0)
    response = client.post("/upload", data={"conversation_id": conversation},
                           files={"file": ("big.pdf", make_pdf(LECTURE), "application/pdf")})
    assert response.status_code == 413
    assert not list(config.UPLOAD_DIR.glob("*_big.pdf"))


def test_safe_filename():
    from coursemate.services.sources import safe_filename
    assert safe_filename(r"..\..\evil.pdf") == "evil.pdf"
    assert safe_filename("a:b?.pdf") == "a_b_.pdf"
    assert safe_filename("") == "untitled"


def test_ask_cites_the_retrieved_page(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator

    def fake_chat(prompt, **options):
        assert "[1] (from Search.pdf, page" in prompt
        return '{"answerable": true, "cards": [{"front": "What does A* use?", ' \
               '"back": "Both path cost and heuristic values.", "source": 1}]}'
    monkeypatch.setattr(generator, "_chat", skip_check(fake_chat))
    data = client.post("/ask", json={"question": "What does A* search use?",
                                     "conversation_id": conversation}).json()
    assert data["answerable"]
    assert data["cards"][0]["source"].startswith("Search.pdf, page ")


def test_ask_refuses_off_topic_questions_without_calling_the_model(client, conversation, lecture,
                                                                   monkeypatch):
    from coursemate.llm import generator
    monkeypatch.setattr(generator, "_chat", lambda *a, **k: pytest.fail("model should not run"))
    data = client.post("/ask", json={"question": "How do I bake sourdough bread?",
                                     "conversation_id": conversation}).json()
    assert data["answerable"] is False and data["kind"] == "refusal"
    assert "sourdough" in data["message"] and "Search.pdf" in data["message"]


def skip_check(fake):
    """Wrap a fake model so the support check keeps every card: these tests are about
    the prompts and the cards, and count or order the calls they see."""
    from coursemate.llm import generator

    def chat(prompt, **options):
        if options.get("format") is generator.CHECK_SCHEMA:
            return "{}"                      # unusable verdict: everything is kept
        return fake(prompt, **options)
    return chat


def cards_json(*fronts, source=1):
    import json
    return json.dumps({"answerable": True, "cards": [
        {"front": f, "back": answer_for(f), "source": source} for f in fronts]})


def answer_for(front):
    """A distinct answer per question, so the repeat filter only sees real repeats."""
    return "It says " + " ".join(reversed(front.rstrip("?").split())) + " clearly."


def test_requested_count_is_met_by_topping_up(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator
    prompts = []
    replies = iter([cards_json("What does A* use?", "What is f(p)?"),      # model stops at 2
                    cards_json("What does h(p) estimate?", "What does A* use?"),  # 1 new, 1 repeat
                    cards_json("When is A* optimal?", "What is cost(p)?")])

    def fake_chat(prompt, **options):
        prompts.append(prompt)
        return next(replies)
    monkeypatch.setattr(generator, "_chat", skip_check(fake_chat))
    data = client.post("/ask", json={"question": "can you please generate 4 slides about A* search?",
                                     "conversation_id": conversation}).json()
    assert data["request"] == "topic_set" and data["label"] == "A* search"
    assert [c["front"] for c in data["cards"]] == [
        "What does A* use?", "What is f(p)?", "What does h(p) estimate?", "When is A* optimal?"]
    assert "Create exactly 4 flashcards." in prompts[0]
    assert "Create exactly 2 flashcards." in prompts[1]
    assert "What does A* use?" not in prompts[1]   # existing cards are never echoed to the model
    assert 'Topic: A* search' in prompts[0] and "generate 4 slides" not in prompts[0]


def test_new_topic_does_not_carry_earlier_questions(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator
    prompts = []

    def fake_chat(prompt, **options):
        prompts.append(prompt)
        return cards_json("What does A* use?", "What is f(p)?")
    monkeypatch.setattr(generator, "_chat", skip_check(fake_chat))
    for q in ["What is the history of search?", "make 2 flashcards about admissibility"]:
        client.post("/ask", json={"question": q, "conversation_id": conversation})
    assert "Earlier questions" not in prompts[-1]
    assert "history of search" not in prompts[-1]


def test_more_continues_the_previous_topic(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator
    prompts = []

    def fake_chat(prompt, **options):
        prompts.append(prompt)
        # The model repeats itself first; only the new card should survive.
        return cards_json("When is A* admissible?", f"Variant {len(prompts)} of the admissibility rule?")
    monkeypatch.setattr(generator, "_chat", skip_check(fake_chat))
    first = client.post("/ask", json={"question": "make 1 flashcard about admissibility",
                                      "conversation_id": conversation}).json()
    data = client.post("/ask", json={"question": "give me 1 more",
                                     "conversation_id": conversation}).json()
    assert data["request"] == "topic_set" and data["label"] == "admissibility"
    assert first["cards"][0]["front"] == "When is A* admissible?"
    assert [c["front"] for c in data["cards"]] == ["Variant 2 of the admissibility rule?"]


def test_help_is_answered_without_searching(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator
    monkeypatch.setattr(generator, "_chat", lambda *a, **k: pytest.fail("model should not run"))
    data = client.post("/ask", json={"question": "what can you do?",
                                     "conversation_id": conversation}).json()
    assert data["kind"] == "help" and "Search.pdf" in data["message"]


def test_ask_returns_503_and_records_it_when_ollama_is_down(client, conversation, lecture,
                                                            monkeypatch):
    from coursemate.llm import generator

    def down(*_args, **_kwargs):
        raise generator.GenerationError("connection refused")
    monkeypatch.setattr(generator, "_chat", down)
    response = client.post("/ask", json={"question": "What does A* search use?",
                                         "conversation_id": conversation})
    assert response.status_code == 503
    messages = client.get(f"/conversations/{conversation}").json()["messages"]
    assert [(m["role"], m["kind"]) for m in messages][-2:] == [("user", None), ("assistant", "error")]


def test_add_webpage_indexes_sections_with_links(client, conversation, monkeypatch):
    from coursemate.rag import webpage
    html = ("<html><head><title>Heuristics</title></head><body><main><h2>Admissible heuristics</h2>"
            "<p>" + "An admissible heuristic never overestimates the true cost to reach the goal. " * 20
            + "</p></main></body></html>")
    monkeypatch.setattr(webpage, "fetch",
                        lambda url: ("https://x.test/h", "text/html", html.encode(), "utf-8"))
    response = client.post("/webpages", json={"url": "https://x.test/h", "conversation_id": conversation})
    assert response.status_code == 200, response.text
    page = response.json()
    assert (page["filename"], page["origin"], page["external_id"]) == ("Heuristics", "web", "https://x.test/h")

    from coursemate.rag import retriever
    hits = retriever.search("admissible heuristic overestimates", file_ids=[page["file_id"]])
    assert hits[0]["source"] == 'Heuristics, section "Admissible heuristics"'
    assert hits[0]["source_url"] == "https://x.test/h"


def test_add_webpage_reports_fetch_errors(client, conversation):
    response = client.post("/webpages", json={"url": "ftp://nope", "conversation_id": conversation})
    assert response.status_code == 400 and "http" in response.json()["detail"]


def test_migration_drops_the_old_web_toggle_and_keeps_data(tmp_path, monkeypatch):
    # A version-0 database: today's schema plus the old per-conversation web toggle.
    path = tmp_path / "old.db"
    old_schema = db.SCHEMA.replace("title TEXT NOT NULL,",
                                   "title TEXT NOT NULL,\n web_enabled INTEGER NOT NULL DEFAULT 0,", 1)
    con = sqlite3.connect(path)
    con.executescript(old_schema)
    con.execute("INSERT INTO conversations VALUES ('conv_1', 'Old chat', 1, '2026-01-01', '2026-01-01')")
    con.commit()
    con.close()
    monkeypatch.setattr(config, "DATABASE_PATH", path)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "FILES_DB", tmp_path / "none.json")
    db.init_db()
    db.init_db()                                     # running again is a no-op
    con = sqlite3.connect(path)
    columns = [row[1] for row in con.execute("PRAGMA table_info(conversations)")]
    version = con.execute("PRAGMA user_version").fetchone()[0]
    con.close()
    assert "web_enabled" not in columns
    assert version == len(db.MIGRATIONS)
    assert db.get_conversation("conv_1")["title"] == "Old chat"


def test_cards_are_grouped_into_labelled_sets(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator
    monkeypatch.setattr(generator, "_chat", lambda *a, **k: cards_json("What does A* use?"))
    data = client.post("/ask", json={"question": "make 1 flashcard about A* search",
                                     "conversation_id": conversation}).json()
    card = data["cards"][0]
    assert card["label"] == "A* search" and card["message_id"]
    stored = client.get(f"/conversations/{conversation}").json()["cards"]
    assert stored[0]["label"] == "A* search" and stored[0]["message_id"] == card["message_id"]


def test_removed_cards_are_hidden_restorable_and_never_regenerated(client, conversation, lecture,
                                                                   monkeypatch):
    from coursemate.llm import generator
    monkeypatch.setattr(generator, "_chat", lambda *a, **k: cards_json("What does A* use?"))
    card = client.post("/ask", json={"question": "make 1 flashcard about A* search",
                                     "conversation_id": conversation}).json()["cards"][0]
    assert client.delete(f"/flashcards/{card['id']}").json()["status"] == "removed"
    assert client.get(f"/conversations/{conversation}").json()["cards"] == []

    # Asking again: the model offers the same card, but it was removed, so it is a repeat.
    again = client.post("/ask", json={"question": "make 1 flashcard about A* search",
                                      "conversation_id": conversation}).json()
    assert again["answerable"] is False

    assert client.patch(f"/flashcards/{card['id']}", json={"status": "unread"}).json()["status"] == "unread"
    assert len(client.get(f"/conversations/{conversation}").json()["cards"]) == 1
    assert client.delete("/flashcards/c_missing").status_code == 404


def test_delete_conversation_keeps_the_files(client, lecture):
    cid = client.post("/conversations", json={"title": "temp"}).json()["id"]
    client.put(f"/conversations/{cid}/files", json={"file_ids": [lecture["file_id"]]})
    assert client.delete(f"/conversations/{cid}").json() == {"deleted": cid}
    assert client.get(f"/conversations/{cid}").status_code == 404
    assert cid not in [c["id"] for c in client.get("/conversations").json()["conversations"]]
    assert lecture["file_id"] in [f["file_id"] for f in client.get("/files").json()["files"]]
    assert client.delete(f"/conversations/{cid}").status_code == 404


def test_settings_round_trip_and_drive_status(client):
    db.set_setting("test_key", "v1")
    db.set_setting("test_key", "v2")
    assert db.get_setting("test_key") == "v2"
    db.delete_setting("test_key")
    assert db.get_setting("test_key") is None
    # Google Drive status reads its token through the settings table.
    assert client.get("/google/status").status_code == 200


def test_switching_embedding_model_reindexes_on_start(client, lecture, monkeypatch):
    from coursemate.services import reindex
    from coursemate.rag import retriever
    # Each model has its own index, so switching starts empty...
    monkeypatch.setattr(config, "EMBED_MODEL", "all-MiniLM-L6-v2")
    monkeypatch.setattr(config, "EMBED_QUERY_PREFIX", "")
    monkeypatch.setattr(retriever, "_model", None)
    monkeypatch.setattr(retriever, "_collection", None)
    assert lecture["file_id"] not in retriever.indexed_file_ids([lecture["file_id"]])
    # ...and the startup check fills it from the stored upload.
    assert reindex.index_missing() >= 1
    assert lecture["file_id"] in retriever.indexed_file_ids([lecture["file_id"]])
    assert retriever.search("A* path cost heuristic", file_ids=[lecture["file_id"]])
    assert reindex.index_missing() == 0                      # nothing left to do


def test_google_status_reports_what_is_missing(client, monkeypatch, tmp_path):
    from coursemate.integrations import google_drive
    monkeypatch.setattr(config, "google_client_file", lambda: None)
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "")
    status = client.get("/google/status").json()
    assert status["configured"] is False and len(status["missing"]) == 2

    client_json = tmp_path / "client_secret_123.json"
    client_json.write_text('{"web": {"client_id": "11845583956-abc.apps.googleusercontent.com", '
                           '"client_secret": "never-sent"}}', encoding="utf-8")
    monkeypatch.setattr(config, "google_client_file", lambda: client_json)
    monkeypatch.setattr(config, "GOOGLE_API_KEY", "browser-key")
    status = client.get("/google/status").json()
    assert status["configured"] and status["app_id"] == "11845583956"
    assert status["scope"].endswith("/drive.file")                  # only picked files
    assert "never-sent" not in str(status)                          # the secret is not exposed
    assert google_drive.SCOPE == status["scope"]


def test_google_import_downloads_the_picked_file_with_the_browser_token(client, conversation, monkeypatch):
    from coursemate.integrations import google_drive
    seen = {}

    def fake_download(file_id, token):
        seen.update(file_id=file_id, token=token)
        return "Search lecture.pdf", make_pdf(LECTURE)
    monkeypatch.setattr(google_drive, "download_file", fake_download)
    response = client.post("/google/import", json={"conversation_id": conversation,
                                                   "file_id": "drive123", "access_token": "ya29.token"})
    assert response.status_code == 200, response.text
    assert seen == {"file_id": "drive123", "token": "ya29.token"}
    assert response.json()["origin"] == "google_drive" and response.json()["chunks"] == 2

    def refused(file_id, token):
        raise google_drive.DriveError("Google refused access to that file.")
    monkeypatch.setattr(google_drive, "download_file", refused)
    response = client.post("/google/import", json={"conversation_id": conversation,
                                                   "file_id": "drive123", "access_token": "expired"})
    assert response.status_code == 400 and "refused" in response.json()["detail"]


def test_env_file_values_load_without_overriding_real_environment(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text('# comment\nCM_TEST_A="from file"\nCM_TEST_B=from file\n', encoding="utf-8")
    monkeypatch.delenv("CM_TEST_A", raising=False)
    monkeypatch.setenv("CM_TEST_B", "from shell")
    config._load_env_file(env)
    import os
    assert os.environ["CM_TEST_A"] == "from file" and os.environ["CM_TEST_B"] == "from shell"
    monkeypatch.delenv("CM_TEST_A")


def test_drive_download_exports_google_docs_and_downloads_pdfs(monkeypatch):
    import json as _json
    from coursemate.integrations import google_drive
    calls = []

    def fake_get(url, token, limit=None):
        calls.append((url, token))
        if "fields=" in url:
            mime = "application/vnd.google-apps.document" if "doc1" in url else "application/pdf"
            return _json.dumps({"id": "x", "name": "Week 3 notes", "mimeType": mime}).encode()
        return b"%PDF-1.7 ..."
    monkeypatch.setattr(google_drive, "_get", fake_get)
    assert google_drive.download_file("doc1", "tok") == ("Week 3 notes.pdf", b"%PDF-1.7 ...")
    assert "/doc1/export?mimeType=application%2Fpdf" in calls[1][0]
    google_drive.download_file("pdf1", "tok")
    assert "alt=media" in calls[3][0] and all(token == "tok" for _, token in calls)
    with pytest.raises(google_drive.DriveError):
        google_drive.download_file("pdf1", "")


def test_requests_must_name_their_chat(client, conversation):
    assert client.post("/ask", json={"question": "What is A*?"}).status_code == 422
    assert client.post("/upload", files={"file": ("a.pdf", make_pdf(LECTURE))}).status_code == 422
    empty = client.post("/ask", json={"question": "  ", "conversation_id": conversation}).json()
    assert empty["kind"] == "help" and empty["answerable"] is False


def test_reopening_a_long_chat_shows_its_latest_messages(client, conversation):
    # Regression: the 100-message page used to be the OLDEST 100, so new messages vanished.
    for i in range(101):
        db.add_message(conversation, "user", f"message {i}")
    messages = client.get(f"/conversations/{conversation}").json()["messages"]
    assert len(messages) == 100
    assert messages[0]["text"] == "message 1" and messages[-1]["text"] == "message 100"


def test_legacy_files_are_imported_once_so_deleted_ones_stay_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "legacy.db")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "FILES_DB", tmp_path / "files.json")
    config.FILES_DB.write_text('[{"file_id": "old1", "filename": "Old.pdf", "chunks": 3}]',
                               encoding="utf-8")
    db.init_db()
    assert db.get_file("old1")["filename"] == "Old.pdf"
    db.delete_file("old1")
    db.init_db()                                     # restart: files.json is still there
    assert db.get_file("old1") is None
    assert config.FILES_DB.exists()


def test_a_failed_card_write_leaves_no_success_message(client, conversation):
    good = {"front": "What does A* use?", "back": "Path cost and heuristic.", "source": "x, page 1"}
    broken = {"front": "Missing its source", "back": "..."}
    with pytest.raises(KeyError):
        db.add_reply_with_cards(conversation, "Created 2 flashcards", [good, broken], label="A*")
    detail = client.get(f"/conversations/{conversation}").json()
    assert not [m for m in detail["messages"] if m["kind"] == "success"]
    assert detail["cards"] == []


def test_files_attach_and_detach_one_at_a_time(client, conversation, lecture):
    fid = lecture["file_id"]
    url = f"/conversations/{conversation}/files/{fid}"
    assert client.delete(url).json()["attached_file_ids"] == []
    assert client.delete(url).status_code == 200                  # detaching twice is harmless
    assert client.put(url).json()["attached_file_ids"] == [fid]
    assert client.put(url).json()["attached_file_ids"] == [fid]   # so is attaching twice
    assert client.put(f"/conversations/{conversation}/files/nope").status_code == 404
    assert client.put(f"/conversations/missing/files/{fid}").status_code == 404


# ---------------------------------------------------------------- duplicate uploads and file links
def _upload(client, conversation, name, data):
    return client.post("/upload", data={"conversation_id": conversation},
                       files={"file": (name, data, "application/pdf")})


def test_same_file_twice_is_not_indexed_again(client):
    pdf = make_pdf(["Duplicate check\nThe same bytes uploaded twice are one library file."])
    first_chat = client.post("/conversations", json={"title": "one"}).json()["id"]
    second_chat = client.post("/conversations", json={"title": "two"}).json()["id"]
    first = _upload(client, first_chat, "Notes.pdf", pdf).json()
    count = len(client.get("/files").json()["files"])

    again = _upload(client, first_chat, "Notes.pdf", pdf)          # same chat: refused
    assert again.status_code == 409 and "already in this conversation" in again.json()["detail"]

    renamed = _upload(client, second_chat, "Renamed copy.pdf", pdf).json()   # other chat: reused
    assert renamed["file_id"] == first["file_id"] and renamed["already_in_library"]
    assert first["file_id"] in client.get(f"/conversations/{second_chat}").json()["attached_file_ids"]
    assert len(client.get("/files").json()["files"]) == count           # no second copy
    assert len(list(config.UPLOAD_DIR.glob(f"*Renamed copy.pdf"))) == 0

    client.delete(f"/files/{first['file_id']}")                          # deleted: may come back
    assert _upload(client, first_chat, "Notes.pdf", pdf).json()["file_id"] != first["file_id"]


def test_file_content_serves_the_stored_pdf(client, conversation):
    pdf = make_pdf(["Serving files\nA card's source opens the stored PDF."])
    file_id = _upload(client, conversation, "Serve.pdf", pdf).json()["file_id"]
    response = client.get(f"/files/{file_id}/content")
    assert response.status_code == 200 and response.content == pdf
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].startswith("inline")
    assert client.get("/files/f_missing/content").status_code == 404


def test_cards_from_uploads_link_to_the_cited_page():
    from coursemate.llm import cards
    assert cards.file_link({"source": "Search.pdf, page 2", "file_id": "f_x"}) == "/files/f_x/content#page=2"
    assert cards.file_link({"source": "Deck.pptx, slide 4", "file_id": "f_y"}) == "/files/f_y/content"
    assert cards.file_link({"source": "Some page, section \"Intro\"", "file_id": "f_z"}) is None
    assert cards.file_link({"source": "Search.pdf, page 2"}) is None


def test_deleting_a_file_keeps_its_cards_but_drops_their_link(client):
    chat = client.post("/conversations", json={"title": "links"}).json()["id"]
    file_id = _upload(client, chat, "Paths.pdf",
                      make_pdf(["Linked cards\nDijkstra's algorithm finds the shortest paths from one start "
                                "node to every other node when all edge weights are non-negative."])).json()["file_id"]
    db.add_reply_with_cards(chat, "Created 2 flashcards", [
        {"front": "Q1", "back": "A1", "source": "Paths.pdf, page 1",
         "source_url": f"/files/{file_id}/content#page=1"},
        {"front": "Q2", "back": "A2", "source": "Other.pdf, page 1",
         "source_url": "/files/f_other/content#page=1"}])
    client.delete(f"/files/{file_id}")
    kept = {c["front"]: c for c in client.get(f"/conversations/{chat}").json()["cards"]}
    assert kept["Q1"]["source_url"] is None and kept["Q1"]["source"] == "Paths.pdf, page 1 · file deleted"
    assert kept["Q2"]["source_url"] == "/files/f_other/content#page=1"            # other file untouched


def test_migration_adds_hashes_to_existing_files(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(config, "DATABASE_PATH", tmp_path / "old.db")
    monkeypatch.setattr(config, "FILES_DB", tmp_path / "files.json")
    (tmp_path / "uploads").mkdir()
    (tmp_path / "uploads" / "f_old_Old.pdf").write_bytes(b"old bytes")
    con = sqlite3.connect(tmp_path / "old.db")         # a version-2 database: no hash column
    con.executescript(db.SCHEMA.replace("        content_hash TEXT,                          "
                                        "-- SHA-256 of the stored bytes (duplicates)\n", ""))
    con.execute("INSERT INTO files (file_id, filename, status, chunks, origin, created_at) "
                "VALUES ('f_old', 'Old.pdf', 'ready', 1, 'upload', 'x')")
    con.execute("PRAGMA user_version = 2")
    con.commit()
    con.close()
    db.init_db()
    assert db.get_file("f_old")["content_hash"] == db.file_hash(tmp_path / "uploads" / "f_old_Old.pdf")


def fake_model(cards, explanation):
    """The explanation call is plain text; the cards call asks for JSON (format=...)."""
    def chat(prompt, model=None, **options):
        return cards if options.get("format") else explanation
    return chat


def test_a_question_is_answered_with_an_explanation_and_numbered_sources(client, conversation,
                                                                       lecture, monkeypatch):
    from coursemate.llm import generator
    monkeypatch.setattr(generator, "_chat", fake_model(
        cards_json("What does A* use to rank paths?"),
        "A* ranks a path by its cost so far plus an estimate of the cost to go [2]. "
        "That estimate is the heuristic [2, 99]."))
    data = client.post("/ask", json={"question": "How does A* rank paths?",
                                     "conversation_id": conversation}).json()
    assert data["kind"] == "success" and len(data["cards"]) == 1
    # Block [2] becomes source [1]; the block that doesn't exist (99) disappears.
    assert data["message"].startswith("A* ranks a path by its cost so far plus an estimate "
                                      "of the cost to go [1]. That estimate is the heuristic [1].")
    assert "\n[1] Search.pdf, page " in data["message"]
    assert data["message"].rstrip().endswith("Created 1 flashcard.")


def test_the_explanation_step_can_refuse(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator
    calls = []

    def chat(prompt, model=None, **options):
        calls.append(options.get("format"))
        return "NOT_IN_CONTEXT"
    monkeypatch.setattr(generator, "_chat", chat)
    data = client.post("/ask", json={"question": "How does A* rank paths?",
                                     "conversation_id": conversation}).json()
    assert data["kind"] == "refusal"
    assert calls == [None]                       # no cards call after the refusal


def test_cards_the_check_rejects_are_not_saved(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator

    def chat(prompt, model=None, **options):
        if options.get("format") is generator.CHECK_SCHEMA:
            return '{"verdicts": [{"item": 1, "supported": false}, {"item": 2, "supported": true}, ' \
                   '{"item": 3, "supported": true}]}'
        if options.get("format"):
            return cards_json("What does A* use to rank paths?", "What estimates the cost to go?")
        return "A* adds an estimate of the cost to go [1]."
    monkeypatch.setattr(generator, "_chat", chat)
    data = client.post("/ask", json={"question": "How does A* rank paths?",
                                     "conversation_id": conversation}).json()
    assert [c["front"] for c in data["cards"]] == ["What estimates the cost to go?"]
    assert data["message"].startswith("A* adds an estimate of the cost to go [1].")


def test_when_no_card_survives_the_check_the_question_is_refused(client, conversation, lecture,
                                                                 monkeypatch):
    from coursemate.llm import generator

    def chat(prompt, model=None, **options):
        if options.get("format") is generator.CHECK_SCHEMA:
            return '{"verdicts": [{"item": 1, "supported": false}, {"item": 2, "supported": false}]}'
        if options.get("format"):
            return cards_json("What does A* use to rank paths?")
        return "A* ranks by f [1]."
    monkeypatch.setattr(generator, "_chat", chat)
    data = client.post("/ask", json={"question": "How does A* rank paths?",
                                     "conversation_id": conversation}).json()
    assert data["kind"] == "refusal"
    assert client.get(f"/conversations/{conversation}").json()["cards"] == []


def test_an_explanation_citing_nothing_is_not_shown(client, conversation, lecture, monkeypatch):
    from coursemate.llm import generator
    monkeypatch.setattr(generator, "_chat", skip_check(fake_model(
        cards_json("What does A* use to rank paths?"), "A* is great and widely used.")))
    data = client.post("/ask", json={"question": "How does A* rank paths?",
                                     "conversation_id": conversation}).json()
    assert data["kind"] == "success" and "widely used" not in data["message"]
    assert data["message"].startswith("Created 1 flashcard. Sources: Search.pdf, page ")
