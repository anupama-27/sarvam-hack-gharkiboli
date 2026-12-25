import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sarvamai.core.api_error import ApiError

from . import config, db, sarvam_svc

config.MEDIA_DIR.mkdir(parents=True, exist_ok=True)
db.init()

app = FastAPI(title="Ghar Ki Boli")
app.mount("/media", StaticFiles(directory=config.MEDIA_DIR), name="media")
app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR / "static"), name="static")

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_PHOTO_BYTES = 5 * 1024 * 1024
IMAGE_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
FALLBACK_STARTERS = [
    "What did you cook today?",
    "Tell me a story from when you were my age.",
    "What are you looking forward to this week?",
]


@app.exception_handler(ApiError)
async def sarvam_error(_: Request, exc: ApiError):
    if exc.status_code == 402:
        detail = "Sarvam credits are exhausted. Add credits in the Sarvam dashboard."
    else:
        detail = f"Sarvam API error ({exc.status_code}): {exc.body}"
    return JSONResponse({"detail": detail}, status_code=502)


@app.exception_handler(sarvam_svc.MissingKey)
async def missing_key(_: Request, exc: sarvam_svc.MissingKey):
    return JSONResponse({"detail": str(exc)}, status_code=503)


def media_url(name: str | None) -> str | None:
    return f"/media/{name}" if name else None


def save_media(data: bytes, ext: str) -> str:
    name = f"{uuid.uuid4().hex}.{ext}"
    (config.MEDIA_DIR / name).write_bytes(data)
    return name


def audio_ext(upload: UploadFile) -> str:
    kind = (upload.content_type or "").split(";")[0]
    return {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/mpeg": "mp3",
            "audio/wav": "wav", "audio/x-wav": "wav"}.get(kind, "bin")


async def read_upload(upload: UploadFile, limit: int) -> bytes:
    data = await upload.read(limit + 1)
    if not data:
        raise HTTPException(422, "The file is empty")
    if len(data) > limit:
        raise HTTPException(413, "The file is too large")
    return data


def get_family(code: str) -> dict:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM family WHERE code = ?", (code,)).fetchone()
    if row is None:
        raise HTTPException(404, "Family not found")
    return dict(row)


def family_view(family: dict) -> dict:
    return {
        "code": family["code"],
        "child_name": family["child_name"],
        "grandma_name": family["grandma_name"],
        "grandma_lang": family["grandma_lang"],
        "grandma_lang_label": config.GRANDMA_LANGS[family["grandma_lang"]],
        "has_voice": bool(family["voice_id"]),
        "photo_url": media_url(family["photo"]),
        "ui": json.loads(family["ui_json"] or "{}"),
    }


def message_view(row) -> dict:
    return {
        "id": row["id"],
        "direction": row["direction"],
        "original_text": row["original_text"],
        "translated_text": row["translated_text"],
        "audio_url": media_url(row["audio"]),
        "original_audio_url": media_url(row["original_audio"]),
        "flags": json.loads(row["flags_json"] or "{}"),
        "played": row["played_at"] is not None,
        "created_at": row["created_at"],
    }


def insert_message(code: str, direction: str, original: str, translated: str,
                   audio: str | None, original_audio: str | None, flags: dict | None = None) -> dict:
    with db.connect() as conn:
        cursor = conn.execute(
            "INSERT INTO message (family_code, direction, original_text, translated_text,"
            " audio, original_audio, flags_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (code, direction, original, translated, audio, original_audio, json.dumps(flags or {})),
        )
        row = conn.execute("SELECT * FROM message WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return message_view(row)


class FamilyIn(BaseModel):
    child_name: str = Field(min_length=1, max_length=40)
    grandma_name: str = Field(min_length=1, max_length=40)
    grandma_lang: str


@app.post("/api/families")
def create_family(body: FamilyIn):
    if body.grandma_lang not in config.GRANDMA_LANGS:
        raise HTTPException(422, "Unsupported language")
    ui: dict[str, str] = {}
    try:
        for key, label in config.GRANDMA_UI_EN.items():
            ui[key] = sarvam_svc.translate(label, config.CHILD_LANG, body.grandma_lang)
    except (ApiError, sarvam_svc.MissingKey):
        ui = {}  # Grandma's screen falls back to icons only
    code = secrets.token_urlsafe(6)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO family (code, child_name, grandma_name, grandma_lang, ui_json)"
            " VALUES (?, ?, ?, ?, ?)",
            (code, body.child_name.strip(), body.grandma_name.strip(), body.grandma_lang, json.dumps(ui)),
        )
    return {"code": code}


