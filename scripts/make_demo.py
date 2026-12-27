"""Build demo/: three weeks between Manu and his Dida, made with real Sarvam calls and SYNTHETIC voices.

Run once with a key in .env:  python -m scripts.make_demo
The app loads demo/demo.json on start (see backend/demo.py), so judges always find a working family.
"""
import base64
import json
import shutil
import sys

from backend import audio, config, sarvam_svc as s

LANG = "bn-IN"
CHILD, ELDER = "Manu", "Dida"
CHILD_SPEAKER, ELDER_SPEAKER = "rohan", "ritu"  # synthetic stand-ins, never a real person's voice
OUT = config.DEMO_DIR

# Each of Dida's lines carries the phrase the app teaches from it (her exact words).
STORY = [
    {"who": "child", "days": 20, "text": "Dida! I won a prize at school today. I wish you were here to see it."},
    {"who": "elder", "days": 19.5, "text": "আমার সোনা! খুব আনন্দ হলো রে। খেয়েছিস?",
     "phrase": ("খেয়েছিস?", "Did you eat?"), "learned": 17, "tries": [(18, 0.46, "খেয়েছি"), (17, 0.86, "খেয়েছিস")]},
    {"who": "child", "days": 16, "text": "I'm eating dal and rice now and thinking of you.", "phrase": 0},
    {"who": "elder", "days": 15.5, "text": "হ্যাঁ রে, খেয়েছি। তুই বাংলায় জিজ্ঞেস করলি, খুব ভালো লাগলো!",
     "phrase": ("খুব ভালো লাগলো", "I'm so glad"), "learned": 12, "tries": [(12, 0.91, "খুব ভালো লাগলো")]},
    {"who": "child", "days": 10, "text": "My exams finished today. Now I have holidays!", "phrase": 1},
    {"who": "elder", "days": 9.5, "text": "আজ হাঁটুটা একটু ব্যথা করছে। তুই নেই, বাড়িটা খুব চুপচাপ লাগে।",
     "phrase": ("বাড়িটা খুব চুপচাপ লাগে", "The house feels very quiet")},
    {"who": "child", "days": 9, "text": "Dida, please rest your knee. Did you see the doctor?",
     "native": "দিদা, প্লিজ তোমার হাঁটুটা বিশ্রাম দাও। তুমি কি ডাক্তার দেখিয়েছ?"},  # the model wrote দাদিমা
    {"who": "weekly", "days": 7},
    {"who": "elder", "days": 5.5, "text": "ডাক্তারের কাছে গেছিলাম, সব ঠিক আছে। তোর শরীর কেমন আছে সোনা?",
     "phrase": ("শরীর কেমন আছে?", "How is your health?"), "learned": 3,
     "tries": [(4, 0.52, "শরীর কেমন"), (3, 0.83, "শরীর কেমন আছে")]},
    {"who": "child", "days": 2, "text": "I'm coming home for Poush Sankranti!", "phrase": 3, "unplayed": True},
    {"who": "elder", "days": 1, "text": "পৌষ সংক্রান্তিতে আসছিস! তোর প্রিয় পাটিসাপটা পিঠে বানাবো।",
     "phrase": ("পাটিসাপটা পিঠে", "Patishapta pithe (sweet rolled crepes)")},
]
WEEKLY = ("This week Manu learned to say “খেয়েছিস?” and “খুব ভালো লাগলো”, and sent them to you in his own voice. "
          "He is practising more of your words every day. Reply and tell him how your knee is.")
# Daily revision of learned phrases (phrase index, days ago, score), so the demo shows a live streak.
REVIEWS = [(0, 2, 0.9), (1, 1, 0.88), (3, 0.05, 0.92)]


def speak(text: str, speaker: str, pace: float = 1.0) -> bytes:
    response = s.client().text_to_speech.convert(text=text, language_code=LANG, speaker=speaker, model="bulbul:v3",
                                                 pace=pace, output_audio_codec="mp3")
    return audio.to_wav(base64.b64decode(response.audios[0]), trim=True)


