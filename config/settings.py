"""Environment-based configuration loaded from the project's .env file."""

import os
from pathlib import Path

from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# Required in .env before processing vault files.
OBSIDIAN_VAULT_PATH = os.getenv("OBSIDIAN_VAULT_PATH", "")



def validate_settings() -> None:
    """Exit with the missing setting names when required values are blank."""
    required_settings = {
        "OBSIDIAN_VAULT_PATH": OBSIDIAN_VAULT_PATH,
    }
    missing = [name for name, value in required_settings.items() if not value.strip()]
    if missing:
        raise SystemExit(
            "Missing required settings (unset or blank): "
            + ", ".join(missing)
            + f". Set these values in {PROJECT_ROOT / '.env'} or the environment."
        )


validate_settings()

LOCAL_EMBEDDING_MODEL = os.getenv(
    "LOCAL_EMBEDDING_MODEL", "paraphrase-multilingual-MiniLM-L12-v2"
)
CHROMA_DB_PATH = os.getenv("CHROMA_DB_PATH", "./data/chroma_db")
STATE_DB_PATH = os.getenv("STATE_DB_PATH", "./data/state.db")

API_PORT = int(os.getenv("API_PORT", "8000"))
DASHBOARD_PORT = int(os.getenv("DASHBOARD_PORT", "8501"))
