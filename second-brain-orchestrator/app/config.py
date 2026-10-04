import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    api_key: str
    model: str
    database: Path
    projects: Path
    binary: str = "opencode"
    code_model: str = ""
    code_timeout: float = 900
    api_timeout: float = 120
    base_url: str = "https://api.openai.com/v1"

    @classmethod
    def load(cls):
        load_dotenv(ROOT / ".env")

        def path(key, default):
            value = Path(os.getenv(key, default)).expanduser()
            return (value if value.is_absolute() else ROOT / value).resolve()

        settings = cls(
            api_key=os.getenv("OPENAI_API_KEY", ""), model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
            database=path("DATABASE_PATH", "data/orchestrator.sqlite3"),
            projects=path("PROJECTS_DIR", "projects"), binary=os.getenv("OPENCODE_BIN", "opencode"),
            code_model=os.getenv("OPENCODE_MODEL", ""),
            code_timeout=float(os.getenv("OPENCODE_TIMEOUT", "900")),
            api_timeout=float(os.getenv("OPENAI_TIMEOUT", "120")),
            base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"))
        if settings.code_timeout <= 0 or settings.api_timeout <= 0:
            raise ValueError("Timeouts must be positive")
        if settings.code_model and (settings.code_model == settings.api_key or settings.code_model.startswith("sk-") or "/" not in settings.code_model):
            raise ValueError("OPENCODE_MODEL must be provider/model, not an API key")
        return settings
