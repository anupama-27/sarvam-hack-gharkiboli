"""Thin wrapper around the Sarvam SDK. Every Sarvam call in the app goes through here."""
import base64
import json
import os
import re

from sarvamai import SarvamAI

from . import config

MAYURA_LANGS = {
    "bn-IN", "en-IN", "gu-IN", "hi-IN", "kn-IN", "ml-IN",
    "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN",
}

_client: SarvamAI | None = None


class MissingKey(RuntimeError):
    pass


def client() -> SarvamAI:
    global _client
    if _client is None:
        key = os.getenv("SARVAM_API_KEY")
        if not key:
            raise MissingKey("SARVAM_API_KEY is not set. Add it to .env")
        _client = SarvamAI(api_subscription_key=key)
    return _client


def _audio_bytes(response) -> bytes:
    return base64.b64decode(response.audio_b64 or response.audio)


def transcribe(audio: bytes, filename: str, content_type: str, language: str) -> str:
    """Saaras v4: speech to text in the speaker's own language."""
    response = client().speech_to_text.transcribe(
        file=(filename, audio, content_type.split(";")[0]),
        model="saaras:v4",
        mode="transcribe",
        language_code=language,
    )
    return (response.transcript or "").strip()


def translate(text: str, source: str, target: str, colloquial: bool = False) -> str:
    """Mayura where it supports both languages (it has a colloquial mode), else Sarvam-Translate."""
    if source in MAYURA_LANGS and target in MAYURA_LANGS:
        kwargs = {"model": "mayura:v1", "mode": "modern-colloquial" if colloquial else "formal"}
    else:
        kwargs = {"model": "sarvam-translate:v1"}
    response = client().text.translate(
        input=text, source_language_code=source, target_language_code=target, **kwargs
    )
    return response.translated_text.strip()


def create_voice(wav: bytes, name: str) -> str:
    """Instant voice cloning from a 10-15 second reference clip."""
    response = client().voice_cloning.create_voice(
        file=("reference.wav", wav, "audio/wav"),
        name=name,
        language=config.CHILD_LANG,
        style="conversational",
    )
    data = response.data
    return data["voice_id"] if isinstance(data, dict) else data.voice_id


def speak_cloned(voice_id: str, text: str, language: str) -> bytes:
    """Speak `text` in `language` using the cloned voice (cross-lingual cloning)."""
    response = client().voice_cloning.convert(
        voice_id=voice_id, text=text, language_code=language, output_audio_codec="mp3"
    )
    return _audio_bytes(response)


def narrate(text: str, language: str) -> bytes:
    """Bulbul v3 narrator voice, used for the weekly podcast."""
    response = client().text_to_speech.convert(
        text=text,
        language_code=language,
        speaker=config.PODCAST_SPEAKER,
        model="bulbul:v3",
        output_audio_codec="mp3",
    )
    return base64.b64decode(response.audios[0])


def assess(text: str) -> dict[str, float]:
    """Sarvam Prism: calibrated probabilities that Grandma's message needs her family's attention."""
    response = client().decisions.create(
        model="sarvam-prism",
        state=text,
        questions={
            "health": {
                "type": "noul",
                "instructions": "Does the speaker mention pain, illness, a fall, a doctor visit or missed medicine?",
            },
            "lonely": {
                "type": "noul",
                "instructions": "Does the speaker sound lonely, sad, or as if they feel neglected?",
            },
        },
    )
    return {key: float(answer.noul) for key, answer in response.answers.items()}


def chat(system: str, user: str, max_tokens: int = 600) -> str:
    response = client().chat.completions_v2(
        model="sarvam-105b-conversations",
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=0.7,
        max_tokens=max_tokens,
    )
    return (response.choices[0].message.content or "").strip()


def parse_json_list(raw: str) -> list[str]:
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if not match:
        return []
    try:
        items = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    return [str(item).strip() for item in items if str(item).strip()]
