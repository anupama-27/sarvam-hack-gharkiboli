import os
from datetime import timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

try:  # trust the OS certificate store (corporate proxies like Zscaler re-sign HTTPS)
    import truststore

    truststore.inject_into_ssl()
except ImportError:
    pass

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
MEDIA_DIR = DATA_DIR / "media"
DB_PATH = DATA_DIR / "ghar_ki_boli.db"
FRONTEND_DIR = ROOT / "frontend"
DEMO_DIR = ROOT / "demo"

CHILD_LANG = "en-IN"
MAX_MESSAGE_CHARS = 500
NARRATOR_SPEAKER = os.getenv("NARRATOR_SPEAKER", "ishita")
IST = timezone(timedelta(hours=5, minutes=30))

# Every Sarvam-backed action counts towards this, so a public demo link can't drain the credits.
DAILY_LIMIT = int(os.getenv("DAILY_LIMIT", "200"))
# Opening any page with ?judge=<JUDGE_CODE> lifts the daily limit on that browser (empty = off).
JUDGE_CODE = os.getenv("JUDGE_CODE", "")
JUDGE_LIMIT = int(os.getenv("JUDGE_LIMIT", "1000"))

# Languages a grandparent can speak: voice cloning supports all of these, and Mayura translates them.
ELDER_LANGS = {
    "ta-IN": "Tamil",
    "hi-IN": "Hindi",
    "te-IN": "Telugu",
    "kn-IN": "Kannada",
    "ml-IN": "Malayalam",
    "bn-IN": "Bengali",
    "mr-IN": "Marathi",
    "gu-IN": "Gujarati",
    "pa-IN": "Punjabi",
    "od-IN": "Odia",
}

# Prism probability above which the family sees a "check on her" badge.
ALERT_THRESHOLD = 0.6
# No message to a grandparent for this many days shows a nudge.
NUDGE_DAYS = 3
# Share of characters that must match for a practised phrase to count as learned.
PASS_SCORE = 0.6

# Labels for the grandparent's screen and WhatsApp prompts; translated into her language once.
ELDER_UI_EN = {
    "start": "Tap here to start",
    "hold": "Hold this button and speak",
    "listening": "I am listening",
    "sending": "Sending your message",
    "replay": "Listen again",
    "waiting": "No new messages",
    "home": "Home",
    "who_for": "Who is this message for?",
    "welcome": "Namaste! Your grandchildren's voice messages will come here. Just reply with a voice note.",
    "sent": "Sent",
}
# Shown to her (in her language) on a message the grandchild said in their real voice: "<name> said this..."
SAID_IT_EN = "said this in your language, in their own voice!"

# WhatsApp Cloud API (optional: the web app works without it).
WA_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
WA_PHONE_ID = os.getenv("WHATSAPP_PHONE_ID", "")
WA_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "")
WA_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")
WA_NUMBER = os.getenv("WHATSAPP_NUMBER", "")  # the bot's number, digits only, for wa.me links
WA_GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v25.0")
# Outside WhatsApp's 24-hour window only approved templates can be sent.
WA_TEMPLATE = os.getenv("WHATSAPP_TEMPLATE", "hello_world")
WA_TEMPLATE_LANG = os.getenv("WHATSAPP_TEMPLATE_LANG", "en_US")
