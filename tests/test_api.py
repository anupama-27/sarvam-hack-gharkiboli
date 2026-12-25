import os
import tempfile

os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="ghar-ki-boli-test-")

import pytest
from fastapi.testclient import TestClient

from backend import sarvam_svc
from backend.main import app


@pytest.fixture()
def calls(monkeypatch):
    """Stub every Sarvam call and record what the pipeline asked for."""
    log: list[tuple] = []

    def translate(text, source, target, colloquial=False):
        log.append(("translate", text, source, target, colloquial))
        return f"[{target}] {text}"

    monkeypatch.setattr(sarvam_svc, "translate", translate)
    monkeypatch.setattr(sarvam_svc, "transcribe", lambda audio, name, kind, lang: log.append(("stt", lang)) or "நலமா")
    monkeypatch.setattr(sarvam_svc, "create_voice", lambda wav, name: "svc-voice-1")
    monkeypatch.setattr(sarvam_svc, "speak_cloned",
                        lambda voice, text, lang: log.append(("clone", voice, text, lang)) or b"mp3-bytes")
    monkeypatch.setattr(sarvam_svc, "assess", lambda text: {"health": 0.9, "lonely": 0.1})
    monkeypatch.setattr(sarvam_svc, "chat", lambda system, user, max_tokens=600: '["Hi Paati!", "What did you eat?", "Miss you"]')
    monkeypatch.setattr(sarvam_svc, "narrate", lambda text, lang: b"podcast-mp3")
    return log


@pytest.fixture()
def client():
    return TestClient(app)


@pytest.fixture()
def family(client, calls):
    code = client.post("/api/families", json={
        "child_name": "Aarav", "grandma_name": "Paati", "grandma_lang": "ta-IN"}).json()["code"]
    calls.clear()
    return code


def setup_voice(client, code):
    return client.post(f"/api/families/{code}/voice", data={"consent": "true"},
                       files={"audio": ("ref.wav", b"RIFFfake", "audio/wav")})


def test_create_family_translates_grandma_ui(client, calls):
    code = client.post("/api/families", json={
        "child_name": "Aarav", "grandma_name": "Paati", "grandma_lang": "ta-IN"}).json()["code"]
    view = client.get(f"/api/families/{code}").json()
    assert view["grandma_lang_label"] == "Tamil" and view["has_voice"] is False
    assert view["ui"]["hold"] == "[ta-IN] Hold and speak"


def test_unsupported_language_rejected(client, calls):
    response = client.post("/api/families", json={"child_name": "A", "grandma_name": "B", "grandma_lang": "fr-FR"})
    assert response.status_code == 422


def test_voice_requires_consent(client, family):
    response = client.post(f"/api/families/{family}/voice", data={"consent": "false"},
                           files={"audio": ("ref.wav", b"x", "audio/wav")})
    assert response.status_code == 422
    assert client.get(f"/api/families/{family}").json()["has_voice"] is False


def test_cannot_message_before_voice_setup(client, family):
    response = client.post(f"/api/families/{family}/messages/to-grandma", data={"text": "hi"})
    assert response.status_code == 409


def test_child_to_grandma_pipeline_uses_cloned_voice_in_her_language(client, family, calls):
    assert setup_voice(client, family).json()["has_voice"] is True
    message = client.post(f"/api/families/{family}/messages/to-grandma", data={"text": "Did you eat?"}).json()
    assert message["translated_text"] == "[ta-IN] Did you eat?"
    assert ("translate", "Did you eat?", "en-IN", "ta-IN", True) in calls
    assert ("clone", "svc-voice-1", "[ta-IN] Did you eat?", "ta-IN") in calls
    assert client.get(message["audio_url"]).content == b"mp3-bytes"


def test_voice_note_from_child_is_transcribed_in_english(client, family, calls):
    setup_voice(client, family)
    client.post(f"/api/families/{family}/messages/to-grandma",
                files={"audio": ("m.webm", b"audio", "audio/webm;codecs=opus")})
    assert ("stt", "en-IN") in calls


def test_message_length_limit(client, family):
    setup_voice(client, family)
    response = client.post(f"/api/families/{family}/messages/to-grandma", data={"text": "x" * 501})
    assert response.status_code == 422


def test_grandma_voice_note_is_translated_and_flagged(client, family, calls):
    message = client.post(f"/api/families/{family}/messages/to-child",
                          files={"audio": ("m.webm", b"audio", "audio/webm")}).json()
    assert ("stt", "ta-IN") in calls
    assert message["original_text"] == "நலமா"
    assert message["translated_text"] == "[en-IN] நலமா"
    assert message["flags"]["health"] == 0.9
    assert client.get(message["original_audio_url"]).content == b"audio"


def test_prism_failure_does_not_block_grandma_message(client, family, monkeypatch):
    def boom(text):
        raise sarvam_svc.MissingKey("no key")

    monkeypatch.setattr(sarvam_svc, "assess", boom)
    response = client.post(f"/api/families/{family}/messages/to-child",
                           files={"audio": ("m.webm", b"audio", "audio/webm")})
    assert response.status_code == 200 and response.json()["flags"] == {}


def test_grandma_view_only_sees_messages_for_her_and_played_is_tracked(client, family):
    setup_voice(client, family)
    sent = client.post(f"/api/families/{family}/messages/to-grandma", data={"text": "Hi"}).json()
    client.post(f"/api/families/{family}/messages/to-child", files={"audio": ("m.webm", b"a", "audio/webm")})
    assert [m["direction"] for m in client.get(f"/api/families/{family}/messages?viewer=grandma").json()] == ["to_grandma"]
    assert len(client.get(f"/api/families/{family}/messages").json()) == 2
    assert client.get(f"/api/families/{family}/messages?viewer=grandma").json()[0]["played"] is False
    client.post(f"/api/families/{family}/messages/{sent['id']}/played")
    assert client.get(f"/api/families/{family}/messages?viewer=grandma").json()[0]["played"] is True


def test_starters_and_fallback(client, family, monkeypatch):
    assert client.get(f"/api/families/{family}/starters").json()["starters"][0] == "Hi Paati!"
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "not json")
    assert len(client.get(f"/api/families/{family}/starters").json()["starters"]) == 3


def test_podcast_needs_messages_then_is_cached(client, family, monkeypatch):
    assert client.post(f"/api/families/{family}/podcast").status_code == 409
    setup_voice(client, family)
    client.post(f"/api/families/{family}/messages/to-grandma", data={"text": "Hi"})
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "A lovely week, Paati. We love you.")
    first = client.post(f"/api/families/{family}/podcast").json()["podcast"]
    monkeypatch.setattr(sarvam_svc, "chat", lambda *a, **k: "DIFFERENT")
    assert client.post(f"/api/families/{family}/podcast").json()["podcast"]["script_en"] == first["script_en"]
    assert client.get(first["audio_url"]).content == b"podcast-mp3"


def test_unknown_family_is_404(client):
    assert client.get("/api/families/nope").status_code == 404


def test_pages_and_grandma_manifest(client, family):
    assert "Ghar Ki Boli" in client.get("/").text
    assert client.get(f"/c/{family}").status_code == 200
    grandma = client.get(f"/g/{family}").text
    assert f"/g/{family}/manifest.webmanifest" in grandma and "__CODE__" not in grandma
    manifest = client.get(f"/g/{family}/manifest.webmanifest").json()
    assert manifest["start_url"] == f"/g/{family}" and manifest["display"] == "standalone"
    assert client.get("/g/nope").status_code == 404
