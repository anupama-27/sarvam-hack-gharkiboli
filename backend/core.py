"""Pipelines shared by the web app and the WhatsApp bot."""
import difflib
import json
import logging
import secrets
import string
import uuid
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException
from sarvamai.core.api_error import ApiError

from . import audio, config, db, sarvam_svc

log = logging.getLogger("ghar")
SOFT_ERRORS = (ApiError, sarvam_svc.MissingKey, audio.AudioError)
FALLBACK_STARTERS = [
    "What did you cook today?",
    "Tell me a story from when you were my age.",
    "What are you looking forward to this week?",
]
TS = "%Y-%m-%d %H:%M:%S"  # same format as SQLite's CURRENT_TIMESTAMP (UTC)
IS_JUDGE: ContextVar[bool] = ContextVar("is_judge", default=False)


# ---------- small helpers ----------

def now_ts() -> str:
    return datetime.now(timezone.utc).strftime(TS)


def ts_ago(**delta) -> str:
    return (datetime.now(timezone.utc) - timedelta(**delta)).strftime(TS)


def ist_day(ts: str) -> date:
    return datetime.strptime(ts, TS).replace(tzinfo=timezone.utc).astimezone(config.IST).date()


def today_ist() -> date:
    return datetime.now(config.IST).date()


def iso_week(day: date | None = None) -> str:
    year, week, _ = (day or today_ist()).isocalendar()
    return f"{year}-W{week:02d}"


def media_url(name: str | None) -> str | None:
    return f"/media/{name}" if name else None


def save_media(data: bytes, ext: str) -> str:
    name = f"{uuid.uuid4().hex}.{ext}"
    (config.MEDIA_DIR / name).write_bytes(data)
    return name


def read_media(name: str) -> bytes:
    return (config.MEDIA_DIR / name).read_bytes()


def spend(units: int = 1) -> None:
    """Count Sarvam-backed work against the daily cap (judges get a separate, larger one)."""
    judge = IS_JUDGE.get()
    day = ("judge:" if judge else "") + today_ist().isoformat()
    with db.connect() as conn:
        conn.execute("INSERT INTO usage (day, count) VALUES (?, ?) ON CONFLICT(day) DO UPDATE SET count = count + ?",
                     (day, units, units))
        used = conn.execute("SELECT count FROM usage WHERE day = ?", (day,)).fetchone()["count"]
    if used > (config.JUDGE_LIMIT if judge else config.DAILY_LIMIT):
        raise HTTPException(429, "Today's demo limit is used up. Please try again tomorrow.")


# ---------- people ----------

def _code(prefix: str = "") -> str:
    return prefix + "".join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(6))


def translate_ui(lang: str) -> dict:
    try:
        return {key: sarvam_svc.translate(label, config.CHILD_LANG, lang) for key, label in config.ELDER_UI_EN.items()}
    except SOFT_ERRORS:
        return {}  # her screen falls back to icons, and WhatsApp prompts to English


