"""API tests through FastAPI's TestClient. The LLM is always mocked; the embedding
model runs for real (it is local), so the first test takes a few seconds."""
import sqlite3

import pytest

import config
import database as db
from conftest import make_pdf

LECTURE = [
    "A* Search\nA* search uses both path cost and heuristic values. f(p) = cost(p) + h(p) "
    "estimates the total path cost of going from a start node to a goal via p.",
    "Admissibility of A*\nIf there is a solution, A* always finds an optimal solution when the "
    "branching factor is finite, arc costs are bounded above zero and h is admissible.",
]


@pytest.fixture
def lecture(client, conversation):
    response = client.post("/upload", data={"conversation_id": conversation},
                           files={"file": ("Search.pdf", make_pdf(LECTURE), "application/pdf")})
    assert response.status_code == 200, response.text
    return response.json()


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
    import main
    assert main.safe_filename(r"..\..\evil.pdf") == "evil.pdf"
    assert main.safe_filename("a:b?.pdf") == "a_b_.pdf"
    assert main.safe_filename("") == "untitled"


def test_ask_cites_the_retrieved_page(client, conversation, lecture, monkeypatch):
    import generator

    def fake_chat(prompt, **options):
        assert "[1] (from Search.pdf, page" in prompt
        return '{"answerable": true, "cards": [{"front": "What does A* use?", ' \
               '"back": "Both path cost and heuristic values.", "source": 1}]}'
    monkeypatch.setattr(generator, "_chat", fake_chat)
    data = client.post("/ask", json={"question": "What does A* search use?",
                                     "conversation_id": conversation}).json()
    assert data["answerable"]
    assert data["cards"][0]["source"].startswith("Search.pdf, page ")


def test_ask_refuses_off_topic_questions_without_calling_the_model(client, conversation, lecture,
                                                                   monkeypatch):
    import generator
    monkeypatch.setattr(generator, "_chat", lambda *a, **k: pytest.fail("model should not run"))
    data = client.post("/ask", json={"question": "How do I bake sourdough bread?",
                                     "conversation_id": conversation}).json()
    assert data["answerable"] is False and data["message"] == config.REFUSAL_MESSAGE


def test_ask_returns_503_and_records_it_when_ollama_is_down(client, conversation, lecture,
                                                            monkeypatch):
    import generator

    def down(*_args, **_kwargs):
        raise generator.GenerationError("connection refused")
    monkeypatch.setattr(generator, "_chat", down)
    response = client.post("/ask", json={"question": "What does A* search use?",
                                         "conversation_id": conversation})
    assert response.status_code == 503
    messages = client.get(f"/conversations/{conversation}").json()["messages"]
    assert [(m["role"], m["kind"]) for m in messages][-2:] == [("user", None), ("assistant", "error")]


def test_add_webpage_indexes_sections_with_links(client, conversation, monkeypatch):
    import webpage
    html = ("<html><head><title>Heuristics</title></head><body><main><h2>Admissible heuristics</h2>"
            "<p>" + "An admissible heuristic never overestimates the true cost to reach the goal. " * 20
            + "</p></main></body></html>")
    monkeypatch.setattr(webpage, "fetch",
                        lambda url: ("https://x.test/h", "text/html", html.encode(), "utf-8"))
    response = client.post("/webpages", json={"url": "https://x.test/h", "conversation_id": conversation})
    assert response.status_code == 200, response.text
    page = response.json()
    assert (page["filename"], page["origin"], page["external_id"]) == ("Heuristics", "web", "https://x.test/h")

    import retriever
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
