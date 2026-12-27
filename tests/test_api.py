import hashlib
import hmac
import io
import os
import tempfile
import wave

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="ghar-ki-boli-test-")

import pytest
from fastapi.testclient import TestClient

from backend import audio, config, db, sarvam_svc, whatsapp
from backend.main import app

REAL_TRANSLATE = sarvam_svc.translate  # before the autouse stub replaces it

HER_WORDS = "சாப்பிட்டியா கண்ணா? என் முழங்கால் வலிக்குது"
REAL_PICK_PHRASE = sarvam_svc.pick_phrase
REAL_CONVERSE = sarvam_svc.converse


def one_second_wav() -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(audio.RATE)
        writer.writeframes(b"\x00\x00" * audio.RATE)
    return out.getvalue()


class CallLog(list):
    heard: dict


@pytest.fixture(autouse=True)
def calls(monkeypatch):
    """Stub Sarvam and ffmpeg; record what the pipelines asked for."""
    log = CallLog()
    heard = {"text": HER_WORDS}

    def translate(text, source, target, colloquial=False):
        log.append(("translate", text, source, target, colloquial))
        return f"[{target}] {text}"

    monkeypatch.setattr(sarvam_svc, "translate", translate)
    monkeypatch.setattr(sarvam_svc, "converse", lambda text, source, target: translate(text, source, target, target != "en-IN"))
    monkeypatch.setattr(sarvam_svc, "romanise", lambda text, lang: "saappittiyaa kannaa")
    monkeypatch.setattr(sarvam_svc, "transliterate", lambda text, source, target="en-IN": text)
    monkeypatch.setattr(sarvam_svc, "transcribe", lambda wav, name, kind, lang: log.append(("stt", lang)) or heard["text"])
    monkeypatch.setattr(sarvam_svc, "create_voice", lambda wav, name: "voice-1")
    monkeypatch.setattr(sarvam_svc, "speak_cloned", lambda voice, text, lang: log.append(("clone", voice, text, lang)) or b"mp3")
    monkeypatch.setattr(sarvam_svc, "assess", lambda text: {"health": 0.9, "lonely": 0.1})
    monkeypatch.setattr(sarvam_svc, "chat", lambda system, user, max_tokens=600: '["Hi Paati!", "What did you eat?", "Miss you"]')
    monkeypatch.setattr(sarvam_svc, "narrate", lambda text, lang, pace=1.0: log.append(("tts", text, pace)) or b"mp3")
    monkeypatch.setattr(sarvam_svc, "pick_phrase",
                        lambda native, english, lang: {"native": "சாப்பிட்டியா கண்ணா", "english": "Did you eat, dear?"})
    monkeypatch.setattr(audio, "to_wav", lambda data, trim=False: one_second_wav())
    monkeypatch.setattr(audio, "to_mp3", lambda wav: b"MP3" + wav[:8])
    monkeypatch.setattr(audio, "to_ogg_opus", lambda data: b"OggS")
    monkeypatch.setattr(config, "DAILY_LIMIT", 10_000)
    log.heard = heard
    return log


@pytest.fixture()
def client():
    return TestClient(app)


def family(client, lang="ta-IN"):
    token = client.post("/api/families", json={"child_name": "Aarav", "elder_name": "Paati", "elder_lang": lang}).json()["child_token"]
    home = client.get(f"/api/c/{token}").json()
    return token, home["elders"][0]


def with_voice(client):
    token, elder = family(client)
    assert client.post(f"/api/c/{token}/voice", data={"consent": "true"},
                       files={"audio": ("ref.wav", b"RIFF", "audio/wav")}).json()["has_voice"] is True
    return token, elder


def elder_token(elder):
    return elder["web_link"].rsplit("/", 1)[1]


def learned_phrase(client, token, elder):
    """Paati speaks, a phrase is extracted, and the grandchild practises it until it passes."""
    child_id = client.get(f"/api/c/{token}").json()["me"]["id"]
    client.post(f"/api/e/{elder_token(elder)}/messages", data={"child_id": child_id},
                files={"audio": ("m.webm", b"x", "audio/webm")})
    phrase = client.get(f"/api/c/{token}/elders/{elder['id']}/progress").json()["phrases"][0]
    return phrase


# ---------- family graph ----------