def add_person(family_id: int, role: str, name: str, lang: str, token: str | None = None) -> dict:
    ui = json.dumps(translate_ui(lang)) if role == "elder" else None
    wa_code = _code("GKB") if role == "elder" else None
    person_id = db.execute(
        "INSERT INTO person (family_id, role, token, name, lang, ui_json, wa_code) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (family_id, role, token or secrets.token_urlsafe(9), name.strip(), lang, ui, wa_code))
    return db.one("SELECT * FROM person WHERE id = ?", (person_id,))


def create_family(child_name: str, elder_name: str, elder_lang: str) -> dict:
    family_id = db.execute("INSERT INTO family (join_code) VALUES (?)", (_code(),))
    child = add_person(family_id, "child", child_name, config.CHILD_LANG)
    add_person(family_id, "elder", elder_name, elder_lang)
    return child


def get_person(token: str, role: str) -> dict:
    person = db.one("SELECT * FROM person WHERE token = ? AND role = ?", (token, role))
    if person is None:
        raise HTTPException(404, "This link isn't valid. Ask your family for a new one.")
    return person


def member(family_id: int, person_id: int, role: str) -> dict:
    person = db.one("SELECT * FROM person WHERE id = ? AND family_id = ? AND role = ?", (person_id, family_id, role))
    if person is None:
        raise HTTPException(404, "Not part of this family")
    return person


def people(family_id: int, role: str) -> list[dict]:
    return db.all_rows("SELECT * FROM person WHERE family_id = ? AND role = ? ORDER BY id", (family_id, role))


def ui(elder: dict) -> dict:
    return json.loads(elder["ui_json"] or "{}")


# ---------- views ----------

def message_view(m: dict) -> dict:
    total = m["total_seconds"] or 0
    return {
        "id": m["id"],
        "child_id": m["child_id"],
        "direction": m["direction"],
        "kind": m["kind"],
        "english": m["english"],
        "native": m["native"],
        "note": m["note"],
        "audio_url": media_url(m["audio"]),
        "original_audio_url": media_url(m["original_audio"]),
        "real_share": round(m["real_seconds"] / total, 2) if total else 0,
        "flags": json.loads(m["flags_json"] or "{}"),
        "played": m["played_at"] is not None,
        "whatsapp": m["wa_state"],
        "created_at": m["created_at"],
    }


def phrase_view(p: dict) -> dict:
    return {
        "id": p["id"],
        "native": p["native"],
        "roman": p["roman"],
        "english": p["english"],
        "audio_url": media_url(p["audio"]),
        "her_audio_url": media_url(p.get("her_audio")),
        "words": json.loads(p["words_json"]) if p.get("words_json") else None,
        "real_audio_url": media_url(p["real_audio"]),
        "best": round(p["best"], 2),
        "learned": p["learned_at"] is not None,
    }


def get_message(message_id: int) -> dict:
    return db.one("SELECT * FROM message WHERE id = ?", (message_id,))


def insert_message(**fields) -> dict:
    fields.setdefault("flags_json", json.dumps(fields.pop("flags", {})))
    columns = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    message_id = db.execute(f"INSERT INTO message ({columns}) VALUES ({marks})", tuple(fields.values()))
    return get_message(message_id)


# ---------- grandchild -> grandparent ----------

def said_it_note(child: dict, elder: dict) -> str:
    """'Aarav said this in your language, in their own voice!', in her language; cached per grandchild."""
    labels = ui(elder)
    key = f"said_it:{child['id']}"
    if key not in labels:
        sentence = f"{child['name']} {config.SAID_IT_EN}"
        try:
            labels[key] = sarvam_svc.translate(sentence, config.CHILD_LANG, elder["lang"])
        except SOFT_ERRORS:
            return f"🎉 {sentence}"
        db.execute("UPDATE person SET ui_json = ? WHERE id = ?", (json.dumps(labels, ensure_ascii=False), elder["id"]))
    return f"🎉 {labels[key]}"

def send_to_elder(child: dict, elder: dict, text: str = "", recording: bytes | None = None,
                  phrase_id: int | None = None) -> dict:
    """Training wheels: the phrases the grandchild has learned go out in their REAL voice,
    the rest in their cloned voice, stitched into one voice note in her language."""
    original_audio = None
    if recording:
        spend()
        wav = audio.to_wav(recording)
        original_audio = save_media(audio.to_mp3(wav), "mp3")
        text = sarvam_svc.transcribe(wav, "message.wav", "audio/wav", config.CHILD_LANG)
    text = (text or "").strip()
    if len(text) > config.MAX_MESSAGE_CHARS:
        raise HTTPException(422, f"Keep messages under {config.MAX_MESSAGE_CHARS} characters")
    phrase = None
    if phrase_id:
        phrase = db.one("SELECT * FROM phrase WHERE id = ? AND child_id = ? AND elder_id = ? AND real_audio IS NOT NULL",
                        (phrase_id, child["id"], elder["id"]))
        if phrase is None:
            raise HTTPException(422, "Practise that phrase until it passes, then you can send it in your own voice")
    if not text and not phrase:
        raise HTTPException(422, "Nothing to send. Type a message, record one, or add a phrase you learned.")
    if text and not child["voice_id"]:
        raise HTTPException(409, "Set up your voice first")
    spend()

    segments, english, native, real_seconds = [], [], [], 0.0
    if phrase:
        real = audio.to_wav(read_media(phrase["real_audio"]))
        real_seconds = audio.seconds(real)
        segments.append(real)
        english.append(f"“{phrase['english']}” (in my own voice)")
        native.append(phrase["native"])
    if text:
        translated = sarvam_svc.converse(text, config.CHILD_LANG, elder["lang"])
        segments.append(audio.to_wav(sarvam_svc.speak_cloned(child["voice_id"], translated, elder["lang"])))
        english.append(text)
        native.append(translated)
    voice_note = audio.join(*segments)
    note = said_it_note(child, elder) if phrase else None
    return insert_message(
        family_id=child["family_id"], child_id=child["id"], elder_id=elder["id"], direction="to_elder",
        english=" ".join(english), native=" ".join(native), audio=save_media(audio.to_mp3(voice_note), "mp3"),
        original_audio=original_audio, phrase_id=phrase["id"] if phrase else None, note=note,
        real_seconds=real_seconds, total_seconds=audio.seconds(voice_note))


# ---------- grandparent -> grandchild ----------

def receive_from_elder(elder: dict, recording: bytes | None = None, text: str | None = None,
                       child_id: int | None = None) -> dict:
    """Her voice is never cloned or changed: the grandchild always hears her real recording."""
    spend()
    original_audio = None
    if recording:
        wav = audio.to_wav(recording)
        original_audio = save_media(audio.to_mp3(wav), "mp3")
        text = sarvam_svc.transcribe(wav, "voice.wav", "audio/wav", elder["lang"])
    native = (text or "").strip()
    if not native:
        raise HTTPException(422, "Could not hear anything in that recording")
    english = sarvam_svc.converse(native, elder["lang"], config.CHILD_LANG)
    try:
        flags = sarvam_svc.assess(english)
    except SOFT_ERRORS:
        flags = {}  # the message still goes through without the wellbeing check
    return insert_message(
        family_id=elder["family_id"], child_id=child_id, elder_id=elder["id"], direction="to_child",
        english=english, native=native, original_audio=original_audio, flags=flags)


def learn_from(message_id: int) -> None:
    """Turn one phrase of her message into a lesson for the grandchild it was meant for."""
    m = get_message(message_id)
    if not m or m["direction"] != "to_child" or not m["child_id"]:
        return
    elder = db.one("SELECT * FROM person WHERE id = ?", (m["elder_id"],))
    try:
        picked = sarvam_svc.pick_phrase(m["native"], m["english"], config.ELDER_LANGS[elder["lang"]])
        if not picked:
            return
        known = db.all_rows("SELECT native FROM phrase WHERE child_id = ? AND elder_id = ?", (m["child_id"], elder["id"]))
        if any(sarvam_svc.squash(k["native"]) == sarvam_svc.squash(picked["native"]) for k in known):
            return
        try:
            roman = sarvam_svc.romanise(picked["native"], elder["lang"])
        except SOFT_ERRORS:
            roman = ""
        try:
            slow = save_media(sarvam_svc.narrate(picked["native"], elder["lang"], pace=0.75), "mp3")
        except SOFT_ERRORS:
            slow = None
        her = clip_from_her(m, picked["native"], elder["lang"])
        db.execute("INSERT INTO phrase (child_id, elder_id, message_id, native, roman, english, audio, her_audio)"
                   " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                   (m["child_id"], elder["id"], m["id"], picked["native"], roman, picked["english"], slow, her))
    except SOFT_ERRORS as error:
        log.warning("phrase extraction skipped: %s", error)


CLIP_PASS = 0.7


def clip_from_her(m: dict, phrase: str, lang: str) -> str | None:
    """Cut the phrase out of her own recording, so the grandchild learns it in Paati's voice, not a narrator's."""
    if not m.get("original_audio"):
        return None
    try:
        clip = cut_phrase(audio.to_wav(read_media(m["original_audio"])), m["native"], phrase, lang)
        return save_media(audio.to_mp3(clip), "mp3") if clip else None
    except (*SOFT_ERRORS, HTTPException, OSError) as error:
        log.info("no clip of her voice for this phrase: %s", error)
        return None


def cut_phrase(wav: bytes, transcript: str, phrase: str, lang: str) -> bytes | None:
    """Saaras only times whole utterances, so estimate the span from where the phrase sits in her words, snap it to
    her natural pauses, and keep the cut only if Saaras hears the phrase in it."""
    words, target = sarvam_svc.squash(transcript), sarvam_svc.squash(phrase)
    at = words.find(target)
    if at < 0 or not words:
        return None
    length = audio.seconds(wav)
    start, end = length * at / len(words), length * (at + len(target)) / len(words)
    gaps = [0.0, *audio.pauses(wav), length]
    snapped = (max([g for g in gaps if g <= start + 0.25] or [0.0]), min([g for g in gaps if g >= end - 0.25] or [length]))
    best, best_score = None, 0.0
    for a, b in dict.fromkeys([snapped, (max(0.0, start - 0.15), min(length, end + 0.15))]):
        if b - a < 0.3:
            continue
        clip = audio.cut(wav, a, b)
        spend()
        heard = sarvam_svc.transcribe(clip, "clip.wav", "audio/wav", lang)
        score = difflib.SequenceMatcher(None, sarvam_svc.squash(heard), target).ratio()
        if score > best_score:
            best, best_score = clip, score
        if score >= 0.9:
            break
    return best if best_score >= CLIP_PASS else None


def phrase_words(child: dict, phrase_id: int) -> list[dict]:
    """Word-by-word breakdown, made on first request and kept."""
    phrase = db.one("SELECT * FROM phrase WHERE id = ? AND child_id = ?", (phrase_id, child["id"]))
    if phrase is None:
        raise HTTPException(404, "Phrase not found")
    if phrase["words_json"]:
        return json.loads(phrase["words_json"])
    elder = db.one("SELECT * FROM person WHERE id = ?", (phrase["elder_id"],))
    spend()
    words = sarvam_svc.gloss(phrase["native"], config.ELDER_LANGS[elder["lang"]])
    if words:
        db.execute("UPDATE phrase SET words_json = ? WHERE id = ?", (json.dumps(words, ensure_ascii=False), phrase_id))
    return words


# ---------- learning ----------

def practise(child: dict, phrase_id: int, recording: bytes) -> dict:
    phrase = db.one("SELECT * FROM phrase WHERE id = ? AND child_id = ?", (phrase_id, child["id"]))
    if phrase is None:
        raise HTTPException(404, "Phrase not found")
    elder = db.one("SELECT * FROM person WHERE id = ?", (phrase["elder_id"],))
    wav = audio.to_wav(recording, trim=True)
    if audio.seconds(wav) < 0.4:
        raise HTTPException(422, "That was too short. Hold the button and say the whole phrase.")
    spend()
    heard = sarvam_svc.transcribe(wav, "try.wav", "audio/wav", elder["lang"])
    score = difflib.SequenceMatcher(None, sarvam_svc.squash(heard), sarvam_svc.squash(phrase["native"])).ratio()
    passed = score >= config.PASS_SCORE
    db.execute("INSERT INTO practice (phrase_id, child_id, heard, score, passed) VALUES (?, ?, ?, ?, ?)",
               (phrase_id, child["id"], heard, score, int(passed)))
    if passed and score >= phrase["best"]:
        # Their best passing attempt becomes the real-voice clip that can be sent to her.
        db.execute("UPDATE phrase SET best = ?, real_audio = ?, real_seconds = ?, learned_at = COALESCE(learned_at, ?)"
                   " WHERE id = ?", (score, save_media(audio.to_mp3(wav), "mp3"), audio.seconds(wav), now_ts(), phrase_id))
    elif score > phrase["best"]:
        db.execute("UPDATE phrase SET best = ? WHERE id = ?", (score, phrase_id))
    updated = db.one("SELECT * FROM phrase WHERE id = ?", (phrase_id,))
    return {"score": round(score, 2), "passed": passed, "heard": heard, "phrase": phrase_view(updated),
            "words": sarvam_svc.word_check(phrase["native"], heard)}


# ---------- Paati quizzes you ----------

def quiz_view(q: dict | None) -> dict | None:
    if q is None:
        return None
    asked = get_message(q["message_id"])
    return {
        "id": q["id"],
        "question": q["question"],
        "her_audio_url": media_url(asked["original_audio"]),
        "her_words": asked["native"],
        "answer": q["answer_native"],
        "roman": q["answer_roman"],
        "english": q["answer_english"],
        "hint_audio_url": media_url(q["hint_audio"]),
        "best": round(q["best"], 2),
        "state": q["state"],
        "phrase_id": q["phrase_id"],
    }


def current_quiz(child: dict, elder: dict, skip: bool = False) -> dict | None:
    """The open question for this grandchild, made from her latest voice message not yet used for a quiz."""
    open_quiz = db.one("SELECT * FROM quiz WHERE child_id = ? AND elder_id = ? AND state = 'open' ORDER BY id DESC",
                       (child["id"], elder["id"]))
    if open_quiz and not skip:
        return quiz_view(open_quiz)
    if open_quiz:
        db.execute("UPDATE quiz SET state = 'skipped' WHERE id = ?", (open_quiz["id"],))
    candidates = db.all_rows(
        "SELECT * FROM message m WHERE elder_id = ? AND direction = 'to_child' AND original_audio IS NOT NULL"
        " AND (child_id = ? OR child_id IS NULL)"
        " AND NOT EXISTS (SELECT 1 FROM quiz q WHERE q.child_id = ? AND q.message_id = m.id)"
        " ORDER BY id DESC LIMIT 3", (elder["id"], child["id"], child["id"]))
    for m in candidates:
        try:
            spend(2)
            try:
                called = sarvam_svc.transliterate(elder["name"], config.CHILD_LANG, elder["lang"])
            except SOFT_ERRORS:
                called = elder["name"]
            made = sarvam_svc.make_quiz(m["native"], m["english"], config.ELDER_LANGS[elder["lang"]], called)
            if not made or not sarvam_svc.in_script(made["answer"], elder["lang"]):
                db.execute("INSERT INTO quiz (child_id, elder_id, message_id, question, answer_native, answer_roman,"
                           " answer_english, state) VALUES (?, ?, ?, '', '', '', '', 'skipped')",
                           (child["id"], elder["id"], m["id"]))
                continue
            try:
                roman = sarvam_svc.romanise(made["answer"], elder["lang"])
            except SOFT_ERRORS:
                roman = ""
            try:
                hint = save_media(sarvam_svc.narrate(made["answer"], elder["lang"], pace=0.75), "mp3")
            except SOFT_ERRORS:
                hint = None
        except SOFT_ERRORS as error:
            log.warning("quiz generation skipped: %s", error)
            return None
        question = made["question"].replace("GRANDPARENT", elder["name"])
        quiz_id = db.execute(
            "INSERT INTO quiz (child_id, elder_id, message_id, question, answer_native, answer_roman, answer_english,"
            " hint_audio) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (child["id"], elder["id"], m["id"], question, made["answer"], roman, made["english"], hint))
        return quiz_view(db.one("SELECT * FROM quiz WHERE id = ?", (quiz_id,)))
    return None


def answer_quiz(child: dict, quiz_id: int, recording: bytes) -> dict:
    """Score a spoken answer; a passing one becomes a learned phrase, ready to send to her in the real voice."""
    q = db.one("SELECT * FROM quiz WHERE id = ? AND child_id = ? AND state != 'skipped'", (quiz_id, child["id"]))
    if q is None:
        raise HTTPException(404, "Question not found")
    elder = db.one("SELECT * FROM person WHERE id = ?", (q["elder_id"],))
    wav = audio.to_wav(recording, trim=True)
    if audio.seconds(wav) < 0.4:
        raise HTTPException(422, "That was too short. Hold the button and say the whole answer.")
    spend()
    heard = sarvam_svc.transcribe(wav, "answer.wav", "audio/wav", elder["lang"])
    score = difflib.SequenceMatcher(None, sarvam_svc.squash(heard), sarvam_svc.squash(q["answer_native"])).ratio()
    passed = score >= config.PASS_SCORE
    if passed and score >= q["best"]:
        clip = save_media(audio.to_mp3(wav), "mp3")
        if q["phrase_id"]:
            db.execute("UPDATE phrase SET best = ?, real_audio = ?, real_seconds = ? WHERE id = ?",
                       (score, clip, audio.seconds(wav), q["phrase_id"]))
            phrase_id = q["phrase_id"]
        else:
            phrase_id = db.execute(
                "INSERT INTO phrase (child_id, elder_id, message_id, native, roman, english, audio, best, real_audio,"
                " real_seconds, learned_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (child["id"], elder["id"], q["message_id"], q["answer_native"], q["answer_roman"], q["answer_english"],
                 q["hint_audio"], score, clip, audio.seconds(wav), now_ts()))
        db.execute("UPDATE quiz SET best = ?, phrase_id = ?, state = 'passed' WHERE id = ?", (score, phrase_id, quiz_id))
    elif score > q["best"]:
        db.execute("UPDATE quiz SET best = ? WHERE id = ?", (score, quiz_id))
    updated = db.one("SELECT * FROM quiz WHERE id = ?", (quiz_id,))
    if updated["phrase_id"]:
        db.execute("INSERT INTO practice (phrase_id, child_id, heard, score, passed) VALUES (?, ?, ?, ?, ?)",
                   (updated["phrase_id"], child["id"], heard, score, int(passed)))
    return {"score": round(score, 2), "passed": passed, "heard": heard, "quiz": quiz_view(updated),
            "words": sarvam_svc.word_check(q["answer_native"], heard)}


def streak(child_id: int) -> int:
    """Consecutive days (IST) with a passed practice or a real-voice message."""
    rows = db.all_rows("SELECT created_at FROM practice WHERE child_id = ? AND passed = 1 UNION ALL "
                       "SELECT created_at FROM message WHERE child_id = ? AND direction = 'to_elder' AND real_seconds > 0",
                       (child_id, child_id))
    days = {ist_day(r["created_at"]) for r in rows}
    day = today_ist()
    if day not in days:
        day -= timedelta(days=1)  # today isn't over yet, so yesterday still keeps the streak alive
    count = 0
    while day in days:
        count += 1
        day -= timedelta(days=1)
    return count


def progress(child: dict, elder: dict) -> dict:
    phrases = db.all_rows("SELECT * FROM phrase WHERE child_id = ? AND elder_id = ? ORDER BY id DESC LIMIT 50",
                          (child["id"], elder["id"]))
    sent = db.all_rows("SELECT real_seconds, total_seconds, created_at FROM message WHERE child_id = ? AND elder_id = ?"
                       " AND direction = 'to_elder' AND kind = 'chat' AND created_at >= ?",
                       (child["id"], elder["id"], ts_ago(days=28)))
    weeks = []
    for back in range(3, -1, -1):
        label = iso_week(today_ist() - timedelta(weeks=back))
        rows = [r for r in sent if iso_week(ist_day(r["created_at"])) == label]
        total = sum(r["total_seconds"] for r in rows)
        weeks.append({"week": label, "messages": len(rows),
                      "real_share": round(sum(r["real_seconds"] for r in rows) / total, 2) if total else 0})
    return {
        "phrases": [phrase_view(p) for p in phrases],
        "learned": sum(1 for p in phrases if p["learned_at"]),
        "streak": streak(child["id"]),
        "weeks": weeks,
    }


# ---------- family care ----------

def wellbeing(child: dict, elder: dict) -> dict:
    """Prism scores of everything she said to anyone in the family, as weekly trends."""
    heard = db.all_rows("SELECT * FROM message WHERE elder_id = ? AND direction = 'to_child' AND created_at >= ?"
                        " ORDER BY id", (elder["id"], ts_ago(days=28)))
    weeks = []
    for back in range(3, -1, -1):
        label = iso_week(today_ist() - timedelta(weeks=back))
        flags = [json.loads(m["flags_json"] or "{}") for m in heard if iso_week(ist_day(m["created_at"])) == label]
        scored = [f for f in flags if f]
        avg = lambda key: round(sum(f.get(key, 0) for f in scored) / len(scored), 2) if scored else None  # noqa: E731
        weeks.append({"week": label, "messages": len(flags), "health": avg("health"), "lonely": avg("lonely")})
    alerts = [
        {"english": m["english"], "created_at": m["created_at"], "flags": json.loads(m["flags_json"] or "{}")}
        for m in heard if any(v >= config.ALERT_THRESHOLD for v in json.loads(m["flags_json"] or "{}").values())
    ][-3:]
    last_sent = db.one("SELECT MAX(created_at) AS at FROM message WHERE child_id = ? AND elder_id = ? AND direction = 'to_elder'",
                       (child["id"], elder["id"]))["at"]
    days_quiet = (today_ist() - ist_day(last_sent)).days if last_sent else None
    nudge = None
    if days_quiet is not None and days_quiet >= config.NUDGE_DAYS:
        nudge = f"You haven't sent {elder['name']} anything in {days_quiet} days. A 10-second hello is enough."
    return {"weeks": weeks, "alerts": alerts, "days_quiet": days_quiet, "nudge": nudge}


def starters(child: dict, elder: dict) -> list[str]:
    rows = db.all_rows("SELECT direction, english FROM message WHERE child_id = ? AND elder_id = ? AND kind = 'chat'"
                       " ORDER BY id DESC LIMIT 6", (child["id"], elder["id"]))
    recent = "\n".join(f"{'Me' if r['direction'] == 'to_elder' else elder['name']}: {r['english']}"
                       for r in reversed(rows)) or "(no messages yet)"
    language = config.ELDER_LANGS[elder["lang"]]
    system = (
        "You help a grandchild who does not speak their grandparent's language start warm, simple conversations. "
        f"If an Indian festival commonly celebrated by {language} speakers falls within the next three weeks, make "
        "one suggestion about it, without stating an exact date. Reply with only a JSON array of exactly 3 short "
        "English messages (max 15 words each) the grandchild could send. No explanations."
    )
    user = (f"Grandparent: {elder['name']}, speaks {language}.\nRecent conversation:\n{recent}\n"
            f"Today is {today_ist().strftime('%A, %d %B %Y')}.")
    try:
        spend()
        items = sarvam_svc.parse_json_list(sarvam_svc.chat(system, user, max_tokens=300))[:3]
    except (*SOFT_ERRORS, HTTPException):
        items = []
    return items or FALLBACK_STARTERS


def weekly_note(child: dict, elder: dict) -> dict:
    """A short narrated note telling her what her grandchild learned in her language this week."""
    week = iso_week()
    existing = db.one("SELECT * FROM message WHERE kind = 'weekly' AND child_id = ? AND elder_id = ? AND week = ?",
                      (child["id"], elder["id"], week))
    if existing:
        return existing
    since = ts_ago(days=7)
    learned = db.all_rows("SELECT native, english FROM phrase WHERE child_id = ? AND elder_id = ? AND learned_at >= ?",
                          (child["id"], elder["id"], since))
    tries = db.one("SELECT COUNT(*) AS n FROM practice p JOIN phrase f ON f.id = p.phrase_id"
                   " WHERE p.child_id = ? AND f.elder_id = ? AND p.created_at >= ?", (child["id"], elder["id"], since))["n"]
    spoken = db.one("SELECT COUNT(*) AS n FROM message WHERE child_id = ? AND elder_id = ? AND real_seconds > 0"
                    " AND created_at >= ?", (child["id"], elder["id"], since))["n"]
    if not (learned or tries or spoken):
        raise HTTPException(409, "Practise at least one phrase this week first")
    spend(2)
    phrases = "; ".join(f"{p['native']} ({p['english']})" for p in learned) or "none yet"
    facts = (f"Grandchild: {child['name']}. Grandparent: {elder['name']}.\n"
             f"Phrases learned this week: {phrases}.\n"
             f"Practice attempts: {tries}. Messages sent in their own real voice: {spoken}.")
    system = ("Write a warm voice note (2 or 3 sentences, at most 60 words, spoken style, no emojis, no lists) from "
              "the family app to a grandparent, telling them what their grandchild is learning in their language "
              "this week. Quote the learned phrases exactly as given. End by inviting them to reply.")
    english = sarvam_svc.chat(system, facts, max_tokens=300)
    native = sarvam_svc.converse(english, config.CHILD_LANG, elder["lang"])
    clip = audio.to_wav(sarvam_svc.narrate(native[:1500], elder["lang"]))
    return insert_message(
        family_id=child["family_id"], child_id=child["id"], elder_id=elder["id"], direction="to_elder",
        kind="weekly", week=week, english=english, native=native,
        audio=save_media(audio.to_mp3(clip), "mp3"), total_seconds=audio.seconds(clip))


def mark_played(elder_id: int, message_id: int) -> None:
    db.execute("UPDATE message SET played_at = COALESCE(played_at, ?) WHERE id = ? AND elder_id = ? AND direction = 'to_elder'",
               (now_ts(), message_id, elder_id))
