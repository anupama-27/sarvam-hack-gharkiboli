"""WhatsApp Cloud API: the grandparent never opens a link. She only sends and receives voice notes."""
import hashlib
import hmac
import logging
import re
from collections import deque

import httpx
from fastapi import HTTPException

from . import audio, config, core, db, sarvam_svc

log = logging.getLogger("ghar.whatsapp")
INVITE = re.compile(r"GKB[A-Z0-9]{6}")
STRANGER_REPLY = ("Namaste 🙏 This number delivers Ghar Ki Boli family voice messages. "
                  "Please ask your grandchild to send you your invite link.")
# Recent webhook and send activity for the diagnostics page (in memory, phone numbers masked).
EVENTS: deque = deque(maxlen=40)
_PHONE = re.compile(r"\+?\d{8,15}")


def note(kind: str, detail: str = "") -> None:
    masked = _PHONE.sub(lambda m: "…" + m.group(0)[-4:], detail)[:300]
    EVENTS.appendleft({"at": core.now_ts(), "kind": kind, "detail": masked})
    log.info("whatsapp %s %s", kind, masked)


def status() -> dict:
    try:
        info = request("GET", f"{config.WA_PHONE_ID}?fields=display_phone_number,verified_name").json()
        token = f"works: {info.get('display_phone_number')} · {info.get('verified_name')}"
    except (WhatsAppError, httpx.HTTPError) as error:
        token = f"FAILED: {_PHONE.sub('…', str(error))[:300]}"
    return {
        "enabled": enabled(),
        "token_and_phone_id": token if enabled() else "not set",
        "app_secret": "set" if config.WA_APP_SECRET else "not set",
        "verify_token": "set" if config.WA_VERIFY_TOKEN else "not set",
        "bot_number": config.WA_NUMBER or "not set",
        "connected_grandparents": db.one("SELECT COUNT(*) AS n FROM person WHERE wa_phone IS NOT NULL")["n"],
        "recent_events": list(EVENTS),
    }


class WhatsAppError(RuntimeError):
    pass


def enabled() -> bool:
    return bool(config.WA_TOKEN and config.WA_PHONE_ID)


def request(method: str, path: str, **kwargs) -> httpx.Response:
    url = path if path.startswith("https://") else f"https://graph.facebook.com/{config.WA_GRAPH_VERSION}/{path}"
    with httpx.Client(timeout=30) as http:
        response = http.request(method, url, headers={"Authorization": f"Bearer {config.WA_TOKEN}"}, **kwargs)
    if response.status_code >= 400:
        raise WhatsAppError(f"WhatsApp API {response.status_code}: {response.text[:300]}")
    return response


def send(to: str, payload: dict) -> str:
    body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **payload}
    try:
        wa_id = request("POST", f"{config.WA_PHONE_ID}/messages", json=body).json()["messages"][0]["id"]
    except WhatsAppError as error:
        note(f"send {payload.get('type')} FAILED", str(error))
        raise
    note(f"sent {payload.get('type')}", f"to {to}")
    return wa_id


def send_text(to: str, text: str) -> str:
    return send(to, {"type": "text", "text": {"body": text[:4096]}})


def send_voice(to: str, ogg: bytes) -> str:
    media = request("POST", f"{config.WA_PHONE_ID}/media",
                    data={"messaging_product": "whatsapp", "type": "audio/ogg"},
                    files={"file": ("voice.ogg", ogg, "audio/ogg")}).json()["id"]
    return send(to, {"type": "audio", "audio": {"id": media, "voice": True}})


def send_choices(to: str, body: str, choices: list[tuple[str, str]]) -> str:
    """Reply buttons for up to 3 grandchildren, a list for more."""
    if len(choices) <= 3:
        action = {"buttons": [{"type": "reply", "reply": {"id": cid, "title": title[:20]}} for cid, title in choices]}
        interactive = {"type": "button", "body": {"text": body}, "action": action}
    else:
        rows = [{"id": cid, "title": title[:24]} for cid, title in choices[:10]]
        interactive = {"type": "list", "body": {"text": body},
                       "action": {"button": "👆", "sections": [{"title": "👨‍👩‍👧", "rows": rows}]}}
    return send(to, {"type": "interactive", "interactive": interactive})


