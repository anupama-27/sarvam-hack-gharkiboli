import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS family (
    code TEXT PRIMARY KEY,
    child_name TEXT NOT NULL,
    grandma_name TEXT NOT NULL,
    grandma_lang TEXT NOT NULL,
    voice_id TEXT,
    consent_at TEXT,
    photo TEXT,
    ui_json TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS message (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    family_code TEXT NOT NULL REFERENCES family(code),
    direction TEXT NOT NULL CHECK (direction IN ('to_grandma', 'to_child')),
    original_text TEXT NOT NULL,
    translated_text TEXT NOT NULL,
    audio TEXT,
    original_audio TEXT,
    flags_json TEXT,
    played_at TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS podcast (
    family_code TEXT NOT NULL REFERENCES family(code),
    week TEXT NOT NULL,
    script_en TEXT NOT NULL,
    audio TEXT NOT NULL,
    PRIMARY KEY (family_code, week)
);
"""


def init() -> None:
    config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
    with connect() as conn:
        conn.executescript(SCHEMA)


@contextmanager
def connect():
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
