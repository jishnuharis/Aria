import os
from dotenv import load_dotenv
load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

GROQ_KEYS = [os.getenv(f"GROQ_API_KEY_{i}") for i in (1, 2, 3) if os.getenv(f"GROQ_API_KEY_{i}")]
GEMINI_KEYS = [os.getenv(f"GEMINI_API_KEY_{i}") for i in (1, 2, 3) if os.getenv(f"GEMINI_API_KEY_{i}")]

TAVILY_API_KEY = os.getenv("TAVILY_API_KEY")
RESEARCH_DAILY_CAP = int(os.getenv("RESEARCH_DAILY_CAP", "8"))
RESEARCH_INACTIVITY_MINUTES = 2

GROQ_MODEL = os.getenv("GROQ_MODEL")
GEMINI_MODEL = os.getenv("GEMINI_MODEL")
LOCAL_MODEL = os.getenv("LOCAL_MODEL")

PERSONA_PATH = os.path.join(BASE_DIR, "data", "persona.json")
FILES_DIR = os.path.join(BASE_DIR, "user_files")
os.makedirs(FILES_DIR, exist_ok=True)
DB_PATH = os.path.join(BASE_DIR, "data", "companion.db")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

HEADPHONES = os.getenv("ARIA_HEADPHONES") == "1"

GOOGLE_CREDENTIALS_PATH = os.path.join(BASE_DIR, "data", "google_credentials.json")
GOOGLE_TOKEN_PATH = os.path.join(BASE_DIR, "data", "google_token.json")
ARIA_CALENDAR_ID = os.getenv("ARIA_CALENDAR_ID", "primary")

ARIA_USER_EMAIL = (os.getenv("ARIA_USER_EMAIL") or "").strip().lower()
ARIA_EMAIL_SIGNATURE = os.getenv("ARIA_EMAIL_SIGNATURE") or "Aria, personal assistant"