def react(to: str, message_id: str, emoji: str) -> None:
    send(to, {"type": "reaction", "reaction": {"message_id": message_id, "emoji": emoji}})


def send_template(to: str) -> str:
    return send(to, {"type": "template",
                     "template": {"name": config.WA_TEMPLATE, "language": {"code": config.WA_TEMPLATE_LANG}}})


def download(media_id: str) -> bytes:
    meta = request("GET", media_id).json()
    return request("GET", meta["url"]).content


def signature_ok(body: bytes, header: str | None) -> bool:
    if not config.WA_APP_SECRET:
        return True
    expected = "sha256=" + hmac.new(config.WA_APP_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header or "")


def invite_link(elder: dict) -> str | None:
    if not (config.WA_NUMBER and elder["wa_code"]):
        return None
    return f"https://wa.me/{config.WA_NUMBER}?text=Namaste%20%F0%9F%99%8F%20{elder['wa_code']}"


# ---------- outbound ----------

def _window_open(elder: dict) -> bool:
    # Free-form messages are only allowed within 24 hours of her last message to us.
    return bool(elder["wa_last_in"]) and elder["wa_last_in"] >= core.ts_ago(hours=23, minutes=50)


def deliver(message_id: int) -> None:
    m = core.get_message(message_id)
    if not m or m["direction"] != "to_elder" or m["wa_state"] == "sent" or not enabled():
        return
    elder = db.one("SELECT * FROM person WHERE id = ?", (m["elder_id"],))
    if not elder["wa_phone"]:
        return
    try:
        if not _window_open(elder):
            already = db.one("SELECT 1 AS x FROM message WHERE elder_id = ? AND wa_state = 'pending' AND id != ?",
                             (elder["id"], m["id"]))
            if not already:
                send_template(elder["wa_phone"])  # one gentle ping; her reply opens the window and flushes the queue
            db.execute("UPDATE message SET wa_state = 'pending' WHERE id = ?", (m["id"],))
            return
        wa_id = send_voice(elder["wa_phone"], audio.to_ogg_opus(core.read_media(m["audio"])))
        sender = db.one("SELECT name FROM person WHERE id = ?", (m["child_id"],))
        # Every note comes from the same bot number, so say whose it is.
        caption = "\n\n".join(part for part in (f"🎙️ {sender['name']}" if sender else None, m["note"], m["native"]) if part)
        send_text(elder["wa_phone"], caption)
        db.execute("UPDATE message SET wa_id = ?, wa_state = 'sent' WHERE id = ?", (wa_id, m["id"]))
    except (WhatsAppError, audio.AudioError, httpx.HTTPError, OSError) as error:
        log.warning("WhatsApp delivery failed for message %s: %s", m["id"], error)
        db.execute("UPDATE message SET wa_state = 'failed' WHERE id = ?", (m["id"],))


def flush(elder: dict) -> None:
    waiting = db.all_rows("SELECT id FROM message WHERE elder_id = ? AND direction = 'to_elder'"
                          " AND wa_state IN ('pending', 'failed') ORDER BY id", (elder["id"],))
    for row in waiting:
        deliver(row["id"])


# ---------- inbound ----------

def handle(payload: dict) -> None:
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for status in value.get("statuses", []):
                _status(status)
            for message in value.get("messages", []):
                note(f"received {message.get('type')}", f"from {message.get('from', '')}")
                try:
                    _incoming(message)
                except Exception as error:  # one bad message must not stop the rest of the batch
                    note("handling FAILED", f"{type(error).__name__}: {error}")
                    log.exception("could not handle WhatsApp message %s", message.get("id"))


def _status(status: dict) -> None:
    if status.get("status") == "failed":
        note("delivery FAILED", "; ".join(e.get("title", "") + " " + e.get("message", "") for e in status.get("errors", [])))
    else:
        note(f"status {status.get('status')}")
    if status.get("status") == "played":  # she actually listened to the voice note
        db.execute("UPDATE message SET played_at = COALESCE(played_at, ?) WHERE wa_id = ?", (core.now_ts(), status["id"]))
    elif status.get("status") == "failed":
        db.execute("UPDATE message SET wa_state = 'failed' WHERE wa_id = ?", (status["id"],))


