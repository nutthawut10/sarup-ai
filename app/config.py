import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    try:
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = val
    except OSError:
        pass


_load_env_file(BASE_DIR / ".env")
_load_env_file(DATA_DIR / ".env")


def _get_or_create_jwt_secret() -> str:
    env_secret = os.getenv("SARUP_JWT_SECRET", "").strip()
    if env_secret:
        return env_secret
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        secret_file = DATA_DIR / ".jwt_secret"
        if secret_file.is_file():
            stored = secret_file.read_text(encoding="utf-8").strip()
            if stored:
                return stored
        generated = secrets.token_urlsafe(48)
        secret_file.write_text(generated, encoding="utf-8")
        return generated
    except OSError:
        return secrets.token_urlsafe(48)


APP_VERSION = "3.9.0"

STORAGE_ENGINE = os.getenv("SARUP_STORAGE", "sqlite").strip().lower()
MYSQL_HOST = os.getenv("SARUP_MYSQL_HOST", "db.nutthawut.dev").strip()
MYSQL_PORT = int(os.getenv("SARUP_MYSQL_PORT", "3306").strip() or "3306")
MYSQL_USER = os.getenv("SARUP_MYSQL_USER", "").strip()
MYSQL_PASSWORD = os.getenv("SARUP_MYSQL_PASSWORD", "")
MYSQL_DB = os.getenv("SARUP_MYSQL_DB", "sarup_db").strip()

SQLITE_DB_PATH = os.getenv("SARUP_SQLITE_PATH", str(DATA_DIR / "sarup.db")).strip()

AI_BASE_URL = os.getenv("SARUP_AI_BASE_URL", "https://ai.nutthawut.dev/v1").strip().rstrip("/")
AI_API_KEY = os.getenv("SARUP_AI_API_KEY", "").strip()
AI_MODEL = os.getenv("SARUP_AI_MODEL", "qwen2.5:7b").strip()

JWT_SECRET = _get_or_create_jwt_secret()
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = int(os.getenv("SARUP_JWT_EXPIRE_HOURS", "168").strip() or "168")

COOKIE_NAME = "sarup_session"
COOKIE_SECURE = os.getenv("SARUP_COOKIE_SECURE", "true").strip().lower() not in ("0", "false", "no")

DEFAULT_ADMIN_USER = os.getenv("SARUP_ADMIN_USER", "admin").strip()
DEFAULT_ADMIN_PASS = os.getenv("SARUP_ADMIN_PASS", "change_me_strong_password")
DEFAULT_ADMIN_EMAIL = os.getenv("SARUP_ADMIN_EMAIL", "admin@example.com").strip()
