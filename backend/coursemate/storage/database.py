"""Small SQLite persistence layer for CourseMate's local, single-user app."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from coursemate import config
from coursemate.errors import NotFound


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


# ---------------------------------------------------------------- schema and migrations
# The current schema. A brand-new database is created from this directly.
SCHEMA = """
    CREATE TABLE conversations (
        id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE files (
        file_id TEXT PRIMARY KEY,
        filename TEXT NOT NULL,
        status TEXT NOT NULL,
        chunks INTEGER NOT NULL DEFAULT 0,
        origin TEXT NOT NULL DEFAULT 'upload',      -- upload | google_drive | web
        external_id TEXT,                           -- Drive file id or webpage URL
        content_hash TEXT,                          -- SHA-256 of the stored bytes (duplicates)
        created_at TEXT NOT NULL
    );
    CREATE TABLE conversation_files (
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        file_id TEXT NOT NULL REFERENCES files(file_id) ON DELETE CASCADE,
        PRIMARY KEY (conversation_id, file_id)
    );
    CREATE TABLE messages (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        role TEXT NOT NULL,
        content TEXT NOT NULL,
        kind TEXT,
        created_at TEXT NOT NULL
    );
    CREATE TABLE flashcards (
        id TEXT PRIMARY KEY,
        conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
        message_id TEXT REFERENCES messages(id) ON DELETE SET NULL,
        front TEXT NOT NULL,
        back TEXT NOT NULL,
        source TEXT NOT NULL,
        source_url TEXT,
        status TEXT NOT NULL DEFAULT 'unread',      -- unread | done | removed
        label TEXT,                                 -- the set's name: topic or question
        created_at TEXT NOT NULL
    );
    CREATE TABLE app_settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );
    CREATE INDEX idx_messages_conversation ON messages(conversation_id, created_at);
    CREATE INDEX idx_cards_conversation ON flashcards(conversation_id, created_at);
"""


def _columns(con, table):
    return {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}


def _drop_web_enabled(con):
    """v1: web search was replaced by webpage sources; the per-conversation toggle is gone."""
    if "web_enabled" in _columns(con, "conversations"):
        con.execute("ALTER TABLE conversations DROP COLUMN web_enabled")


def _add_card_labels(con):
    """v2: cards are grouped into sets named after the request that made them.

    Existing cards get the text of the student message just before the reply that
    created them.
    """
    if "label" not in _columns(con, "flashcards"):
        con.execute("ALTER TABLE flashcards ADD COLUMN label TEXT")
    con.execute("""
        UPDATE flashcards SET label = (
            SELECT u.content FROM messages a JOIN messages u
              ON u.conversation_id = a.conversation_id AND u.role = 'user' AND u.rowid < a.rowid
            WHERE a.id = flashcards.message_id
            ORDER BY u.rowid DESC LIMIT 1)
        WHERE label IS NULL""")


def file_hash(path):
    """SHA-256 of a file's bytes: identical files give the same hash, even when renamed."""
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _add_file_hashes(con):
    """v3: files remember a hash of their bytes, so the same file is not indexed twice.

    Files already in the library get theirs from the stored copy in data/uploads.
    """
    if "content_hash" not in _columns(con, "files"):
        con.execute("ALTER TABLE files ADD COLUMN content_hash TEXT")
    for row in con.execute("SELECT file_id FROM files WHERE content_hash IS NULL").fetchall():
        stored = next(config.UPLOAD_DIR.glob(f"{row['file_id']}_*"), None)
        if stored:
            con.execute("UPDATE files SET content_hash = ? WHERE file_id = ?",
                        (file_hash(stored), row["file_id"]))


# Append-only. Each step upgrades a database from version i to i + 1; the version is
# stored in SQLite's PRAGMA user_version. To change the schema: edit SCHEMA (for new
# databases) AND append a step here (for existing ones). Steps must be idempotent.
MIGRATIONS = [
    _drop_web_enabled,
    _add_card_labels,
    _add_file_hashes,
]


def init_db():
    with connect() as con:
        version = con.execute("PRAGMA user_version").fetchone()[0]
        fresh = con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' "
                            "AND name = 'conversations'").fetchone() is None
        if fresh:
            con.executescript(SCHEMA)
        else:
            for step in MIGRATIONS[version:]:
                step(con)
        con.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")
    _migrate_legacy_files()
    ensure_conversation()