def enrich(demo: dict) -> None:
    """Each phrase gets a clip of Dida saying it (cut from her message) and a word-by-word breakdown."""
    from backend import core

    core.spend = lambda units=1: None  # an offline script, not a visitor
    sources = [m for m in demo["messages"] if m["direction"] == "to_child"]
    for i, phrase in enumerate(demo["phrases"]):
        source = next((m for m in sources if s.squash(phrase["native"]) in s.squash(m["native"])), None)
        if source:
            wav = audio.to_wav((OUT / source["original_audio"]).read_bytes())
            clip = core.cut_phrase(wav, source["native"], phrase["native"], LANG)
            if clip:
                name = f"p{i}-dida.mp3"
                (OUT / name).write_bytes(audio.to_mp3(clip))
                phrase["her_audio"] = name
                if name not in demo["files"]:
                    demo["files"].append(name)
        phrase["words"] = s.gloss(phrase["native"], config.ELDER_LANGS[LANG]) or None
        print("...", phrase["native"], "| her clip:", bool(phrase.get("her_audio")), "| words:", bool(phrase["words"]))


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir()
    files: list[str] = []

    def save(name: str, wav: bytes) -> str:
        (OUT / name).write_bytes(audio.to_mp3(wav))
        files.append(name)
        return name

    ui = {key: s.translate(label, "en-IN", LANG) for key, label in config.ELDER_UI_EN.items()}
    said_it = s.translate(f"{CHILD} {config.SAID_IT_EN}", "en-IN", LANG)
    phrases, practice, messages, real_wavs = [], [], [], []
    for i, step in enumerate(STORY):
        print("...", step["who"], step["days"])
        if step["who"] == "elder":
            wav = speak(step["text"], ELDER_SPEAKER)
            english = s.converse(step["text"], LANG, "en-IN")
            messages.append({"direction": "to_child", "days_ago": step["days"], "native": step["text"], "english": english,
                             "original_audio": save(f"m{i}-dida.mp3", wav), "flags": s.assess(english)})
            native, meaning = step["phrase"]
            index = len(phrases)
            phrase = {"native": native, "english": meaning, "days_ago": step["days"] - 0.01,
                      "roman": s.romanise(native, LANG),
                      "audio": save(f"p{index}-slow.mp3", speak(native, config.NARRATOR_SPEAKER, pace=0.75))}
            real = speak(native, CHILD_SPEAKER) if step.get("learned") else None
            real_wavs.append(real)
            if real:
                phrase.update(real_audio=save(f"p{index}-manu.mp3", real), real_seconds=audio.seconds(real),
                              best=max(score for _, score, _ in step["tries"]), learned_days_ago=step["learned"])
            practice += [{"phrase": index, "days_ago": d, "score": sc, "passed": sc >= config.PASS_SCORE, "heard": h}
                         for d, sc, h in step.get("tries", [])]
            phrases.append(phrase)
            continue
        if step["who"] == "child":
            translated = step.get("native") or s.converse(step["text"], "en-IN", LANG)
            segments, english, native, real_seconds, note = [], [], [], 0.0, None
            if "phrase" in step:
                p = phrases[step["phrase"]]
                segments.append(real_wavs[step["phrase"]])
                real_seconds = audio.seconds(real_wavs[step["phrase"]])
                english.append(f"“{p['english']}” (in my own voice)")
                native.append(p["native"])
                note = f"🎉 {said_it}"
            segments.append(speak(translated, CHILD_SPEAKER))
            english.append(step["text"])
            native.append(translated)
            wav = audio.join(*segments)
            messages.append({"direction": "to_elder", "days_ago": step["days"], "english": " ".join(english),
                             "native": " ".join(native), "audio": save(f"m{i}-manu.mp3", wav), "note": note,
                             "real_seconds": real_seconds, "total_seconds": audio.seconds(wav),
                             "played": not step.get("unplayed")})
        else:
            native = s.converse(WEEKLY, "en-IN", LANG)
            wav = speak(native, config.NARRATOR_SPEAKER)
            messages.append({"direction": "to_elder", "kind": "weekly", "days_ago": step["days"], "english": WEEKLY,
                             "native": native, "audio": save(f"m{i}-weekly.mp3", wav),
                             "total_seconds": audio.seconds(wav), "played": True})

    practice += [{"phrase": p, "days_ago": d, "score": sc, "passed": True, "heard": phrases[p]["native"]}
                 for p, d, sc in REVIEWS]
    demo = {
        "note": "Synthetic Bulbul voices. Generated by scripts/make_demo.py.",
        "child": {"name": CHILD, "voice_id": f"bulbul:{CHILD_SPEAKER}"},
        "elder": {"name": ELDER, "lang": LANG, "ui": ui, "said_it": said_it},
        "phrases": phrases, "practice": practice, "messages": messages, "files": files,
    }
    enrich(demo)
    (OUT / "demo.json").write_text(json.dumps(demo, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {len(files)} audio files and demo.json to {OUT}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--enrich"]:  # add her clips and breakdowns to the existing demo without remaking it
        data = json.loads((OUT / "demo.json").read_text(encoding="utf-8"))
        enrich(data)
        (OUT / "demo.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    else:
        main()