@app.get("/api/languages")
def languages():
    return config.GRANDMA_LANGS


@app.get("/api/families/{code}")
def read_family(code: str):
    return family_view(get_family(code))


@app.post("/api/families/{code}/voice")
async def set_voice(code: str, audio: UploadFile = File(...), consent: str = Form("")):
    family = get_family(code)
    if consent != "true":
        raise HTTPException(422, "Consent is required to clone a voice")
    wav = await read_upload(audio, MAX_AUDIO_BYTES)
    voice_id = sarvam_svc.create_voice(wav, f"ghar-ki-boli-{code}")
    with db.connect() as conn:
        conn.execute("UPDATE family SET voice_id = ?, consent_at = ? WHERE code = ?",
                     (voice_id, datetime.now(timezone.utc).isoformat(), code))
    return family_view({**family, "voice_id": voice_id})


@app.post("/api/families/{code}/photo")
async def set_photo(code: str, photo: UploadFile = File(...)):
    get_family(code)
    ext = IMAGE_EXTENSIONS.get(photo.content_type or "")
    if ext is None:
        raise HTTPException(422, "Photo must be a JPEG, PNG or WebP image")
    name = save_media(await read_upload(photo, MAX_PHOTO_BYTES), ext)
    with db.connect() as conn:
        conn.execute("UPDATE family SET photo = ? WHERE code = ?", (name, code))
    return {"photo_url": media_url(name)}


@app.post("/api/families/{code}/messages/to-grandma")
async def send_to_grandma(code: str, text: str = Form(""), audio: UploadFile | None = File(None)):
    family = get_family(code)
    if not family["voice_id"]:
        raise HTTPException(409, "Set up your voice first")
    original_audio = None
    if audio is not None:
        data = await read_upload(audio, MAX_AUDIO_BYTES)
        original_audio = save_media(data, audio_ext(audio))
        text = sarvam_svc.transcribe(data, audio.filename or "message", audio.content_type or "audio/webm",
                                     config.CHILD_LANG)
    text = text.strip()
    if not text:
        raise HTTPException(422, "Nothing to send. Type a message or record one.")
    if len(text) > config.MAX_MESSAGE_CHARS:
        raise HTTPException(422, f"Keep messages under {config.MAX_MESSAGE_CHARS} characters")
    lang = family["grandma_lang"]
    translated = sarvam_svc.translate(text, config.CHILD_LANG, lang, colloquial=True)
    speech = save_media(sarvam_svc.speak_cloned(family["voice_id"], translated, lang), "mp3")
    return insert_message(code, "to_grandma", text, translated, speech, original_audio)


@app.post("/api/families/{code}/messages/to-child")
async def send_to_child(code: str, audio: UploadFile = File(...)):
    family = get_family(code)
    data = await read_upload(audio, MAX_AUDIO_BYTES)
    original_audio = save_media(data, audio_ext(audio))
    lang = family["grandma_lang"]
    native = sarvam_svc.transcribe(data, audio.filename or "message", audio.content_type or "audio/webm", lang)
    if not native:
        raise HTTPException(422, "Could not hear anything in that recording")
    english = sarvam_svc.translate(native, lang, config.CHILD_LANG)
    try:
        flags = sarvam_svc.assess(english)
    except (ApiError, sarvam_svc.MissingKey):
        flags = {}  # the message still goes through without the wellbeing check
    return insert_message(code, "to_child", native, english, None, original_audio, flags)


@app.get("/api/families/{code}/messages")
def list_messages(code: str, viewer: str = "child"):
    get_family(code)
    query = "SELECT * FROM message WHERE family_code = ?"
    if viewer == "grandma":
        query += " AND direction = 'to_grandma'"
    with db.connect() as conn:
        rows = conn.execute(f"{query} ORDER BY id DESC LIMIT 100", (code,)).fetchall()
    return [message_view(row) for row in reversed(rows)]


@app.post("/api/families/{code}/messages/{message_id}/played")
def mark_played(code: str, message_id: int):
    get_family(code)
    with db.connect() as conn:
        conn.execute(
            "UPDATE message SET played_at = COALESCE(played_at, ?) WHERE id = ? AND family_code = ?",
            (datetime.now(timezone.utc).isoformat(), message_id, code),
        )
    return {"ok": True}