def _incoming(msg: dict) -> None:
    phone, kind = msg["from"], msg.get("type")
    text = msg.get("text", {}).get("body", "") if kind == "text" else ""
    elder = db.one("SELECT * FROM person WHERE role = 'elder' AND wa_phone = ?", (phone,))
    invite = INVITE.search(text.upper())
    invited = invite and db.one("SELECT * FROM person WHERE role = 'elder' AND wa_code = ?", (invite.group(0),))
    if invite and not invited:
        note("invite code not found", invite.group(0))
    if invited:
        # A valid invite always wins, so a phone that changed hands moves to the new grandparent.
        with db.connect() as conn:
            conn.execute("UPDATE person SET wa_phone = NULL WHERE wa_phone = ?", (phone,))
            conn.execute("UPDATE person SET wa_phone = ?, wa_last_in = ? WHERE id = ?", (phone, core.now_ts(), invited["id"]))
        invited = db.one("SELECT * FROM person WHERE id = ?", (invited["id"],))
        send_text(phone, core.ui(invited).get("welcome") or config.ELDER_UI_EN["welcome"])
        flush(invited)
        return
    if elder is None:
        send_text(phone, STRANGER_REPLY)
        return

    db.execute("UPDATE person SET wa_last_in = ? WHERE id = ?", (core.now_ts(), elder["id"]))
    elder = db.one("SELECT * FROM person WHERE id = ?", (elder["id"],))
    flush(elder)  # anything that was waiting for her to open the 24-hour window

    try:
        if kind == "audio":
            _receive(elder, msg, recording=download(msg["audio"]["id"]))
        elif kind == "text":
            _receive(elder, msg, text=text)
        elif kind == "interactive":
            reply = msg["interactive"].get("button_reply") or msg["interactive"].get("list_reply") or {}
            _choose(elder, reply.get("id", ""))
        # "button" (a tap on a template's quick reply) only needed to open the window, done above
    except HTTPException as error:
        log.info("WhatsApp message not processed: %s", error.detail)
        react(phone, msg["id"], "⚠️")


def _receive(elder: dict, msg: dict, recording: bytes | None = None, text: str | None = None) -> None:
    children = core.people(elder["family_id"], "child")
    child_id = None
    replied_to = msg.get("context", {}).get("id")
    if replied_to:  # she swiped to reply on one grandchild's voice note
        row = db.one("SELECT child_id FROM message WHERE wa_id = ? AND elder_id = ?", (replied_to, elder["id"]))
        child_id = row and row["child_id"]
    if child_id is None and len(children) == 1:
        child_id = children[0]["id"]
    m = core.receive_from_elder(elder, recording=recording, text=text, child_id=child_id)
    if child_id is None:
        child_id = _addressee(m["english"], children)
        if child_id is None:
            send_choices(elder["wa_phone"], core.ui(elder).get("who_for") or config.ELDER_UI_EN["who_for"],
                         [(f"route:{m['id']}:{c['id']}", c["name"]) for c in children])
            return
        db.execute("UPDATE message SET child_id = ? WHERE id = ?", (child_id, m["id"]))
    react(elder["wa_phone"], msg["id"], "✅")
    core.learn_from(m["id"])


def _addressee(english: str, children: list[dict]) -> int | None:
    named = [c for c in children if re.search(rf"\b{re.escape(c['name'])}\b", english, re.IGNORECASE)]
    if len(named) == 1:
        return named[0]["id"]
    try:
        name = sarvam_svc.pick_addressee(english, [c["name"] for c in children])
    except core.SOFT_ERRORS:
        return None
    return next((c["id"] for c in children if c["name"] == name), None)


def _choose(elder: dict, choice: str) -> None:
    match = re.fullmatch(r"route:(\d+):(\d+)", choice)
    if not match:
        return
    message_id, child_id = int(match.group(1)), int(match.group(2))
    child = core.member(elder["family_id"], child_id, "child")
    db.execute("UPDATE message SET child_id = ? WHERE id = ? AND elder_id = ? AND child_id IS NULL",
               (child["id"], message_id, elder["id"]))
    send_text(elder["wa_phone"], f"✅ {child['name']}")
    core.learn_from(message_id)
