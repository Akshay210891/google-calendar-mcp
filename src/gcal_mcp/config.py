"""Configuration loader with strict localhost defaults and cross-workspace .env discovery."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet
from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    base_url: str
    data_dir: Path
    db_path: Path
    vault_key: str
    default_calendar_id: str
    timezone: str
    default_slot_minutes: int
    google_client_id: Optional[str]
    google_client_secret: Optional[str]

    @property
    def google_configured(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def google_redirect_uri(self) -> str:
        return f"{self.base_url.rstrip('/')}/callback/google"

    @property
    def is_loopback(self) -> bool:
        return self.host in {"127.0.0.1", "localhost", "::1"}


def _ensure_vault_key(data_dir: Path, env_key: Optional[str]) -> str:
    if env_key and env_key.strip():
        key = env_key.strip()
        Fernet(key.encode("utf-8"))
        return key

    data_dir.mkdir(parents=True, exist_ok=True)
    key_file = data_dir / ".vault.key"
    if key_file.exists():
        key = key_file.read_text(encoding="utf-8").strip()
        Fernet(key.encode("utf-8"))
        return key

    key = Fernet.generate_key().decode("utf-8")
    fd = os.open(str(key_file), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(key)
    return key


def load_settings(env_file: Optional[str] = None) -> Settings:
    """
    Load settings from `.env` and process environment.

    Always checks the repository root `.env` alongside `src/gcal_mcp` so launching
    `gcal-mcp stdio` from any Antigravity/Claude workspace loads Google OAuth keys reliably.
    """
    project_root = Path(__file__).resolve().parents[2]
    if env_file:
        load_dotenv(env_file, override=False)

    default_data_dir = str(project_root / "data")
    data_dir_initial = Path(os.getenv("GCAL_MCP_DATA_DIR", default_data_dir)).expanduser().resolve()

    for candidate in (data_dir_initial.parent / ".env", project_root / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)
    load_dotenv(override=False)

    data_dir = Path(os.getenv("GCAL_MCP_DATA_DIR", default_data_dir)).expanduser().resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "vault.db"

    host = os.getenv("GCAL_MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.getenv("GCAL_MCP_PORT", "8766"))
    base_url = os.getenv("GCAL_MCP_BASE_URL", f"http://{host}:{port}").rstrip("/")

    vault_key = _ensure_vault_key(data_dir, os.getenv("GCAL_MCP_VAULT_KEY"))

    return Settings(
        host=host,
        port=port,
        base_url=base_url,
        data_dir=data_dir,
        db_path=db_path,
        vault_key=vault_key,
        default_calendar_id=os.getenv("GCAL_DEFAULT_CALENDAR_ID", "primary").strip() or "primary",
        timezone=os.getenv("GCAL_TIMEZONE", "UTC").strip() or "UTC",
        default_slot_minutes=int(os.getenv("GCAL_DEFAULT_SLOT_MINUTES", "15")),
        google_client_id=os.getenv("GOOGLE_CLIENT_ID") or None,
        google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET") or None,
    )
