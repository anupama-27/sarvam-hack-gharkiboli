"""A ready-made demo family for judges, loaded from demo/ on every start (free hosts wipe their disk).

The demo's voices are synthetic Bulbul voices, not a real person's, and are labelled as such.
Regenerate the assets with `python -m scripts.make_demo`.
"""
import json
import shutil

from . import config, db

CHILD_TOKEN = "demo-manu"
ELDER_TOKEN = "demo-dida"
RENAMED = {"demo-aarav": CHILD_TOKEN, "demo-paati": ELDER_TOKEN}  # the demo used to be in Tamil; keep old links working
DEMO_JSON = config.DEMO_DIR / "demo.json"


def _ago(days: float) -> str:
    return f"datetime('now', '-{float(days)} days')"


def reset_if_stale(hours: int = 24) -> None:
    """Judges may send messages into the shared demo family; put it back as it was once a day."""
    family = db.one("SELECT f.id, f.created_at FROM family f JOIN person p ON p.family_id = f.id WHERE p.token = ?",
                    (CHILD_TOKEN,))
    if family and family["created_at"] < db.one(f"SELECT datetime('now', '-{int(hours)} hours') AS t")["t"]:
        with db.connect() as conn:
            people = "SELECT id FROM person WHERE family_id = ?"
            conn.execute(f"DELETE FROM quiz WHERE child_id IN ({people})", (family["id"],))
            conn.execute(f"DELETE FROM practice WHERE child_id IN ({people})", (family["id"],))
            conn.execute(f"DELETE FROM phrase WHERE child_id IN ({people})", (family["id"],))
            conn.execute("DELETE FROM message WHERE family_id = ?", (family["id"],))
            conn.execute("DELETE FROM person WHERE family_id = ?", (family["id"],))
            conn.execute("DELETE FROM family WHERE id = ?", (family["id"],))
    seed()


def seed() -> None:
    if db.one("SELECT id FROM person WHERE token = ?", (CHILD_TOKEN,)):
        return
    data = json.loads(DEMO_JSON.read_text(encoding="utf-8")) if DEMO_JSON.exists() else {}
    for name in data.get("files", []):  # always copy: a regenerated demo reuses file names
        shutil.copy(config.DEMO_DIR / name, config.MEDIA_DIR / name)
    child, elder = data.get("child", {}), data.get("elder", {})
    with db.connect() as conn:
        family_id = conn.execute("INSERT INTO family (join_code) VALUES ('DEMO00')").lastrowid
        child_id = conn.execute(
            "INSERT INTO person (family_id, role, token, name, lang, voice_id, photo) VALUES (?, 'child', ?, ?, ?, ?, ?)",
            (family_id, CHILD_TOKEN, child.get("name", "Manu"), config.CHILD_LANG, child.get("voice_id"),
             child.get("photo"))).lastrowid
        ui = dict(elder.get("ui", {}))
        if elder.get("said_it"):
            ui[f"said_it:{child_id}"] = elder["said_it"]  # so new real-voice messages in the demo reuse it
        elder_id = conn.execute(
            "INSERT INTO person (family_id, role, token, name, lang, ui_json, photo) VALUES (?, 'elder', ?, ?, ?, ?, ?)",
            (family_id, ELDER_TOKEN, elder.get("name", "Dida"), elder.get("lang", "bn-IN"),
             json.dumps(ui, ensure_ascii=False), elder.get("photo"))).lastrowid
        phrase_ids = []
        for p in data.get("phrases", []):
            learned = _ago(p["learned_days_ago"]) if p.get("learned_days_ago") is not None else "NULL"
            phrase_ids.append(conn.execute(
                "INSERT INTO phrase (child_id, elder_id, native, roman, english, audio, her_audio, words_json, best,"
                f" real_audio, real_seconds, learned_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, {learned},"
                f" {_ago(p['days_ago'])})",
                (child_id, elder_id, p["native"], p["roman"], p["english"], p.get("audio"), p.get("her_audio"),
                 json.dumps(p["words"], ensure_ascii=False) if p.get("words") else None, p.get("best", 0),
                 p.get("real_audio"), p.get("real_seconds", 0))).lastrowid)
        for t in data.get("practice", []):
            conn.execute(f"INSERT INTO practice (phrase_id, child_id, heard, score, passed, created_at)"
                         f" VALUES (?, ?, ?, ?, ?, {_ago(t['days_ago'])})",
                         (phrase_ids[t["phrase"]], child_id, t.get("heard", ""), t["score"], int(t["passed"])))
        for m in data.get("messages", []):
            played = _ago(m["days_ago"]) if m.get("played") else "NULL"
            conn.execute(
                "INSERT INTO message (family_id, child_id, elder_id, direction, kind, english, native, audio,"
                " original_audio, real_seconds, total_seconds, flags_json, note, played_at, created_at)"
                f" VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, {played}, {_ago(m['days_ago'])})",
                (family_id, child_id, elder_id, m["direction"], m.get("kind", "chat"), m["english"], m["native"],
                 m.get("audio"), m.get("original_audio"), m.get("real_seconds", 0), m.get("total_seconds", 0),
                 json.dumps(m.get("flags", {})), m.get("note")))
