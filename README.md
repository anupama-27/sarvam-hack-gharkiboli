# Ghar Ki Boli 🏡

**Your cloned voice is the training wheels. Your real voice is the goal.**

Millions of Indian grandchildren grow up speaking English, while their grandparents speak Tamil, Bengali or Hindi.
Calls get short and awkward. Translation apps help for a day, but they keep the grandchild a stranger to the
language of home (*ghar ki boli*).

Ghar Ki Boli connects them, and then slowly makes itself unnecessary:

1. **Day 1:** the grandchild types in English. The grandparent hears it **in her language, in the grandchild's own
   cloned voice**, as a WhatsApp voice note. She replies with a voice note, and the grandchild reads it in English and
   hears her real voice.
2. **Every message she sends becomes a lesson.** Sarvam 105B picks one phrase from *her own words* ("சாப்பிட்டியா?",
   *did you eat?*), shows it in English letters, and Bulbul says it slowly. The grandchild says it into the mic and
   Saaras checks the pronunciation.
3. **Learned phrases are sent in the grandchild's REAL voice**, stitched into the same voice note as the cloned part.
   She sees *"🎉 Aarav said this in your language, in their own voice!"*.
4. An **independence meter** tracks how much of what they send is their real voice: 0% → 11% → 38% → … The clone fades.

Built for the Sarvam AI Year-End Hackathon, track **Call Family More**.

**Try it:** open `/demo` for a family three weeks in (Aarav and his Paati, synthetic demo voices).

## What's in it

| | |
|---|---|
| 📱 **WhatsApp-native grandparent** | No app, no link to remember. She taps one invite link once, then just sends and receives voice notes. |
| 🎙️ **Hybrid voice notes** | Real-voice phrases plus cloned-voice sentences in one OGG/Opus voice note. |
| 📚 **Her phrasebook** | One phrase from each of her messages, with romanised spelling, slow audio, pronunciation scoring and a daily streak. |
| 📈 **Independence meter** | Weekly share of real voice versus clone. |
| 👨‍👩‍👧‍👦 **Family graph** | Many grandchildren and many grandparents, each grandparent in their own language. A grandparent with several grandchildren swipe-replies, names one ("tell Meera…"), or taps a button with their name. |
| 💛 **Family care** | Sarvam Prism scores every message from her for health worries and loneliness, shown as a 4-week trend with alerts. Adds a nudge after 3 quiet days, and festival-aware conversation starters. |
| 📮 **Weekly note** | A narrated voice note in her language telling her what her grandchild learned this week. |
| 🧓 **Simple web screen too** | For grandparents without WhatsApp: big photos, auto-play, one hold-to-talk button, no English. |

## How it uses Sarvam

| Step | Sarvam product |
|---|---|
| Her voice note → text in her language, the grandchild's speech → English, and checking practice attempts | **Saaras v4** |
| Family speech in both directions, plus phrase picking, romanisation, addressee detection, starters and the weekly note | **Sarvam 105B** (`sarvam-105b-conversations`) |
| Grandchild's cloned voice speaking her language | **Instant voice cloning** (cross-lingual, Content Studio) |
| Slow phrase pronunciation and weekly narration | **Bulbul v3** |
| Health and loneliness signals with calibrated probabilities | **Sarvam Prism** (Decisions API) |
| Labels on her screen and WhatsApp prompts, plus a fallback translator | **Mayura** / **Sarvam-Translate** |

**Why 105B for translation:** family speech is colloquial. In side-by-side tests, Mayura turned
*"நீ இல்லாம வீடு ரொம்ப அமைதியா இருக்கு"* ("the house is so quiet without you") into "It's nice to be home alone". It
also code-mixed English words ("knee-அ", "curd rice") that a Tamil-only grandmother can't follow. 105B kept the meaning,
so Prism then flagged the loneliness. If 105B's output isn't in her script, the app falls back to Mayura.

## Run it

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt     # includes a bundled ffmpeg, no system install needed
cp .env.example .env                          # paste your key from https://indus.sarvam.ai/key-management
.venv/bin/uvicorn backend.main:app --port 8000
```

Open http://localhost:8000. The microphone needs `localhost` or HTTPS, so phones need the deployed link or a tunnel
(`cloudflared tunnel --url http://localhost:8000`).

**Tests** stub every Sarvam and WhatsApp call, so they cost no credits:

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -q
```

**Demo family:** `demo/` holds a pre-generated family loaded on every start, so free hosts that wipe their disk still
show it. Regenerate it with `python -m scripts.make_demo`, which costs a few credits.

## Deploy (Docker)

```bash
docker build -t ghar-ki-boli . && docker run -p 7860:7860 --env-file .env ghar-ki-boli
```

This works on Hugging Face Spaces (Docker SDK, port 7860), Render and Railway. Set `SARVAM_API_KEY` (and the
WhatsApp variables) as **secrets** on the host, never in the repo. `DAILY_LIMIT` caps Sarvam-backed actions per day, so
a public link can't drain your credits.

## WhatsApp setup (Meta Cloud API, free test number)

1. At developers.facebook.com, **Create App** and choose WhatsApp. Under **API Setup**, copy the *Phone number ID* and a
   token, and add up to 5 recipient numbers (test numbers can only message verified recipients).
2. Set `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID`, `WHATSAPP_NUMBER` (the bot's number, digits only),
   `WHATSAPP_VERIFY_TOKEN` (any string you choose) and `WHATSAPP_APP_SECRET` (App settings → Basic).
3. Under **Configuration → Webhook**, use `https://<your-host>/webhooks/whatsapp` with the same verify token, and
   subscribe to `messages`.
4. On the grandchild's page, **Share on WhatsApp** sends her an invite link. She taps it and presses send, and her
   number is linked.

WhatsApp only allows free-form messages within 24 hours of her last message. Outside that window the app sends one
template (`WHATSAPP_TEMPLATE`, `hello_world` by default) and queues the voice notes. Her reply opens the window and
they are delivered. Voice notes are sent as OGG/Opus with `voice: true`, and WhatsApp's `played` status shows the
grandchild "✓ heard it".

## Responsible use

- Only the **grandchild's** voice is ever cloned, with an explicit consent checkbox, and it can be deleted any time. The
  grandparent's voice is never cloned or altered; the grandchild always hears her real recording.
- Every cloned segment is labelled "AI voice", and the demo uses synthetic voices only.
- Prism flags are hints for the family, not medical advice, and the app says so.
- Each person's secret link is their only access control. That's fine for a hackathon, but not for production.

## Related work

[Virasat](https://github.com/SachetVijay/Virasat) (Sarvam Campus Challenge) preserves grandparents' stories by
cloning the **elder's** voice to speak the grandchild's language. Ghar Ki Boli goes the other way: it clones the
**grandchild**, temporarily, so that the grandchild ends up speaking the grandparent's language in their own voice.