def test_family_setup_translates_her_screen_and_rejects_unknown_language(client):
    token, elder = family(client)
    assert elder["lang_label"] == "Tamil"
    assert client.get(f"/api/e/{elder_token(elder)}").json()["ui"]["hold"] == "[ta-IN] Hold this button and speak"
    bad = client.post("/api/families", json={"child_name": "A", "elder_name": "B", "elder_lang": "fr-FR"})
    assert bad.status_code == 422


def test_many_grandchildren_and_many_grandparents(client):
    token, paati = family(client)
    nani = client.post(f"/api/c/{token}/elders", json={"name": "Nani", "lang": "hi-IN"}).json()
    code = client.get(f"/api/c/{token}").json()["join_link"].rsplit("/", 1)[1]
    cousin = client.post(f"/api/join/{code}", json={"name": "Meera"}).json()["child_token"]
    cousin_home = client.get(f"/api/c/{cousin}").json()
    assert [e["name"] for e in cousin_home["elders"]] == ["Paati", "Nani"]
    assert [c["name"] for c in client.get(f"/api/e/{elder_token(nani)}").json()["children"]] == ["Aarav", "Meera"]
    other_token, other_elder = family(client)
    assert client.get(f"/api/c/{token}/elders/{other_elder['id']}/messages").status_code == 404


# ---------- grandchild -> grandparent ----------

def test_voice_needs_consent_and_text_needs_a_voice(client):
    token, elder = family(client)
    assert client.post(f"/api/c/{token}/voice", data={"consent": "false"},
                       files={"audio": ("r.wav", b"x", "audio/wav")}).status_code == 422
    assert client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "hi"}).status_code == 409


def test_message_is_spoken_in_her_language_in_the_cloned_voice(client, calls):
    token, elder = with_voice(client)
    m = client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "Did you eat?"}).json()
    assert ("translate", "Did you eat?", "en-IN", "ta-IN", True) in calls
    assert ("clone", "voice-1", "[ta-IN] Did you eat?", "ta-IN") in calls
    assert m["native"] == "[ta-IN] Did you eat?" and m["real_share"] == 0 and m["note"] is None
    assert client.get(m["audio_url"]).content.startswith(b"MP3")


def test_message_length_limit(client):
    token, elder = with_voice(client)
    assert client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "x" * 501}).status_code == 422


# ---------- learning loop ----------

def test_her_voice_note_becomes_a_lesson_in_her_own_words(client, calls):
    token, elder = with_voice(client)
    phrase = learned_phrase(client, token, elder)
    assert phrase["native"] == "சாப்பிட்டியா கண்ணா" and phrase["roman"] == "saappittiyaa kannaa"
    assert phrase["learned"] is False and phrase["audio_url"]
    assert ("tts", "சாப்பிட்டியா கண்ணா", 0.75) in calls  # slow pronunciation
    messages = client.get(f"/api/c/{token}/elders/{elder['id']}/messages").json()
    assert messages[-1]["native"] == HER_WORDS and messages[-1]["english"] == f"[en-IN] {HER_WORDS}"
    assert messages[-1]["flags"]["health"] == 0.9 and messages[-1]["original_audio_url"]


def test_pick_phrase_never_teaches_words_she_did_not_say(monkeypatch):
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: '{"native": "வணக்கம்", "english": "Hello"}')
    assert REAL_PICK_PHRASE(HER_WORDS, "Did you eat?", "Tamil") == {}
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: 'Sure! {"native": "சாப்பிட்டியா, கண்ணா", "english": "Did you eat?"}')
    assert REAL_PICK_PHRASE(HER_WORDS, "Did you eat?", "Tamil")["english"] == "Did you eat?"


def test_converse_falls_back_to_mayura_when_105b_answers_in_the_wrong_script(monkeypatch, calls):
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "நான் தயிர் சாதம் சாப்பிடுறேன்")
    assert REAL_CONVERSE("I'm eating curd rice", "en-IN", "ta-IN") == "நான் தயிர் சாதம் சாப்பிடுறேன்"
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "I am eating curd rice")  # English, not Tamil
    assert REAL_CONVERSE("I'm eating curd rice", "en-IN", "ta-IN") == "[ta-IN] I'm eating curd rice"
    assert ("translate", "I'm eating curd rice", "en-IN", "ta-IN", True) in calls


