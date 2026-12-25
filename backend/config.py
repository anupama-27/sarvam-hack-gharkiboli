import os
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
DB_PATH = DATA_DIR / "apni_awaaz.db"
FRONTEND_DIR = ROOT / "frontend"

CHILD_LANG = "en-IN"
MAX_MESSAGE_CHARS = 500
PODCAST_SPEAKER = os.getenv("PODCAST_SPEAKER", "ishita")

# Languages Grandma can speak: voice cloning supports all of these, and Mayura translates them.
GRANDMA_LANGS = {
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

# Prism probability above which the parent sees a "check on her" badge.
ALERT_THRESHOLD = 0.6

# English labels for Grandma's screen; translated into her language once, at setup.
GRANDMA_UI_EN = {
    "start": "Tap to start",
    "hold": "Hold and speak",
    "listening": "Listening...",
    "sending": "Sending...",
    "replay": "Play again",
    "waiting": "No new messages",
}
