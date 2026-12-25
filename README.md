# Ghar Ki Boli 🏡

**Grandkids and grandparents talk in each other's language, in their own voices.**

Many kids can't speak their grandparents' language, so calls stay short and awkward. Ghar Ki Boli ("the language of home") lets a grandchild
type or speak in English and have Grandma hear it **in her language, in the grandchild's own cloned voice**. She
replies with one big "hold to talk" button, and the grandchild reads it in English and can hear her original voice.

Built for the Sarvam AI Year-End Hackathon, track **Call Family More**.

## How it uses Sarvam

| Step | Sarvam product |
|---|---|
| Grandchild speaks → text | **Saaras v4** (`saaras:v4`) |
| English ↔ Grandma's language | **Mayura** (colloquial mode) / **Sarvam Translate** |
| Grandma hears the grandchild's own voice in her language | **Instant voice cloning** (cross-lingual) |
| Grandma speaks → text in her language | **Saaras v4** |
| "Does she mention a health problem / sound lonely?" with calibrated probabilities | **Sarvam Prism** (`sarvam-prism`) |
| Conversation starters, weekly podcast script | **Sarvam 105B** (`sarvam-105b-conversations`) |
| Podcast narration | **Bulbul v3** |
| Labels on Grandma's screen in her language | **Mayura** |

## Two screens

- **Grandchild** (`/c/<code>`): record 15 s and consent to voice cloning, chat timeline, text or mic input, starter chips,
  weekly podcast card, a link to give Grandma.
- **Grandma** (`/g/<code>`): her grandchild's photo, new messages play automatically with her language's text below,
  one big hold-to-talk button, no typing and no English. Opens as a home-screen app.

## Run it

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env        # then paste your key from https://indus.sarvam.ai/key-management
.venv/bin/uvicorn backend.main:app --port 8000
```

Open http://localhost:8000.

**On a phone** the microphone needs HTTPS. Share your local server with a free Cloudflare quick tunnel:

```bash
cloudflared tunnel --url http://localhost:8000
```

Open the `https://…trycloudflare.com` link on both phones. On Grandma's phone, use *Add to Home Screen*.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
```

The tests stub the Sarvam calls, so they cost no credits.

## Responsible use

- Voice cloning requires an explicit consent checkbox; the consent time is stored.
- Cloned audio is labelled "AI voice" in the chat.
- The family code in the link is the only access control. Fine for a demo, not for production.
