"""Small SQLite persistence layer for CourseMate's local, single-user app."""
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

import config


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DATABASE_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init_db():
    with connect() as con:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                web_enabled INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS files (
                file_id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                status TEXT NOT NULL,
                chunks INTEGER NOT NULL DEFAULT 0,
                origin TEXT NOT NULL DEFAULT 'upload',
                external_id TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS conversation_files (
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                file_id TEXT NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
                PRIMARY KEY (conversation_id, file_id)
            );
            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                kind TEXT,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS flashcards (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
                front TEXT NOT NULL,
                back TEXT NOT NULL,
                source TEXT NOT NULL,
                source_url TEXT,
                status TEXT NOT NULL DEFAULT 'unread',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_messages_conversation
                ON messages(conversation_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_cards_conversation
                ON flashcards(conversation_id, created_at);
        """)
    _migrate_legacy_files()
    ensure_conversation()


def _migrate_legacy_files():
    """Import the old files.json registry once, without deleting it."""
    if not config.FILES_DB.exists():
        return
    try:
        legacy = json.loads(config.FILES_DB.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    with connect() as con:
        for item in legacy:
            con.execute(
                "INSERT OR IGNORE INTO files VALUES (?, ?, ?, ?, 'upload', NULL, ?)",
                (item["file_id"], item["filename"], item.get("status", "ready"),
                 item.get("chunks", 0), now()),
            )


def ensure_conversation(conversation_id=None):
    with connect() as con:
        if conversation_id:
            row = con.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if row:
                return dict(row)
        row = con.execute("SELECT * FROM conversations ORDER BY created_at LIMIT 1").fetchone()
        if row and conversation_id is None:
            return dict(row)
        cid = conversation_id or "conv_" + uuid.uuid4().hex[:10]
        stamp = now()
        con.execute("INSERT INTO conversations VALUES (?, ?, 0, ?, ?)",
                    (cid, "New conversation", stamp, stamp))
        if conversation_id is None:
            con.execute("INSERT OR IGNORE INTO conversation_files SELECT ?, file_id FROM files", (cid,))
        return dict(con.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone())


def create_conversation(title="New conversation"):
    cid = "conv_" + uuid.uuid4().hex[:10]
    stamp = now()
    with connect() as con:
        con.execute("INSERT INTO conversations VALUES (?, ?, 0, ?, ?)", (cid, title, stamp, stamp))
    return get_conversation(cid)


def list_conversations():
    with connect() as con:
        rows = con.execute("""
            SELECT c.*, COUNT(DISTINCT m.id) AS message_count, COUNT(DISTINCT f.id) AS card_count
            FROM conversations c
            LEFT JOIN messages m ON m.conversation_id = c.id
            LEFT JOIN flashcards f ON f.conversation_id = c.id
            GROUP BY c.id ORDER BY c.updated_at DESC
        """).fetchall()
    return [_conversation_dict(r) for r in rows]


def get_conversation(conversation_id):
    with connect() as con:
        row = con.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    return _conversation_dict(row) if row else None


def _conversation_dict(row):
    if not row:
        return None
    item = dict(row)
    item["web_enabled"] = bool(item["web_enabled"])
    return item


def update_conversation(conversation_id, *, title=None, web_enabled=None):
    current = get_conversation(conversation_id)
    if not current:
        return None
    with connect() as con:
        con.execute("UPDATE conversations SET title = ?, web_enabled = ?, updated_at = ? WHERE id = ?",
                    (title if title is not None else current["title"],
                     int(web_enabled if web_enabled is not None else current["web_enabled"]),
                     now(), conversation_id))
    return get_conversation(conversation_id)


def touch_conversation(conversation_id):
    with connect() as con:
        con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now(), conversation_id))


def add_file(entry):
    with connect() as con:
        con.execute("""INSERT INTO files
            (file_id, filename, status, chunks, origin, external_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (entry["file_id"], entry["filename"], entry.get("status", "indexing"),
             entry.get("chunks", 0), entry.get("origin", "upload"),
             entry.get("external_id"), now()))


def update_file(entry):
    with connect() as con:
        con.execute("UPDATE files SET filename = ?, status = ?, chunks = ? WHERE file_id = ?",
                    (entry["filename"], entry["status"], entry.get("chunks", 0), entry["file_id"]))


def list_files():
    with connect() as con:
        rows = con.execute("SELECT * FROM files ORDER BY created_at").fetchall()
    return [dict(r) for r in rows]


def get_file(file_id):
    with connect() as con:
        row = con.execute("SELECT * FROM files WHERE file_id = ?", (file_id,)).fetchone()
    return dict(row) if row else None


def delete_file(file_id):
    with connect() as con:
        con.execute("DELETE FROM files WHERE file_id = ?", (file_id,))


def attach_file(conversation_id, file_id):
    with connect() as con:
        con.execute("INSERT OR IGNORE INTO conversation_files VALUES (?, ?)", (conversation_id, file_id))


def set_conversation_files(conversation_id, file_ids):
    with connect() as con:
        con.execute("DELETE FROM conversation_files WHERE conversation_id = ?", (conversation_id,))
        con.executemany("INSERT INTO conversation_files VALUES (?, ?)",
                        [(conversation_id, fid) for fid in file_ids])
    touch_conversation(conversation_id)


def conversation_file_ids(conversation_id):
    with connect() as con:
        rows = con.execute("SELECT file_id FROM conversation_files WHERE conversation_id = ?",
                           (conversation_id,)).fetchall()
    return [r["file_id"] for r in rows]


def add_message(conversation_id, role, content, kind=None):
    mid = "msg_" + uuid.uuid4().hex[:12]
    stamp = now()
    with connect() as con:
        con.execute("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?)",
                    (mid, conversation_id, role, content, kind, stamp))
    touch_conversation(conversation_id)
    return {"id": mid, "role": role, "text": content, "kind": kind, "created_at": stamp}


def list_messages(conversation_id, limit=100):
    with connect() as con:
        rows = con.execute("""SELECT id, role, content AS text, kind, created_at FROM messages
            WHERE conversation_id = ? ORDER BY created_at, rowid LIMIT ?""",
            (conversation_id, limit)).fetchall()
    return [dict(r) for r in rows]


def recent_messages(conversation_id, limit=8):
    with connect() as con:
        rows = con.execute("""SELECT role, content FROM messages WHERE conversation_id = ?
            ORDER BY created_at DESC, rowid DESC LIMIT ?""", (conversation_id, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def add_cards(conversation_id, message_id, cards):
    stamp = now()
    saved = []
    with connect() as con:
        for card in cards:
            cid = "c_" + uuid.uuid4().hex[:10]
            item = {"id": cid, "front": card["front"], "back": card["back"],
                    "source": card["source"], "source_url": card.get("source_url"),
                    "status": "unread", "created_at": stamp}
            con.execute("INSERT INTO flashcards VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (cid, conversation_id, message_id, item["front"], item["back"],
                         item["source"], item["source_url"], item["status"], stamp))
            saved.append(item)
    touch_conversation(conversation_id)
    return saved


def list_cards(conversation_id=None):
    sql = "SELECT * FROM flashcards"
    args = ()
    if conversation_id:
        sql += " WHERE conversation_id = ?"
        args = (conversation_id,)
    sql += " ORDER BY created_at, rowid"
    with connect() as con:
        rows = con.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def update_card_status(card_id, status):
    with connect() as con:
        con.execute("UPDATE flashcards SET status = ? WHERE id = ?", (status, card_id))
        row = con.execute("SELECT * FROM flashcards WHERE id = ?", (card_id,)).fetchone()
    return dict(row) if row else None


def clear_cards(conversation_id):
    with connect() as con:
        count = con.execute("SELECT COUNT(*) FROM flashcards WHERE conversation_id = ?",
                            (conversation_id,)).fetchone()[0]
        con.execute("DELETE FROM flashcards WHERE conversation_id = ?", (conversation_id,))
    return count


def get_setting(key):
    with connect() as con:
        row = con.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else None


def set_setting(key, value):
    with connect() as con:
        con.execute("INSERT INTO app_settings(key, value) VALUES (?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def delete_setting(key):
    with connect() as con:
        con.execute("DELETE FROM app_settings WHERE key = ?", (key,))