LEGACY_FILES_IMPORTED = "legacy_files_imported"


def _migrate_legacy_files():
    """Import the old files.json registry once, without deleting it.

    A marker in app_settings records the import, so a file the student deletes later
    is not brought back from files.json on the next startup.
    """
    if get_setting(LEGACY_FILES_IMPORTED) or not config.FILES_DB.exists():
        return
    try:
        legacy = json.loads(config.FILES_DB.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return
    with connect() as con:
        for item in legacy:
            con.execute(
                "INSERT OR IGNORE INTO files (file_id, filename, status, chunks, origin, created_at) "
                "VALUES (?, ?, ?, ?, 'upload', ?)",
                (item["file_id"], item["filename"], item.get("status", "ready"),
                 item.get("chunks", 0), now()),
            )
        con.execute("INSERT OR REPLACE INTO app_settings(key, value) VALUES (?, ?)",
                    (LEGACY_FILES_IMPORTED, now()))


# ---------------------------------------------------------------- conversations
def _insert_conversation(con, cid, title):
    stamp = now()
    con.execute("INSERT INTO conversations (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (cid, title, stamp, stamp))


def ensure_conversation():
    """Make sure a first chat exists; on a fresh install it gets every library file."""
    with connect() as con:
        row = con.execute("SELECT * FROM conversations ORDER BY created_at LIMIT 1").fetchone()
        if row:
            return dict(row)
        cid = "conv_" + uuid.uuid4().hex[:10]
        _insert_conversation(con, cid, "New conversation")
        con.execute("INSERT OR IGNORE INTO conversation_files (conversation_id, file_id) "
                    "SELECT ?, file_id FROM files", (cid,))
        return dict(con.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone())


def create_conversation(title="New conversation"):
    cid = "conv_" + uuid.uuid4().hex[:10]
    with connect() as con:
        _insert_conversation(con, cid, title)
    return get_conversation(cid)


def list_conversations():
    # Correlated subqueries, not two LEFT JOINs: joining messages and flashcards
    # together multiplies rows (messages x cards) before COUNT(DISTINCT) undoes it.
    with connect() as con:
        rows = con.execute("""
            SELECT c.*,
                   (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                   (SELECT COUNT(*) FROM flashcards f WHERE f.conversation_id = c.id
                      AND f.status != 'removed') AS card_count
            FROM conversations c
            ORDER BY c.updated_at DESC
        """).fetchall()
    return [dict(r) for r in rows]


def require_conversation(conversation_id):
    conversation = get_conversation(conversation_id)
    if not conversation:
        raise NotFound("Conversation not found")
    return conversation


def get_conversation(conversation_id):
    with connect() as con:
        row = con.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
    return dict(row) if row else None


def update_conversation(conversation_id, *, title=None):
    if not get_conversation(conversation_id):
        return None
    with connect() as con:
        if title is not None:
            con.execute("UPDATE conversations SET title = ?, updated_at = ? WHERE id = ?",
                        (title, now(), conversation_id))
    return get_conversation(conversation_id)


def touch_conversation(conversation_id):
    with connect() as con:
        con.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now(), conversation_id))


