"""Central filesystem locations so every module agrees on where things live."""
import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _load_dotenv(env_file: Path | None = None) -> None:
    """Read backend/.env (KEY=value lines) without overriding real environment variables."""
    env_file = env_file or (BACKEND_DIR / ".env")
    if not env_file.is_file():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.split(" #")[0].strip().strip('"').strip("'")
        if key.strip() and value:
            os.environ.setdefault(key.strip(), value)


_load_dotenv()
PROJECT_ROOT = BACKEND_DIR.parent
STORAGE_DIR = Path(os.getenv("STORAGE_DIR", BACKEND_DIR / "storage")).resolve()
MODELS_DIR = Path(os.getenv("MODELS_DIR", BACKEND_DIR / "models")).resolve()
DEFAULT_PDF_DIR = Path(os.getenv("SYLLABUS_PDF_DIR", PROJECT_ROOT / "ncert_data")).resolve()
DEFAULT_INDEX_PATH = STORAGE_DIR / "syllabus.sqlite3"
GRADER_ADAPTER_DIR = Path(os.getenv("GRADER_ADAPTER_DIR", MODELS_DIR / "grader_adapter")).resolve()
