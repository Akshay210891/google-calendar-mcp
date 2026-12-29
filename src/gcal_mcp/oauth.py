"""Google OAuth 2.0 flow for Google Calendar API with automatic silent token refresh."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from gcal_mcp.config import Settings

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v2/userinfo"

GOOGLE_CALENDAR_SCOPES: List[str] = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/userinfo.email",
]


class CalendarOAuthError(RuntimeError):
    """Raised when Google Calendar OAuth exchange or refresh fails."""


def build_google_authorize_url(settings: Settings, state: str) -> str:
    if not settings.google_configured:
        raise CalendarOAuthError(
            "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be set in .env before connecting Google Calendar."
        )
    params = {
        "client_id": settings.google_client_id,
        "redirect_uri": settings.google_redirect_uri,
        "response_type": "code",
        "scope": " ".join(GOOGLE_CALENDAR_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_google_code(
    settings: Settings,
    code: str,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    if not settings.google_configured:
        raise CalendarOAuthError("Google OAuth credentials are not configured.")

    owns = client is None
    http = client or httpx.AsyncClient(timeout=20.0)
    try:
        resp = await http.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "redirect_uri": settings.google_redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        if resp.status_code >= 400:
            raise CalendarOAuthError(f"Google token exchange failed ({resp.status_code}): {resp.text}")
        data = resp.json()
        expires_in = int(data.get("expires_in", 3600))
        return {
            "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token"),
            "expires_at": int(time.time()) + expires_in,
            "scopes": data.get("scope", " ".join(GOOGLE_CALENDAR_SCOPES)).split(),
        }
    finally:
        if owns:
            await http.aclose()


async def refresh_google_token(
    settings: Settings,
    refresh_token: str,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    if not settings.google_configured:
        raise CalendarOAuthError("Google OAuth credentials are not configured.")

    owns = client is None
    http = client or httpx.AsyncClient(timeout=20.0)
    try:
        resp = await http.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": settings.google_client_id,
                "client_secret": settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code >= 400:
            raise CalendarOAuthError(f"Google token refresh failed ({resp.status_code}): {resp.text}")
        data = resp.json()
        expires_in = int(data.get("expires_in", 3600))
        return {
            "access_token": data["access_token"],
            "expires_at": int(time.time()) + expires_in,
            "refresh_token": data.get("refresh_token"),
        }
    finally:
        if owns:
            await http.aclose()


async def fetch_google_email(
    access_token: str,
    client: Optional[httpx.AsyncClient] = None,
) -> str:
    owns = client is None
    http = client or httpx.AsyncClient(timeout=15.0)
    try:
        resp = await http.get(
            GOOGLE_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if resp.status_code >= 400:
            return "connected-google-account"
        return str(resp.json().get("email") or "connected-google-account")
    finally:
        if owns:
            await http.aclose()
