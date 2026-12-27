import sqlite3
from contextlib import contextmanager

from . import config

# A family has many grandchildren ("child") and many grandparents ("elder"); every child can talk
# to every elder in the family. Each person opens the app through their own secret token link.
SCHEMA = """
CREATE TABLE IF NOT EXISTS family (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    join_code TEXT UNIQUE NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS person (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    family_id INTEGER NOT NULL REFERENCES family(id),
    role TEXT NOT NULL CHECK (role IN ('child', 'elder')),
    token TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    lang TEXT NOT NULL,
    photo TEXT,
    voice_id TEXT,
    consent_at TEXT,
    ui_json TEXT,
    wa_code TEXT UNIQUE,
    wa_phone TEXT UNIQUE,
    wa_last_in TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS message (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    family_id INTEGER NOT NULL REFERENCES family(id),
    child_id INTEGER REFERENCES person(id),
    elder_id INTEGER NOT NULL REFERENCES person(id),
    direction TEXT NOT NULL CHECK (direction IN ('to_elder', 'to_child')),
    kind TEXT NOT NULL DEFAULT 'chat' CHECK (kind IN ('chat', 'weekly')),
    english TEXT NOT NULL,
    native TEXT NOT NULL,
    audio TEXT,
    original_audio TEXT,
    phrase_id INTEGER,
    real_seconds REAL NOT NULL DEFAULT 0,
    total_seconds REAL NOT NULL DEFAULT 0,
    flags_json TEXT,
    note TEXT,
    week TEXT,
    played_at TEXT,
    wa_id TEXT,
    wa_state TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS weekly_once ON message (child_id, elder_id, week) WHERE kind = 'weekly';
CREATE TABLE IF NOT EXISTS phrase (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    child_id INTEGER NOT NULL REFERENCES person(id),
    elder_id INTEGER NOT NULL REFERENCES person(id),
    message_id INTEGER REFERENCES message(id),
    native TEXT NOT NULL,
    roman TEXT NOT NULL,
    english TEXT NOT NULL,
    audio TEXT,
    her_audio TEXT,
    words_json TEXT,
    best REAL NOT NULL DEFAULT 0,
    real_audio TEXT,
    real_seconds REAL NOT NULL DEFAULT 0,
    learned_at TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS practice (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phrase_id INTEGER NOT NULL REFERENCES phrase(id),
    child_id INTEGER NOT NULL REFERENCES person(id),
    heard TEXT,
    score REAL NOT NULL,
    passed INTEGER NOT NULL,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS usage (
    day TEXT PRIMARY KEY,
    count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS quiz (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    child_id INTEGER NOT NULL REFERENCES person(id),
    elder_id INTEGER NOT NULL REFERENCES person(id),
    message_id INTEGER NOT NULL REFERENCES message(id),
    question TEXT NOT NULL,
    answer_native TEXT NOT NULL,
    answer_roman TEXT NOT NULL,
    answer_english TEXT NOT NULL,
    hint_audio TEXT,
    best REAL NOT NULL DEFAULT 0,
    phrase_id INTEGER REFERENCES phrase(id),
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'passed', 'skipped')),
    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (child_id, message_id)
);
"""


# Columns added after the first release; existing databases get them on start.
ADDED_COLUMNS = {"phrase": {"her_audio": "TEXT", "words_json": "TEXT"}}


def init() -> None:
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)
        for table, columns in ADDED_COLUMNS.items():
            existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


@contextmanager
def connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def one(query: str, params: tuple = ()) -> dict | None:
    with connect() as conn:
        row = conn.execute(query, params).fetchone()
    return dict(row) if row else None


def all_rows(query: str, params: tuple = ()) -> list[dict]:
    with connect() as conn:
        return [dict(row) for row in conn.execute(query, params).fetchall()]


def execute(query: str, params: tuple = ()) -> int:
    with connect() as conn:
        return conn.execute(query, params).lastrowid
