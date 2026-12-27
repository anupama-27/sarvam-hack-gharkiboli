"""Thin wrapper around the Sarvam SDK. Every Sarvam call in the app goes through here."""
import base64
import difflib
import json
import os
import re
import unicodedata

from sarvamai import SarvamAI
from sarvamai.core.api_error import ApiError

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
    try:
        response = client().text.translate(input=text, source_language_code=source, target_language_code=target, **kwargs)
    except ApiError as error:
        # Mayura sometimes fails on a short line (seen with Bengali); Sarvam-Translate handles the same text.
        if kwargs["model"] != "mayura:v1" or (error.status_code or 0) < 500:
            raise
        response = client().text.translate(input=text, source_language_code=source, target_language_code=target,
                                           model="sarvam-translate:v1")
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
    """Speak `text` in `language` using the cloned voice (cross-lingual cloning).
    The demo family uses "bulbul:<speaker>", a labelled synthetic voice, instead of a real person's clone."""
    if voice_id.startswith("bulbul:"):
        response = client().text_to_speech.convert(text=text, language_code=language, speaker=voice_id[7:],
                                                   model="bulbul:v3", output_audio_codec="mp3")
        return base64.b64decode(response.audios[0])
    response = client().voice_cloning.convert(
        voice_id=voice_id, text=text, language_code=language, output_audio_codec="mp3"
    )
    return _audio_bytes(response)


def narrate(text: str, language: str, pace: float = 1.0) -> bytes:
    """Bulbul v3 narrator voice: weekly progress notes and slow phrase pronunciation."""
    response = client().text_to_speech.convert(
        text=text,
        language_code=language,
        speaker=config.NARRATOR_SPEAKER,
        model="bulbul:v3",
        pace=pace,
        output_audio_codec="mp3",
    )
    return base64.b64decode(response.audios[0])


def transliterate(text: str, source: str, target: str = "en-IN") -> str:
    """Change script only: native -> English letters (default), or a romanised name -> native script."""
    response = client().text.transliterate(input=text, source_language_code=source, target_language_code=target)
    return response.transliterated_text.strip()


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


def chat(system: str, user: str, max_tokens: int = 600, temperature: float = 0.7) -> str:
    response = client().chat.completions_v2(
        model="sarvam-105b-conversations",
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
        max_tokens=max_tokens,
    )
    return (response.choices[0].message.content or "").strip()


# Unicode blocks of each grandparent language's script, to check a translation really is in it.
SCRIPTS = {
    "hi-IN": (0x0900, 0x097F), "mr-IN": (0x0900, 0x097F), "bn-IN": (0x0980, 0x09FF), "pa-IN": (0x0A00, 0x0A7F),
    "gu-IN": (0x0A80, 0x0AFF), "od-IN": (0x0B00, 0x0B7F), "ta-IN": (0x0B80, 0x0BFF), "te-IN": (0x0C00, 0x0C7F),
    "kn-IN": (0x0C80, 0x0CFF), "ml-IN": (0x0D00, 0x0D7F),
}


def in_script(text: str, language: str) -> bool:
    low, high = SCRIPTS.get(language, (0, 0x10FFFF))
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(low <= ord(c) <= high for c in letters) / len(letters) >= 0.6


def converse(text: str, source: str, target: str) -> str:
    """Translate family speech. It is colloquial and code-mixed, and in our side-by-side tests 105B kept its
    meaning ("the house is so quiet without you") where literal MT reversed it, and used Tamil words instead
    of English ones a grandparent can't follow. Falls back to Mayura / Sarvam-Translate."""
    if target == config.CHILD_LANG:
        system = (f"Translate this spoken {config.ELDER_LANGS.get(source, source)} message from a grandparent to "
                  "their grandchild into natural English. Keep the meaning and feelings exactly. "
                  "Reply with only the translation.")
    else:
        language = config.ELDER_LANGS.get(target, target)
        system = (f"Translate this message from a grandchild to their grandparent into warm, everyday spoken "
                  f"{language}, the way a family talks at home, using {language} words rather than English ones. "
                  f"Reply with only the translation, in {language} script.")
    try:
        result = chat(system, text, max_tokens=400, temperature=0.2).strip().strip('"“”')
    except ApiError:
        result = ""
    if result and (target == config.CHILD_LANG or in_script(result, target)):
        return result
    return translate(text, source, target, colloquial=target != config.CHILD_LANG)


def romanise(text: str, language: str) -> str:
    """How to pronounce her words in English letters (105B reads colloquial Tamil far better than transliteration)."""
    try:
        result = chat(f"Write this {config.ELDER_LANGS.get(language, language)} phrase in simple English letters, "
                      "the way an English speaker should pronounce it (for example 'saappittiyaa'). "
                      "Reply with only the romanised phrase.", text, max_tokens=60, temperature=0.1)
        result = result.strip().strip('"“”')
        if result and result.isascii():
            return result
    except ApiError:
        pass
    return transliterate(text, language)


