from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
APP_DIR = (BASE_DIR / "app").resolve()
STATIC_DIR = (APP_DIR / "static").resolve()
TEMPLATES_DIR = (APP_DIR / "templates").resolve()
DATA_DIR = (BASE_DIR / "data").resolve()
DEFAULT_DB_PATH = (DATA_DIR / "movies.db").resolve()

MAX_BODY_BYTES = 10 * 1024
RATE_LIMIT_REQUESTS = 60
RATE_LIMIT_WINDOW_SECONDS = 60
MAX_TRACKED_IPS = 10_000
MAX_SQLITE_INT = 9_223_372_036_854_775_807

HOST = "127.0.0.1"
PORT = 8000
