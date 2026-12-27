import secrets

from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sarvamai.core.api_error import ApiError

from . import audio, config, core, db, demo, sarvam_svc, whatsapp

db.init()
demo.reset_if_stale()

app = FastAPI(title="Ghar Ki Boli")
app.mount("/media", StaticFiles(directory=config.MEDIA_DIR), name="media")
app.mount("/static", StaticFiles(directory=config.FRONTEND_DIR / "static"), name="static")
JUDGE_COOKIE = "gkb_judge"


def is_judge_code(value: str | None) -> bool:
    return bool(config.JUDGE_CODE) and value is not None and secrets.compare_digest(value, config.JUDGE_CODE)


@app.middleware("http")
async def judge_access(request: Request, call_next):
    """A judge link (?judge=CODE) sets a cookie; requests carrying it use the judges' larger daily limit."""
    from_link = is_judge_code(request.query_params.get("judge"))
    core.IS_JUDGE.set(from_link or is_judge_code(request.cookies.get(JUDGE_COOKIE)))
    response = await call_next(request)
    if from_link:
        response.set_cookie(JUDGE_COOKIE, config.JUDGE_CODE, max_age=30 * 86400, httponly=True, samesite="lax")
    return response

MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_PHOTO_BYTES = 5 * 1024 * 1024
IMAGE_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}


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


@app.exception_handler(audio.AudioError)
async def bad_audio(_: Request, exc: audio.AudioError):
    return JSONResponse({"detail": "Could not read that recording. Please try again."}, status_code=422)


async def read_upload(upload: UploadFile, limit: int) -> bytes:
    data = await upload.read(limit + 1)
    if not data:
        raise HTTPException(422, "The file is empty")
    if len(data) > limit:
        raise HTTPException(413, "The file is too large")
    return data


async def save_photo(photo: UploadFile) -> str:
    ext = IMAGE_EXTENSIONS.get(photo.content_type or "")
    if ext is None:
        raise HTTPException(422, "Photo must be a JPEG, PNG or WebP image")
    return core.save_media(await read_upload(photo, MAX_PHOTO_BYTES), ext)


def check_lang(lang: str) -> None:
    if lang not in config.ELDER_LANGS:
        raise HTTPException(422, "Unsupported language")


# ---------- setup ----------

class FamilyIn(BaseModel):
    child_name: str = Field(min_length=1, max_length=40)
    elder_name: str = Field(min_length=1, max_length=40)
    elder_lang: str