@app.get("/api/families/{code}/starters")
def starters(code: str):
    family = get_family(code)
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT direction, translated_text, original_text FROM message WHERE family_code = ?"
            " ORDER BY id DESC LIMIT 6", (code,)).fetchall()
    recent = "\n".join(
        f"{'Me' if r['direction'] == 'to_grandma' else family['grandma_name']}: "
        f"{r['original_text'] if r['direction'] == 'to_grandma' else r['translated_text']}"
        for r in reversed(rows)) or "(no messages yet)"
    system = (
        "You help a grandchild who does not speak their grandmother's language start warm, simple "
        "conversations with her. Reply with only a JSON array of exactly 3 short English messages "
        "(max 15 words each) the grandchild could send. No explanations."
    )
    user = (f"Grandmother: {family['grandma_name']}, speaks {config.GRANDMA_LANGS[family['grandma_lang']]}.\n"
            f"Recent conversation:\n{recent}\nToday is {datetime.now().strftime('%A, %d %B')}.")
    try:
        items = sarvam_svc.parse_json_list(sarvam_svc.chat(system, user, max_tokens=300))[:3]
    except (ApiError, sarvam_svc.MissingKey):
        items = []
    return {"starters": items or FALLBACK_STARTERS}


def iso_week() -> str:
    year, week, _ = datetime.now().isocalendar()
    return f"{year}-W{week:02d}"


def trim_to_sentence(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "), cut.rfind("."))
    return cut[: end + 1] if end > 0 else cut


@app.get("/api/families/{code}/podcast")
def read_podcast(code: str):
    get_family(code)
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM podcast WHERE family_code = ? AND week = ?",
                           (code, iso_week())).fetchone()
    if row is None:
        return {"podcast": None}
    return {"podcast": {"week": row["week"], "script_en": row["script_en"], "audio_url": media_url(row["audio"])}}


@app.post("/api/families/{code}/podcast")
def make_podcast(code: str):
    family = get_family(code)
    existing = read_podcast(code)["podcast"]
    if existing:
        return {"podcast": existing}
    since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d %H:%M:%S")
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT direction, original_text, translated_text FROM message"
            " WHERE family_code = ? AND created_at >= ? ORDER BY id LIMIT 30", (code, since)).fetchall()
    if not rows:
        raise HTTPException(409, "Send a few messages this week first")
    lines = "\n".join(
        f"{family['child_name'] if r['direction'] == 'to_grandma' else family['grandma_name']}: "
        f"{r['original_text'] if r['direction'] == 'to_grandma' else r['translated_text']}" for r in rows)
    system = (
        "You write a warm, short family podcast episode (about 90 words, spoken style, no stage "
        "directions, no emojis) that recaps a week of messages between a grandchild and grandmother. "
        "Address the grandmother directly and end with one loving line."
    )
    script = trim_to_sentence(sarvam_svc.chat(system, f"This week's messages:\n{lines}", max_tokens=500), 900)
    lang = family["grandma_lang"]
    spoken = sarvam_svc.translate(script, config.CHILD_LANG, lang)
    audio = save_media(sarvam_svc.narrate(spoken[:2500], lang), "mp3")
    with db.connect() as conn:
        conn.execute("INSERT INTO podcast (family_code, week, script_en, audio) VALUES (?, ?, ?, ?)",
                     (code, iso_week(), script, audio))
    return {"podcast": {"week": iso_week(), "script_en": script, "audio_url": media_url(audio)}}


def page(name: str) -> FileResponse:
    return FileResponse(config.FRONTEND_DIR / name, headers={"Cache-Control": "no-store"})


@app.get("/")
def home():
    return page("index.html")


@app.get("/c/{code}")
def child_page(code: str):
    get_family(code)
    return page("child.html")


@app.get("/g/{code}")
def grandma_page(code: str):
    family = get_family(code)
    html = (config.FRONTEND_DIR / "grandma.html").read_text(encoding="utf-8")
    html = html.replace("__CODE__", code).replace("__ICON__", media_url(family["photo"]) or "/static/icon-512.png")
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/g/{code}/manifest.webmanifest")
def grandma_manifest(code: str):
    family = get_family(code)
    icon = media_url(family["photo"]) or "/static/icon-512.png"
    return JSONResponse({
        "name": family["child_name"],
        "short_name": family["child_name"],
        "start_url": f"/g/{code}",
        "scope": f"/g/{code}",
        "display": "standalone",
        "background_color": "#fff7ed",
        "theme_color": "#ea580c",
        "icons": [{"src": icon, "sizes": "512x512", "purpose": "any"}],
    }, media_type="application/manifest+json")