def test_phrase_is_cut_from_her_own_voice_only_when_saaras_hears_it(client, calls, monkeypatch):
    token, elder = with_voice(client)
    replies = iter([HER_WORDS])  # her whole message first, then what Saaras hears in each cut
    monkeypatch.setattr(sarvam_svc, "transcribe", lambda *a: next(replies, "சாப்பிட்டியா கண்ணா"))
    phrase = learned_phrase(client, token, elder)
    assert phrase["her_audio_url"] and client.get(phrase["her_audio_url"]).content.startswith(b"MP3")

    token2, elder2 = with_voice(client)
    monkeypatch.setattr(sarvam_svc, "transcribe", lambda *a: HER_WORDS)  # every cut sounds like the whole message
    assert learned_phrase(client, token2, elder2)["her_audio_url"] is None  # narrator fallback only


def test_word_by_word_breakdown_is_kept_only_if_it_is_really_the_phrase(client, monkeypatch):
    token, elder = with_voice(client)
    phrase = learned_phrase(client, token, elder)
    url = f"/api/c/{token}/phrases/{phrase['id']}/words"
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: '[{"word": "வணக்கம்", "roman": "vanakkam", "meaning": "hello"}]')
    assert client.get(url).json()["words"] == []
    good = ('[{"word": "சாப்பிட்டியா", "roman": "saappittiyaa", "meaning": "did you eat"},'
            ' {"word": "கண்ணா", "roman": "kannaa", "meaning": "dear"}]')
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: good)
    assert [w["meaning"] for w in client.get(url).json()["words"]] == ["did you eat", "dear"]
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "not called again")
    assert client.get(url).json()["words"][1]["roman"] == "kannaa"  # cached
    assert client.get(f"/api/c/{token}/elders/{elder['id']}/progress").json()["phrases"][0]["words"]


def test_practice_says_which_words_were_heard(client, calls):
    token, elder = with_voice(client)
    phrase = learned_phrase(client, token, elder)
    calls.heard["text"] = "சாப்பிட்டியா"
    result = client.post(f"/api/c/{token}/phrases/{phrase['id']}/practice", files={"audio": ("t.webm", b"x", "audio/webm")}).json()
    assert result["words"] == [{"word": "சாப்பிட்டியா", "ok": True}, {"word": "கண்ணா", "ok": False}]


def test_practice_scores_pronunciation_and_unlocks_real_voice(client, calls):
    token, elder = with_voice(client)
    phrase = learned_phrase(client, token, elder)
    calls.heard["text"] = "வணக்கம்"
    miss = client.post(f"/api/c/{token}/phrases/{phrase['id']}/practice", files={"audio": ("t.webm", b"x", "audio/webm")}).json()
    assert miss["passed"] is False and miss["phrase"]["learned"] is False
    calls.heard["text"] = "சாப்பிட்டியா கன்னா"  # close enough for a learner
    hit = client.post(f"/api/c/{token}/phrases/{phrase['id']}/practice", files={"audio": ("t.webm", b"x", "audio/webm")}).json()
    assert hit["passed"] is True and hit["phrase"]["learned"] is True and hit["phrase"]["real_audio_url"]
    progress = client.get(f"/api/c/{token}/elders/{elder['id']}/progress").json()
    assert progress["learned"] == 1 and progress["streak"] == 1


