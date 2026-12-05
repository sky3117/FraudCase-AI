"""Central configuration. Everything AI-related is routed through the Nexus AI Platform only."""
import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
DB_PATH = DATA_DIR / "fraudcase.db"
SAMPLE_DIR = BASE_DIR / "sample_data"
FRONTEND_DIR = BASE_DIR / "frontend"
for d in (DATA_DIR, UPLOAD_DIR):
    d.mkdir(parents=True, exist_ok=True)

def _env(name, default=""):
    return os.getenv(name, default).strip()

NEXUS = {
    "base_url": _env("NEXUS_BASE_URL").rstrip("/"),
    "api_key": _env("NEXUS_API_KEY"),
    "vision_model": _env("NEXUS_VISION_MODEL", "gemini-3.1-flash-lite-image"),
    "stt_model": _env("NEXUS_STT_MODEL", "whisper-1"),
    "extract_model": _env("NEXUS_EXTRACT_MODEL", "gpt-5-nano"),
    "reconcile_model": _env("NEXUS_RECONCILE_MODEL", "claude-haiku-5-5"),
    "report_model": _env("NEXUS_REPORT_MODEL", "mistral-7b-instruct"),
    "tts_model": _env("NEXUS_TTS_MODEL", "polly-standard"),
    "tts_voice": _env("NEXUS_TTS_VOICE", "Aditi"),
    "chat_path": _env("NEXUS_CHAT_PATH", "/chat/completions"),
    "stt_path": _env("NEXUS_STT_PATH", "/audio/transcriptions"),
    "tts_path": _env("NEXUS_TTS_PATH", "/audio/speech"),
}

def nexus_enabled() -> bool:
    return bool(NEXUS["base_url"] and NEXUS["api_key"])

TZ_LABEL = "IST"