# ---------------------------------------------------------------- files
def add_file(entry):
    with connect() as con:
        con.execute("""INSERT INTO files
            (file_id, filename, status, chunks, origin, external_id, content_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (entry["file_id"], entry["filename"], entry.get("status", "indexing"),
             entry.get("chunks", 0), entry.get("origin", "upload"),
             entry.get("external_id"), entry.get("content_hash"), now()))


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


def find_file_by_hash(content_hash):
    """A library file with exactly these bytes (indexing or ready), or None."""
    with connect() as con:
        row = con.execute("SELECT * FROM files WHERE content_hash = ? AND status IN ('ready', 'indexing') "
                          "ORDER BY created_at LIMIT 1", (content_hash,)).fetchone()
    return dict(row) if row else None


def delete_file(file_id):
    with connect() as con:
        con.execute("DELETE FROM files WHERE file_id = ?", (file_id,))
        # Cards made from this file stay, but their link to it no longer works.
        con.execute("UPDATE flashcards SET source_url = NULL, source = source || ' · file deleted' "
                    "WHERE source_url LIKE ?", (f"/files/{file_id}/content%",))


def attach_file(conversation_id, file_id):
    with connect() as con:
        con.execute("INSERT OR IGNORE INTO conversation_files (conversation_id, file_id) "
                    "VALUES (?, ?)", (conversation_id, file_id))


def detach_file(conversation_id, file_id):
    with connect() as con:
        con.execute("DELETE FROM conversation_files WHERE conversation_id = ? AND file_id = ?",
                    (conversation_id, file_id))


def set_conversation_files(conversation_id, file_ids):
    with connect() as con:
        con.execute("DELETE FROM conversation_files WHERE conversation_id = ?", (conversation_id,))
        con.executemany("INSERT INTO conversation_files (conversation_id, file_id) VALUES (?, ?)",
                        [(conversation_id, fid) for fid in file_ids])
    touch_conversation(conversation_id)


def conversation_file_ids(conversation_id):
    with connect() as con:
        rows = con.execute("SELECT file_id FROM conversation_files WHERE conversation_id = ?",
                           (conversation_id,)).fetchall()
    return [r["file_id"] for r in rows]


# ---------------------------------------------------------------- messages
def _insert_message(con, conversation_id, role, content, kind):
    mid = "msg_" + uuid.uuid4().hex[:12]
    stamp = now()
    con.execute("INSERT INTO messages (id, conversation_id, role, content, kind, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)", (mid, conversation_id, role, content, kind, stamp))
    return {"id": mid, "role": role, "text": content, "kind": kind, "created_at": stamp}


def add_message(conversation_id, role, content, kind=None):
    with connect() as con:
        message = _insert_message(con, conversation_id, role, content, kind)
    touch_conversation(conversation_id)
    return message


def list_messages(conversation_id, limit=100):
    """The latest `limit` messages, oldest first."""
    with connect() as con:
        rows = con.execute("""SELECT id, role, content AS text, kind, created_at FROM messages
            WHERE conversation_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?""",
            (conversation_id, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


def recent_messages(conversation_id, limit=8):
    with connect() as con:
        rows = con.execute("""SELECT role, content FROM messages WHERE conversation_id = ?
            ORDER BY created_at DESC, rowid DESC LIMIT ?""", (conversation_id, limit)).fetchall()
    return [dict(r) for r in reversed(rows)]


# ---------------------------------------------------------------- flashcards
def add_reply_with_cards(conversation_id, text, cards, label=None):
    """Save an assistant success message and its card set in one transaction, so a
    failed write never leaves a "Created 3 flashcards" message with no cards."""
    with connect() as con:
        message = _insert_message(con, conversation_id, "assistant", text, "success")
        stamp = message["created_at"]
        saved = []
        for card in cards:
            cid = "c_" + uuid.uuid4().hex[:10]
            item = {"id": cid, "message_id": message["id"], "label": label,
                    "front": card["front"], "back": card["back"],
                    "source": card["source"], "source_url": card.get("source_url"),
                    "status": "unread", "created_at": stamp}
            con.execute("""INSERT INTO flashcards
                (id, conversation_id, message_id, front, back, source, source_url, status, label,
                 created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (cid, conversation_id, message["id"], item["front"], item["back"],
                 item["source"], item["source_url"], item["status"], label, stamp))
            saved.append(item)
    touch_conversation(conversation_id)
    return message, saved


def list_cards(conversation_id=None, include_removed=False):
    """Cards in creation order. Removed cards are hidden unless include_removed."""
    sql, args = "SELECT * FROM flashcards WHERE 1 = 1", []
    if conversation_id:
        sql += " AND conversation_id = ?"
        args.append(conversation_id)
    if not include_removed:
        sql += " AND status != 'removed'"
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
    """Delete every card in the chat, removed ones included: a fresh start."""
    with connect() as con:
        count = con.execute("SELECT COUNT(*) FROM flashcards WHERE conversation_id = ? "
                            "AND status != 'removed'", (conversation_id,)).fetchone()[0]
        con.execute("DELETE FROM flashcards WHERE conversation_id = ?", (conversation_id,))
    return count


def delete_conversation(conversation_id):
    """Delete a chat with its messages, cards and attachments (files stay in the library)."""
    with connect() as con:
        deleted = con.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,)).rowcount
    return bool(deleted)


# ---------------------------------------------------------------- settings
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