def test_paati_quizzes_you_in_her_real_voice_and_a_good_answer_goes_back_in_yours(client, calls, monkeypatch):
    token, elder = with_voice(client)
    url = f"/api/c/{token}/elders/{elder['id']}/quiz"
    assert client.get(url).json()["quiz"] is None  # nothing from her yet
    learned_phrase(client, token, elder)  # she sends a voice note
    monkeypatch.setattr(sarvam_svc, "make_quiz", lambda native, english, lang, name="": {
        "question": "GRANDPARENT asked if you have eaten", "answer": "ஆமா பாட்டி, சாப்பிட்டேன்", "english": "Yes Paati, I ate"})
    quiz = client.get(url).json()["quiz"]
    assert quiz["question"] == "Paati asked if you have eaten" and quiz["her_audio_url"] and quiz["hint_audio_url"]
    assert client.get(url).json()["quiz"]["id"] == quiz["id"]  # same open question until answered or skipped

    calls.heard["text"] = "வணக்கம்"
    wrong = client.post(f"/api/c/{token}/quiz/{quiz['id']}/answer", files={"audio": ("a.webm", b"x", "audio/webm")}).json()
    assert wrong["passed"] is False and wrong["quiz"]["state"] == "open"
    calls.heard["text"] = "ஆமா பாட்டி சாப்பிட்டேன்"
    right = client.post(f"/api/c/{token}/quiz/{quiz['id']}/answer", files={"audio": ("a.webm", b"x", "audio/webm")}).json()
    assert right["passed"] is True and right["quiz"]["state"] == "passed" and right["quiz"]["phrase_id"]

    sent = client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"phrase_id": right["quiz"]["phrase_id"]}).json()
    assert sent["real_share"] == 1 and sent["native"] == "ஆமா பாட்டி, சாப்பிட்டேன்"
    assert client.get(url).json()["quiz"] is None  # her only message has been used


def test_quiz_answers_in_the_wrong_script_are_not_used(client, monkeypatch):
    token, elder = with_voice(client)
    learned_phrase(client, token, elder)
    monkeypatch.setattr(sarvam_svc, "make_quiz", lambda *a, **k: {"question": "Q", "answer": "Yes I ate", "english": "Yes"})
    assert client.get(f"/api/c/{token}/elders/{elder['id']}/quiz").json()["quiz"] is None


def test_learned_phrase_goes_out_in_the_real_voice_stitched_with_the_clone(client, calls):
    token, elder = with_voice(client)
    phrase = learned_phrase(client, token, elder)
    url = f"/api/c/{token}/elders/{elder['id']}/messages"
    assert client.post(url, data={"phrase_id": phrase["id"]}).status_code == 422  # not practised yet
    calls.heard["text"] = "சாப்பிட்டியா கண்ணா"
    client.post(f"/api/c/{token}/phrases/{phrase['id']}/practice", files={"audio": ("t.webm", b"x", "audio/webm")})
    m = client.post(url, data={"phrase_id": phrase["id"], "text": "I miss you"}).json()
    assert m["native"] == "சாப்பிட்டியா கண்ணா [ta-IN] I miss you"
    assert 0.4 < m["real_share"] < 0.5  # 1 s real + 0.35 s gap + 1 s clone
    assert m["note"] == "🎉 [ta-IN] Aarav said this in your language, in their own voice!"
    only_real = client.post(url, data={"phrase_id": phrase["id"]}).json()
    assert only_real["real_share"] == 1
    weeks = client.get(f"/api/c/{token}/elders/{elder['id']}/progress").json()["weeks"]
    assert weeks[-1]["messages"] == 2 and weeks[-1]["real_share"] > 0.5


# ---------- family care and weekly note ----------

def test_wellbeing_trend_alerts_and_nudge(client):
    token, elder = with_voice(client)
    learned_phrase(client, token, elder)
    care = client.get(f"/api/c/{token}/elders/{elder['id']}/wellbeing").json()
    assert care["weeks"][-1] == {"week": care["weeks"][-1]["week"], "messages": 1, "health": 0.9, "lonely": 0.1}
    assert len(care["alerts"]) == 1 and care["nudge"] is None
    client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "hi"})
    db.execute("UPDATE message SET created_at = datetime('now', '-5 days') WHERE direction = 'to_elder'")
    assert "5 days" in client.get(f"/api/c/{token}/elders/{elder['id']}/wellbeing").json()["nudge"]


def test_weekly_note_needs_practice_and_is_made_once_a_week(client, calls, monkeypatch):
    token, elder = with_voice(client)
    url = f"/api/c/{token}/elders/{elder['id']}/weekly"
    assert client.post(url).status_code == 409
    phrase = learned_phrase(client, token, elder)
    client.post(f"/api/c/{token}/phrases/{phrase['id']}/practice", files={"audio": ("t.webm", b"x", "audio/webm")})
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "This week Aarav learned to ask if you ate.")
    first = client.post(url).json()
    assert first["kind"] == "weekly" and first["native"] == "[ta-IN] This week Aarav learned to ask if you ate."
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "DIFFERENT")
    assert client.post(url).json()["id"] == first["id"]