class PersonIn(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    lang: str = config.CHILD_LANG


@app.post("/api/families")
def create_family(body: FamilyIn):
    check_lang(body.elder_lang)
    return {"child_token": core.create_family(body.child_name, body.elder_name, body.elder_lang)["token"]}


@app.get("/api/languages")
def languages():
    return config.ELDER_LANGS


def family_by_code(code: str) -> dict:
    family = db.one("SELECT * FROM family WHERE join_code = ?", (code,))
    if family is None:
        raise HTTPException(404, "This invite link isn't valid")
    return family


@app.get("/api/join/{code}")
def join_info(code: str):
    family = family_by_code(code)
    return {"elders": [e["name"] for e in core.people(family["id"], "elder")],
            "children": [c["name"] for c in core.people(family["id"], "child")]}


@app.post("/api/join/{code}")
def join(code: str, body: PersonIn):
    family = family_by_code(code)
    return {"child_token": core.add_person(family["id"], "child", body.name, config.CHILD_LANG)["token"]}


# ---------- grandchild ----------

def elder_view(elder: dict) -> dict:
    return {
        "id": elder["id"],
        "name": elder["name"],
        "lang": elder["lang"],
        "lang_label": config.ELDER_LANGS[elder["lang"]],
        "photo_url": core.media_url(elder["photo"]),
        "web_link": f"/e/{elder['token']}",
        "whatsapp_link": whatsapp.invite_link(elder),
        "whatsapp_connected": bool(elder["wa_phone"]),
    }


def child_and_elder(token: str, elder_id: int) -> tuple[dict, dict]:
    child = core.get_person(token, "child")
    return child, core.member(child["family_id"], elder_id, "elder")


@app.get("/api/c/{token}")
def child_home(token: str):
    child = core.get_person(token, "child")
    family = db.one("SELECT * FROM family WHERE id = ?", (child["family_id"],))
    return {
        "me": {"id": child["id"], "name": child["name"], "has_voice": bool(child["voice_id"]),
               "photo_url": core.media_url(child["photo"])},
        "elders": [elder_view(e) for e in core.people(child["family_id"], "elder")],
        "children": [{"id": c["id"], "name": c["name"], "has_voice": bool(c["voice_id"])}
                     for c in core.people(child["family_id"], "child")],
        "join_link": f"/join/{family['join_code']}",
        "whatsapp_enabled": whatsapp.enabled(),
    }


@app.post("/api/c/{token}/voice")
async def set_voice(token: str, audio_file: UploadFile = File(..., alias="audio"), consent: str = Form("")):
    child = core.get_person(token, "child")
    if consent != "true":
        raise HTTPException(422, "Consent is required to clone a voice")
    wav = await read_upload(audio_file, MAX_AUDIO_BYTES)
    core.spend()
    voice_id = sarvam_svc.create_voice(wav, f"ghar-ki-boli-{child['id']}")
    db.execute("UPDATE person SET voice_id = ?, consent_at = ? WHERE id = ?", (voice_id, core.now_ts(), child["id"]))
    return {"has_voice": True}


@app.delete("/api/c/{token}/voice")
def delete_voice(token: str):
    child = core.get_person(token, "child")
    if token == demo.CHILD_TOKEN:
        raise HTTPException(403, "The demo family's voice is shared by everyone trying the demo, so it can't be deleted")
    db.execute("UPDATE person SET voice_id = NULL, consent_at = NULL WHERE id = ?", (child["id"],))
    return {"has_voice": False}


@app.post("/api/c/{token}/photo")
async def set_child_photo(token: str, photo: UploadFile = File(...)):
    child = core.get_person(token, "child")
    name = await save_photo(photo)
    db.execute("UPDATE person SET photo = ? WHERE id = ?", (name, child["id"]))
    return {"photo_url": core.media_url(name)}


@app.post("/api/c/{token}/elders")
def add_elder(token: str, body: PersonIn):
    child = core.get_person(token, "child")
    check_lang(body.lang)
    return elder_view(core.add_person(child["family_id"], "elder", body.name, body.lang))


@app.post("/api/c/{token}/elders/{elder_id}/photo")
async def set_elder_photo(token: str, elder_id: int, photo: UploadFile = File(...)):
    _, elder = child_and_elder(token, elder_id)
    name = await save_photo(photo)
    db.execute("UPDATE person SET photo = ? WHERE id = ?", (name, elder["id"]))
    return {"photo_url": core.media_url(name)}


@app.get("/api/c/{token}/elders/{elder_id}/messages")
def child_messages(token: str, elder_id: int):
    child, elder = child_and_elder(token, elder_id)
    rows = db.all_rows("SELECT * FROM message WHERE child_id = ? AND elder_id = ? ORDER BY id DESC LIMIT 100",
                       (child["id"], elder["id"]))
    return [core.message_view(m) for m in reversed(rows)]


@app.post("/api/c/{token}/elders/{elder_id}/messages")
async def send_message(token: str, elder_id: int, tasks: BackgroundTasks, text: str = Form(""),
                       phrase_id: int | None = Form(None), audio_file: UploadFile | None = File(None, alias="audio")):
    child, elder = child_and_elder(token, elder_id)
    recording = await read_upload(audio_file, MAX_AUDIO_BYTES) if audio_file is not None else None
    message = core.send_to_elder(child, elder, text=text, recording=recording, phrase_id=phrase_id)
    tasks.add_task(whatsapp.deliver, message["id"])
    return core.message_view(message)


@app.get("/api/c/{token}/elders/{elder_id}/starters")
def get_starters(token: str, elder_id: int):
    return {"starters": core.starters(*child_and_elder(token, elder_id))}


@app.get("/api/c/{token}/elders/{elder_id}/progress")
def get_progress(token: str, elder_id: int):
    return core.progress(*child_and_elder(token, elder_id))


@app.post("/api/c/{token}/phrases/{phrase_id}/practice")
async def practise(token: str, phrase_id: int, audio_file: UploadFile = File(..., alias="audio")):
    child = core.get_person(token, "child")
    return core.practise(child, phrase_id, await read_upload(audio_file, MAX_AUDIO_BYTES))


@app.get("/api/c/{token}/phrases/{phrase_id}/words")
def get_phrase_words(token: str, phrase_id: int):
    return {"words": core.phrase_words(core.get_person(token, "child"), phrase_id)}


@app.get("/api/c/{token}/elders/{elder_id}/quiz")
def get_quiz(token: str, elder_id: int):
    return {"quiz": core.current_quiz(*child_and_elder(token, elder_id))}


@app.post("/api/c/{token}/elders/{elder_id}/quiz/next")
def next_quiz(token: str, elder_id: int):
    return {"quiz": core.current_quiz(*child_and_elder(token, elder_id), skip=True)}


@app.post("/api/c/{token}/quiz/{quiz_id}/answer")
async def answer_quiz(token: str, quiz_id: int, audio_file: UploadFile = File(..., alias="audio")):
    child = core.get_person(token, "child")
    return core.answer_quiz(child, quiz_id, await read_upload(audio_file, MAX_AUDIO_BYTES))


@app.get("/api/c/{token}/elders/{elder_id}/wellbeing")
def get_wellbeing(token: str, elder_id: int):
    return core.wellbeing(*child_and_elder(token, elder_id))


@app.post("/api/c/{token}/elders/{elder_id}/weekly")
def make_weekly(token: str, elder_id: int, tasks: BackgroundTasks):
    message = core.weekly_note(*child_and_elder(token, elder_id))
    tasks.add_task(whatsapp.deliver, message["id"])
    return core.message_view(message)


# ---------- grandparent (web) ----------

@app.get("/api/e/{token}")
def elder_home(token: str):
    elder = core.get_person(token, "elder")
    children = []
    for c in core.people(elder["family_id"], "child"):
        unplayed = db.one("SELECT COUNT(*) AS n FROM message WHERE elder_id = ? AND child_id = ? AND direction = 'to_elder'"
                          " AND played_at IS NULL", (elder["id"], c["id"]))["n"]
        children.append({"id": c["id"], "name": c["name"], "photo_url": core.media_url(c["photo"]), "unplayed": unplayed})
    return {"name": elder["name"], "lang": elder["lang"], "ui": core.ui(elder), "children": children}


@app.get("/api/e/{token}/messages")
def elder_messages(token: str, child_id: int):
    elder = core.get_person(token, "elder")
    rows = db.all_rows("SELECT * FROM message WHERE elder_id = ? AND child_id = ? AND direction = 'to_elder'"
                       " ORDER BY id DESC LIMIT 50", (elder["id"], child_id))
    return [core.message_view(m) for m in reversed(rows)]


@app.post("/api/e/{token}/messages")
async def elder_send(token: str, tasks: BackgroundTasks, child_id: int = Form(...),
                     audio_file: UploadFile = File(..., alias="audio")):
    elder = core.get_person(token, "elder")
    child = core.member(elder["family_id"], child_id, "child")
    message = core.receive_from_elder(elder, recording=await read_upload(audio_file, MAX_AUDIO_BYTES),
                                      child_id=child["id"])
    tasks.add_task(core.learn_from, message["id"])
    return {"id": message["id"]}


@app.post("/api/e/{token}/messages/{message_id}/played")
def elder_played(token: str, message_id: int):
    core.mark_played(core.get_person(token, "elder")["id"], message_id)
    return {"ok": True}


# ---------- WhatsApp webhook ----------

@app.get("/webhooks/whatsapp")
def whatsapp_verify(request: Request):
    params = request.query_params
    if (config.WA_VERIFY_TOKEN and params.get("hub.mode") == "subscribe"
            and params.get("hub.verify_token") == config.WA_VERIFY_TOKEN):
        return PlainTextResponse(params.get("hub.challenge", ""))
    raise HTTPException(403, "Verification failed")


@app.post("/webhooks/whatsapp")
async def whatsapp_webhook(request: Request, tasks: BackgroundTasks):
    body = await request.body()
    if not whatsapp.signature_ok(body, request.headers.get("x-hub-signature-256")):
        whatsapp.note("webhook REJECTED", "signature did not match WHATSAPP_APP_SECRET")
        raise HTTPException(403, "Bad signature")
    tasks.add_task(whatsapp.handle, await request.json())
    return {"ok": True}  # answer Meta at once; the voice pipeline runs after the response


@app.get("/api/whatsapp/status")
def whatsapp_status(key: str = ""):
    """Diagnostics for the owner: open with ?key=<JUDGE_CODE>. Secrets are never shown; phone numbers are masked."""
    if not is_judge_code(key):
        raise HTTPException(404, "Not found")
    return whatsapp.status()


# ---------- pages ----------

def page(name: str) -> FileResponse:
    return FileResponse(config.FRONTEND_DIR / name, headers={"Cache-Control": "no-store"})


def gone_page() -> FileResponse:
    return FileResponse(config.FRONTEND_DIR / "gone.html", status_code=404, headers={"Cache-Control": "no-store"})


@app.get("/")
def home():
    return page("index.html")


@app.get("/privacy")
def privacy_page():
    return page("privacy.html")


@app.get("/demo")
def demo_page(request: Request):
    demo.reset_if_stale()
    judge = request.query_params.get("judge")
    return RedirectResponse(f"/c/{demo.CHILD_TOKEN}" + (f"?judge={judge}" if is_judge_code(judge) else ""))


@app.get("/join/{code}")
def join_page(code: str):
    if not db.one("SELECT id FROM family WHERE join_code = ?", (code,)):
        return gone_page()
    return page("join.html")


@app.get("/c/{token}")
def child_page(token: str):
    if token in demo.RENAMED:
        return RedirectResponse("/demo")
    if not db.one("SELECT id FROM person WHERE token = ? AND role = 'child'", (token,)):
        return gone_page()
    return page("child.html")


@app.get("/e/{token}")
def elder_page(token: str):
    if token in demo.RENAMED:
        return RedirectResponse(f"/e/{demo.RENAMED[token]}")
    if not db.one("SELECT id FROM person WHERE token = ? AND role = 'elder'", (token,)):
        return gone_page()
    html = (config.FRONTEND_DIR / "elder.html").read_text(encoding="utf-8").replace("__TOKEN__", token)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


@app.get("/e/{token}/manifest.webmanifest")
def elder_manifest(token: str):
    elder = core.get_person(token, "elder")
    return JSONResponse({
        "name": "Ghar Ki Boli",
        "short_name": elder["name"],
        "start_url": f"/e/{token}",
        "scope": f"/e/{token}",
        "display": "standalone",
        "background_color": "#f4efe6",
        "theme_color": "#f4efe6",
        "icons": [{"src": "/static/icon-512.png", "sizes": "512x512", "purpose": "any"}],
    }, media_type="application/manifest+json")
