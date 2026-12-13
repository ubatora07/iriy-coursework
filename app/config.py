"""Настройки одного локального приложения. Секреты не передаются шаблонам."""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
BASE_DIR = APP_DIR.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)
load_dotenv(BASE_DIR / ".env")
DATABASE_URL = os.getenv("IRII_DATABASE_URL", f"sqlite:///{(DATA_DIR / 'iriy.sqlite3').as_posix()}")
COOKIE_SECURE = os.getenv("IRII_COOKIE_SECURE", "false").lower() == "true"
COOKIE_PREFIX = os.getenv("IRII_COOKIE_PREFIX", "iriy")
ACCESS_COOKIE = f"{COOKIE_PREFIX}_access"
CSRF_COOKIE = f"{COOKIE_PREFIX}_csrf"
ACCESS_MINUTES = 30


def signing_key():
    configured = os.getenv("JWT_SECRET_KEY")
    if configured:
        return configured
    # Для локального запуска создаём свой ключ один раз, вне публичной папки.
    filename = DATA_DIR / ".jwt-secret"
    if not filename.exists():
        try:
            with filename.open("x", encoding="utf-8") as file:
                file.write(secrets.token_urlsafe(48))
        except FileExistsError:
            pass
    return filename.read_text(encoding="utf-8").strip()


JWT_SECRET = signing_key()
