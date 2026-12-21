"""
config.py — Application configuration.
All sensitive values can be overridden via a .env file.
"""
import os
from dotenv import load_dotenv

# Load .env if it exists
load_dotenv()

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    # -----------------------------------------------------------
    # Flask / Security
    # -----------------------------------------------------------
    SECRET_KEY = os.environ.get("SECRET_KEY", "super-secret-key-change-in-production")

    # -----------------------------------------------------------
    # Database
    # -----------------------------------------------------------
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{os.path.join(BASE_DIR, 'attendance.db')}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # -----------------------------------------------------------
    # API Security
    # -----------------------------------------------------------
    # This key must match the API_KEY defined in the ESP32 sketch.
    API_KEY = os.environ.get("API_KEY", "nfc-api-key-change-me")

    # -----------------------------------------------------------
    # Admin credentials (hashed at runtime in __init__.py)
    # -----------------------------------------------------------
    ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "admin123")

    # -----------------------------------------------------------
    # JARVIS AI Assistant (OpenRouter)
    # -----------------------------------------------------------
    # (Legacy) kept for backwards compatibility; not used when GROQ_API_KEY is set.
    OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
    OPENROUTER_MODEL   = os.environ.get("OPENROUTER_MODEL", "openai/gpt-3.5-turbo")
    OPENROUTER_URL     = "https://openrouter.ai/api/v1/chat/completions"

    # -----------------------------------------------------------
    # NEXERA AI Assistant (Groq)
    # -----------------------------------------------------------
    GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
    GROQ_MODEL   = os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b")

    # -----------------------------------------------------------
    # Default student password (when admin registers a student)
    # -----------------------------------------------------------
    DEFAULT_STUDENT_PASSWORD = os.environ.get("DEFAULT_STUDENT_PASSWORD", "Student123!")

    # -----------------------------------------------------------
    # Attendance rules
    # -----------------------------------------------------------
    # Minimum minutes between two scans of the same UID for the same subject
    DUPLICATE_WINDOW_MINUTES = int(os.environ.get("DUPLICATE_WINDOW_MINUTES", 5))

    # -----------------------------------------------------------
    # Telegram Bot
    # -----------------------------------------------------------
    TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")


class DevelopmentConfig(Config):
    DEBUG = True


class ProductionConfig(Config):
    DEBUG = False


# Active configuration
config = DevelopmentConfig()
