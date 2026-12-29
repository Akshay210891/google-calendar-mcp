"""Encrypted local SQLite token vault for Google Calendar OAuth credentials."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from cryptography.fernet import Fernet


@dataclass
class CalendarCredential:
    id: str
    email: str
    access_token: str
    refresh_token: Optional[str]
    expires_at: Optional[int]
    scopes: List[str]
    updated_at: int

    @property
    def is_expired(self) -> bool:
        if self.expires_at is None:
            return False
        return time.time() >= (self.expires_at - 120)

    def public_summary(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "email": self.email,
            "scopes": self.scopes,
            "expires_at": self.expires_at,
            "token_status": "expired_refresh_needed" if self.is_expired else "active",
            "has_refresh_token": bool(self.refresh_token),
            "updated_at": self.updated_at,
        }


class CalendarVault:
    """Stores Google Calendar OAuth tokens encrypted with Fernet AES in local SQLite (0600)."""

    DEFAULT_ID = "google-calendar-primary"

    def __init__(self, db_path: Path, vault_key: str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._fernet = Fernet(vault_key.encode("utf-8"))
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        existed = self.db_path.exists()
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS calendar_credentials (
                    id TEXT PRIMARY KEY,
                    email TEXT NOT NULL,
                    access_token_enc BLOB NOT NULL,
                    refresh_token_enc BLOB,
                    expires_at INTEGER,
                    scopes_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS oauth_states (
                    state TEXT PRIMARY KEY,
                    created_at INTEGER NOT NULL
                );
                """
            )
        if not existed and self.db_path.exists():
            os.chmod(str(self.db_path), 0o600)

    def _encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt(plaintext.encode("utf-8"))

    def _decrypt(self, ciphertext: bytes) -> str:
        return self._fernet.decrypt(ciphertext).decode("utf-8")

    def create_state(self) -> str:
        state = secrets.token_urlsafe(32)
        now = int(time.time())
        with self._connect() as conn:
            conn.execute("DELETE FROM oauth_states WHERE created_at < ?", (now - 900,))
            conn.execute("INSERT INTO oauth_states (state, created_at) VALUES (?, ?)", (state, now))
        return state

    def consume_state(self, state: str) -> bool:
        now = int(time.time())
        with self._connect() as conn:
            row = conn.execute("SELECT created_at FROM oauth_states WHERE state = ?", (state,)).fetchone()
            if not row:
                return False
            conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
            return (now - int(row["created_at"])) <= 900

    def upsert_credential(
        self,
        *,
        email: str,
        access_token: str,
        refresh_token: Optional[str],
        expires_at: Optional[int],
        scopes: List[str],
    ) -> CalendarCredential:
        now = int(time.time())
        access_enc = self._encrypt(access_token)
        refresh_enc = self._encrypt(refresh_token) if refresh_token else None

        with self._connect() as conn:
            if refresh_enc is None:
                existing = conn.execute(
                    "SELECT refresh_token_enc FROM calendar_credentials WHERE id = ?",
                    (self.DEFAULT_ID,),
                ).fetchone()
                if existing and existing["refresh_token_enc"]:
                    refresh_enc = existing["refresh_token_enc"]

            conn.execute(
                """
                INSERT INTO calendar_credentials (
                    id, email, access_token_enc, refresh_token_enc, expires_at, scopes_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    email = excluded.email,
                    access_token_enc = excluded.access_token_enc,
                    refresh_token_enc = COALESCE(excluded.refresh_token_enc, calendar_credentials.refresh_token_enc),
                    expires_at = excluded.expires_at,
                    scopes_json = excluded.scopes_json,
                    updated_at = excluded.updated_at
                """,
                (
                    self.DEFAULT_ID,
                    email,
                    access_enc,
                    refresh_enc,
                    expires_at,
                    json.dumps(scopes),
                    now,
                ),
            )
        cred = self.get_credential()
        assert cred is not None
        return cred

    def get_credential(self) -> Optional[CalendarCredential]:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM calendar_credentials WHERE id = ?",
                (self.DEFAULT_ID,),
            ).fetchone()
        if not row:
            return None
        return CalendarCredential(
            id=str(row["id"]),
            email=str(row["email"]),
            access_token=self._decrypt(row["access_token_enc"]),
            refresh_token=self._decrypt(row["refresh_token_enc"]) if row["refresh_token_enc"] else None,
            expires_at=int(row["expires_at"]) if row["expires_at"] is not None else None,
            scopes=json.loads(row["scopes_json"]),
            updated_at=int(row["updated_at"]),
        )

    def update_tokens(
        self,
        *,
        access_token: str,
        expires_at: Optional[int],
        refresh_token: Optional[str] = None,
    ) -> None:
        now = int(time.time())
        access_enc = self._encrypt(access_token)
        with self._connect() as conn:
            if refresh_token:
                conn.execute(
                    """
                    UPDATE calendar_credentials
                    SET access_token_enc = ?, refresh_token_enc = ?, expires_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (access_enc, self._encrypt(refresh_token), expires_at, now, self.DEFAULT_ID),
                )
            else:
                conn.execute(
                    """
                    UPDATE calendar_credentials
                    SET access_token_enc = ?, expires_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (access_enc, expires_at, now, self.DEFAULT_ID),
                )

    def delete_credential(self) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM calendar_credentials WHERE id = ?", (self.DEFAULT_ID,))
            return cur.rowcount > 0