def test_starters_fall_back_when_the_model_reply_is_not_json(client, monkeypatch):
    token, elder = with_voice(client)
    assert client.get(f"/api/c/{token}/elders/{elder['id']}/starters").json()["starters"][0] == "Hi Paati!"
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: '["One"]\n["Two"]\n["Three"]')  # seen from 105B
    assert client.get(f"/api/c/{token}/elders/{elder['id']}/starters").json()["starters"] == ["One", "Two", "Three"]
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "not json")
    assert len(client.get(f"/api/c/{token}/elders/{elder['id']}/starters").json()["starters"]) == 3


# ---------- grandparent web screen ----------

def test_elder_sees_each_grandchild_separately_and_played_is_tracked(client):
    token, elder = with_voice(client)
    code = client.get(f"/api/c/{token}").json()["join_link"].rsplit("/", 1)[1]
    client.post(f"/api/join/{code}", json={"name": "Meera"})
    sent = client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "Hi"}).json()
    home = client.get(f"/api/e/{elder_token(elder)}").json()
    aarav, meera = home["children"]
    assert (aarav["unplayed"], meera["unplayed"]) == (1, 0)
    assert client.get(f"/api/e/{elder_token(elder)}/messages?child_id={meera['id']}").json() == []
    client.post(f"/api/e/{elder_token(elder)}/messages/{sent['id']}/played")
    assert client.get(f"/api/e/{elder_token(elder)}").json()["children"][0]["unplayed"] == 0


def test_daily_limit(client, monkeypatch):
    token, elder = with_voice(client)
    monkeypatch.setattr(config, "DAILY_LIMIT", 0)
    assert client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "hi"}).status_code == 429


def test_judge_link_lifts_the_daily_limit(client, monkeypatch):
    token, elder = with_voice(client)
    monkeypatch.setattr(config, "DAILY_LIMIT", 0)
    monkeypatch.setattr(config, "JUDGE_CODE", "judge-secret-123")
    client.get("/?judge=wrong")
    assert client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "hi"}).status_code == 429
    client.get("/?judge=judge-secret-123")  # sets the cookie
    assert client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "hi"}).status_code == 200


def test_demo_family_resets_daily_and_its_voice_cannot_be_deleted(client):
    assert client.delete("/api/c/demo-manu/voice").status_code == 403
    elder_id = client.get("/api/c/demo-manu").json()["elders"][0]["id"]
    before = len(client.get(f"/api/c/demo-manu/elders/{elder_id}/messages").json())
    client.post(f"/api/c/demo-manu/elders/{elder_id}/messages", data={"text": "a judge was here"})
    client.get("/demo", follow_redirects=False)  # not stale yet: kept
    assert len(client.get(f"/api/c/demo-manu/elders/{elder_id}/messages").json()) == before + 1
    db.execute("UPDATE family SET created_at = datetime('now', '-2 days') WHERE join_code = 'DEMO00'")
    client.get("/demo", follow_redirects=False)
    elder_id = client.get("/api/c/demo-manu").json()["elders"][0]["id"]
    assert len(client.get(f"/api/c/demo-manu/elders/{elder_id}/messages").json()) == before


# ---------- WhatsApp ----------

@pytest.fixture()
def wa(monkeypatch):
    sent: list[tuple] = []
    monkeypatch.setattr(config, "WA_TOKEN", "t")
    monkeypatch.setattr(config, "WA_PHONE_ID", "p")
    monkeypatch.setattr(config, "WA_NUMBER", "15550001111")
    counter = iter(range(1000))
    monkeypatch.setattr(whatsapp, "send_text", lambda to, text: sent.append(("text", to, text)) or f"t{next(counter)}")
    monkeypatch.setattr(whatsapp, "send_voice", lambda to, ogg: sent.append(("voice", to)) or f"wamid.v{next(counter)}")
    monkeypatch.setattr(whatsapp, "send_template", lambda to: sent.append(("template", to)) or "tpl")
    monkeypatch.setattr(whatsapp, "send_choices", lambda to, body, choices: sent.append(("choices", to, choices)) or "c")
    monkeypatch.setattr(whatsapp, "react", lambda to, mid, emoji: sent.append(("react", mid, emoji)))
    monkeypatch.setattr(whatsapp, "download", lambda media_id: b"ogg-from-whatsapp")
    return sent