def parse_json_list(raw: str) -> list[str]:
    """A JSON array of strings; also accepts several arrays or a numbered/bulleted list, as 105B sometimes replies."""
    items: list = []
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    try:
        items = json.loads(match.group(0)) if match else []
    except json.JSONDecodeError:
        for part in re.findall(r"\[[^\[\]]*\]", raw):
            try:
                items += json.loads(part)
            except json.JSONDecodeError:
                continue
    if not items:
        items = [re.sub(r"^\s*(?:\d+[.)]|[-*•])\s*", "", line).strip().strip('"')
                 for line in raw.splitlines() if re.match(r"^\s*(?:\d+[.)]|[-*•])\s+", line)]
    return [str(item).strip() for item in items if str(item).strip()]


def parse_json_object(raw: str) -> dict:
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        return {}
    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


def squash(text: str) -> str:
    """Lowercase and drop punctuation, symbols and spaces, keeping Indic vowel signs (category M)."""
    return "".join(c for c in text.lower() if unicodedata.category(c)[0] in "LMN")


def pick_phrase(native: str, english: str, language_name: str) -> dict:
    """105B picks one short, reusable phrase from the grandparent's own words for the grandchild to learn."""
    system = (
        f"You teach a grandchild {language_name}, using only words their grandparent actually said. "
        "From the message, copy ONE short everyday phrase (ideally 2 to 5 words) exactly as written in the "
        "original script, that the grandchild could naturally say BACK to the grandparent: a question about "
        "food, health or their day, a feeling, or a greeting. Never pick a pet name or term of endearment the "
        "grandparent uses for the child (like kanna, beta, chellam), and never a bare name. Reply with only JSON: "
        '{"native": "<exact words from the message>", "english": "<short English meaning>"}'
    )
    raw = chat(system, f"Original ({language_name}): {native}\nEnglish meaning: {english}", max_tokens=200)
    phrase = parse_json_object(raw)
    text, meaning = str(phrase.get("native", "")).strip(), str(phrase.get("english", "")).strip()
    # Only keep it if it really is her words, so the lesson never teaches something she didn't say.
    return {"native": text, "english": meaning} if text and meaning and squash(text) in squash(native) else {}


def gloss(phrase: str, language_name: str) -> list[dict]:
    """Word-by-word breakdown of a phrase: each word as written, how to say it, and what it means."""
    system = (f"Split this {language_name} phrase into its words, in order, copying each word exactly as written. "
              "For each give simple English-letter pronunciation and a short English meaning (1 to 4 words). "
              'Reply with only a JSON array: [{"word": "...", "roman": "...", "meaning": "..."}]')
    raw = chat(system, phrase, max_tokens=500, temperature=0.1)
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    try:
        items = json.loads(match.group(0)) if match else []
    except json.JSONDecodeError:
        return []
    words = [{k: str(item.get(k, "")).strip() for k in ("word", "roman", "meaning")}
             for item in items if isinstance(item, dict) and item.get("word")]
    # Keep it only if the words really are the phrase, so the breakdown never invents anything.
    if not words or squash("".join(w["word"] for w in words)) != squash(phrase):
        return []
    return words


def word_check(target: str, heard: str) -> list[dict]:
    """Which words of the target phrase Sarvam heard, for green/red feedback after a try."""
    heard_words = [squash(w) for w in heard.split() if squash(w)]
    heard_all = squash(heard)
    result = []
    for word in target.split():
        key = squash(word)
        if not key:
            continue
        best = max((difflib.SequenceMatcher(None, key, h).ratio() for h in heard_words), default=0.0)
        result.append({"word": word.strip(" ,.?!।"), "ok": key in heard_all or best >= 0.7})
    return result


def make_quiz(native: str, english: str, language_name: str, elder_name: str = "") -> dict:
    """105B turns something the grandparent said into a tiny speaking exercise: what she asked, and a short,
    natural reply the grandchild could say back to her in her language."""
    called = elder_name or "Grandma"
    system = (
        f"A grandparent, whom the grandchild calls '{called}', said something in {language_name}. Write a speaking "
        f"exercise for the grandchild, who is a beginner in {language_name}. Reply with only JSON: "
        '{"question": "<one short English line to the grandchild in the second person, starting with GRANDPARENT, '
        "e.g. 'GRANDPARENT asked if you have eaten' or 'GRANDPARENT said the house is quiet without you'>\", "
        f'"answer": "<a warm, simple reply of 2 to 5 words the grandchild could say back, in {language_name} script, '
        f"spoken style. If it addresses the grandparent, use exactly '{called}'; never use any other relationship "
        'word>", "english": "<short English meaning of that reply>"}'
    )
    data = parse_json_object(chat(system, f"Her words ({language_name}): {native}\nEnglish: {english}",
                                  max_tokens=250, temperature=0.3))
    question, answer, meaning = (str(data.get(k, "")).strip() for k in ("question", "answer", "english"))
    return {"question": question, "answer": answer, "english": meaning} if question and answer and meaning else {}


def pick_addressee(english: str, names: list[str]) -> str | None:
    """Which grandchild is a grandparent's WhatsApp voice note meant for?"""
    system = ("A grandparent sent a voice message. Reply with only the one name from the list that the "
              "message is addressed to or talks to, or NONE if it is unclear.")
    answer = chat(system, f"Names: {', '.join(names)}\nMessage: {english}", max_tokens=20).strip().strip(".").lower()
    return next((name for name in names if name.lower() == answer), None)
