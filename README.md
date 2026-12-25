# Ghar Ki Boli 🏡

**Your cloned voice is the training wheels. Your real voice is the goal.**

Many grandchildren speak English while their grandparents speak Tamil, Bengali or Hindi, so calls stay short.
Ghar Ki Boli ("the language of home") bridges that gap, then slowly makes itself unnecessary:

1. The grandchild types in English. Grandma hears it **in her language, in the grandchild's cloned voice**, as a WhatsApp voice note.
2. She replies by voice. The grandchild reads it in English and hears her real voice.
3. Each of her messages becomes a **phrase to learn**. The grandchild practises it, and Saaras checks the pronunciation.
4. Learned phrases are sent in the grandchild's **real voice**. An independence meter shows the clone fading away.

Built for the Sarvam AI Year-End Hackathon, track **Call Family More**. Try `/demo` for a sample family (synthetic voices).

## Features

- 📱 Grandma uses only WhatsApp, with no app and no link to open later
- 🎙️ Hybrid voice notes: real voice plus cloned voice in one message
- 📚 Phrasebook from her own words, with a streak and an independence meter
- 👨‍👩‍👧‍👦 Many grandchildren and many grandparents, each in their own language
- 💛 Family care: Prism trends for health worries and loneliness, plus nudges
- 📮 A weekly voice note telling her what her grandchild learned

## Sarvam products

| Product | Used for |
|---|---|
| Saaras v4 | Speech to text, and checking pronunciation |
| Sarvam 105B | Translating family speech, picking phrases, starters, weekly note |
| Voice cloning | The grandchild's voice speaking her language |
| Bulbul v3 | Slow pronunciation and narration |
| Prism | Health and loneliness signals |
| Mayura / Sarvam-Translate | UI labels and a fallback for translation |

## Run locally

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # add your SARVAM_API_KEY
.venv/bin/uvicorn backend.main:app --port 8000
```

Open http://localhost:8000. Run the tests (no credits used) with
`.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -q`.

## Deploy

```bash
docker build -t ghar-ki-boli . && docker run -p 7860:7860 --env-file .env ghar-ki-boli
```

This works on Hugging Face Spaces, Render or Railway. Set the keys as secrets on the host.
For WhatsApp, fill in the `WHATSAPP_*` values from `.env.example` and point the Meta webhook to `/webhooks/whatsapp`.

## Responsible use

- Only the grandchild's voice is cloned, with consent, and it can be deleted any time. Grandma's voice is never altered.
- Cloned audio is labelled "AI voice". Prism flags are hints, not medical advice.