def hook(client, *messages, statuses=()):
    value = {"messages": list(messages), "statuses": list(statuses)}
    return client.post("/webhooks/whatsapp", json={"entry": [{"changes": [{"value": value}]}]})


def voice_note(phone, mid="in1", **extra):
    return {"from": phone, "id": mid, "type": "audio", "audio": {"id": "media1"}, **extra}


def connect(client, elder, phone="919800000001"):
    code = elder["whatsapp_link"].rsplit("%20", 1)[1]
    hook(client, {"from": phone, "id": "j", "type": "text", "text": {"body": f"Namaste 🙏 {code}"}})
    return phone


def test_whatsapp_status_page_is_private_and_shows_recent_events(client, wa, monkeypatch):
    monkeypatch.setattr(config, "JUDGE_CODE", "judge-secret-123")
    monkeypatch.setattr(whatsapp, "request", lambda *a, **k: (_ for _ in ()).throw(whatsapp.WhatsAppError("401 bad token")))
    assert client.get("/api/whatsapp/status").status_code == 404
    hook(client, {"from": "919811112222", "id": "s", "type": "text", "text": {"body": "hello"}})
    status = client.get("/api/whatsapp/status?key=judge-secret-123").json()
    assert status["token_and_phone_id"].startswith("FAILED")
    assert status["recent_events"][0] == {"at": status["recent_events"][0]["at"], "kind": "received text", "detail": "from …2222"}


def test_webhook_verification_and_signature(client, monkeypatch):
    monkeypatch.setattr(config, "WA_VERIFY_TOKEN", "secret")
    ok = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "secret", "hub.challenge": "42"})
    assert ok.text == "42"
    assert client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "no"}).status_code == 403
    monkeypatch.setattr(config, "WA_APP_SECRET", "app")
    body = b'{"entry": []}'
    good = "sha256=" + hmac.new(b"app", body, hashlib.sha256).hexdigest()
    assert client.post("/webhooks/whatsapp", content=body, headers={"x-hub-signature-256": good}).status_code == 200
    assert client.post("/webhooks/whatsapp", content=body, headers={"x-hub-signature-256": "sha256=bad"}).status_code == 403


def test_onboarding_links_her_number_and_delivers_waiting_messages(client, wa):
    token, elder = with_voice(client)
    client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "Hi"})  # not connected yet: stays in app
    hook(client, {"from": "911111111111", "id": "s", "type": "text", "text": {"body": "hello"}})
    assert wa[-1][2].startswith("Namaste") and "invite" in wa[-1][2]
    phone = connect(client, elder)
    assert ("text", phone, "[ta-IN] Namaste! Your grandchildren's voice messages will come here. Just reply with a voice note.") in wa
    assert client.get(f"/api/c/{token}").json()["elders"][0]["whatsapp_connected"] is True


def test_outbound_voice_note_inside_window_template_outside(client, wa):
    token, elder = with_voice(client)
    phone = connect(client, elder)
    wa.clear()
    m = client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "Hi"}).json()
    assert wa[0] == ("voice", phone) and wa[1] == ("text", phone, "🎙️ Aarav\n\n[ta-IN] Hi")
    assert client.get(f"/api/c/{token}/elders/{elder['id']}/messages").json()[-1]["whatsapp"] == "sent"
    db.execute("UPDATE person SET wa_last_in = datetime('now', '-2 days') WHERE wa_phone = ?", (phone,))
    wa.clear()
    client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "One"})
    client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "Two"})
    assert wa == [("template", phone)]  # one ping, not one per message
    hook(client, {"from": phone, "id": "b", "type": "button", "button": {"text": "Listen"}})
    assert [kind for kind, *_ in wa].count("voice") == 2  # her tap opened the window and flushed the queue
    voice_id = db.one("SELECT wa_id FROM message WHERE id = ?", (m["id"],))["wa_id"]
    hook(client, statuses=[{"id": voice_id, "status": "played"}])
    assert client.get(f"/api/c/{token}/elders/{elder['id']}/messages").json()[0]["played"] is True


def test_her_whatsapp_voice_note_reaches_the_only_grandchild(client, wa):
    token, elder = with_voice(client)
    phone = connect(client, elder)
    hook(client, voice_note(phone, "in1"))
    messages = client.get(f"/api/c/{token}/elders/{elder['id']}/messages").json()
    assert messages[-1]["native"] == HER_WORDS and ("react", "in1", "✅") in wa
    assert client.get(f"/api/c/{token}/elders/{elder['id']}/progress").json()["phrases"]  # lesson created


def test_whatsapp_routing_with_several_grandchildren(client, wa, monkeypatch):
    token, elder = with_voice(client)
    code = client.get(f"/api/c/{token}").json()["join_link"].rsplit("/", 1)[1]
    meera = client.post(f"/api/join/{code}", json={"name": "Meera"}).json()["child_token"]
    meera_id = client.get(f"/api/c/{meera}").json()["me"]["id"]
    phone = connect(client, elder)
    sent = client.post(f"/api/c/{token}/elders/{elder['id']}/messages", data={"text": "Hi"}).json()
    wa_id = db.one("SELECT wa_id FROM message WHERE id = ?", (sent["id"],))["wa_id"]

    hook(client, voice_note(phone, "r1", context={"id": wa_id}))  # swipe-reply to Aarav's note
    assert client.get(f"/api/c/{token}/elders/{elder['id']}/messages").json()[-1]["direction"] == "to_child"

    monkeypatch.setattr(sarvam_svc, "pick_addressee", lambda english, names: None)
    hook(client, voice_note(phone, "r2"))  # unclear: she gets buttons with their names
    kind, _, choices = wa[-1]
    assert kind == "choices" and [title for _, title in choices] == ["Aarav", "Meera"]
    meera_choice = next(cid for cid, title in choices if title == "Meera")
    hook(client, {"from": phone, "id": "i", "type": "interactive", "interactive": {"button_reply": {"id": meera_choice}}})
    assert client.get(f"/api/c/{meera}/elders/{elder['id']}/messages").json()[-1]["child_id"] == meera_id

    calls_before = len(wa)
    monkeypatch.setattr(sarvam_svc, "converse", lambda text, s, t: "Tell Meera I said hello")
    hook(client, voice_note(phone, "r3"))  # she names the grandchild
    assert len(client.get(f"/api/c/{meera}/elders/{elder['id']}/messages").json()) == 2
    assert not any(kind == "choices" for kind, *_ in wa[calls_before:])


# ---------- pages ----------

def test_pages(client):
    token, elder = family(client)
    assert "Ghar Ki Boli" in client.get("/").text
    assert client.get("/demo", follow_redirects=False).headers["location"] == "/c/demo-manu"
    assert client.get("/c/demo-manu").status_code == 200
    assert client.get("/c/demo-aarav", follow_redirects=False).headers["location"] == "/demo"  # links to the old Tamil demo
    assert client.get("/e/demo-paati", follow_redirects=False).headers["location"] == "/e/demo-dida"
    page = client.get(elder["web_link"]).text
    assert "__TOKEN__" not in page and f"{elder['web_link']}/manifest.webmanifest" in page
    assert client.get(f"{elder['web_link']}/manifest.webmanifest").json()["display"] == "standalone"
    code = client.get(f"/api/c/{token}").json()["join_link"]
    assert client.get(code).status_code == 200
    assert client.get("/c/nope").status_code == 404 and client.get("/e/nope").status_code == 404
    assert "isn't on the server any more" in client.get("/c/nope").text
    assert "Privacy policy" in client.get("/privacy").text


def test_translate_falls_back_to_sarvam_translate_when_mayura_fails(monkeypatch):
    from types import SimpleNamespace

    from sarvamai.core.api_error import ApiError

    models = []

    def fake_translate(input, model, **_):
        models.append(model)
        if model == "mayura:v1":
            raise ApiError(status_code=500, body="Internal server error")
        return SimpleNamespace(translated_text=" আবার শোনো ")

    monkeypatch.setattr(sarvam_svc, "client", lambda: SimpleNamespace(text=SimpleNamespace(translate=fake_translate)))
    assert REAL_TRANSLATE("Listen again", "en-IN", "bn-IN") == "আবার শোনো"
    assert models == ["mayura:v1", "sarvam-translate:v1"]
