"""Local-only FastAPI OAuth onboarding UI for connecting Google Calendar (127.0.0.1:8766)."""

from __future__ import annotations

import html
from typing import Optional
from urllib.parse import quote

from fastapi import FastAPI, Query
from fastapi.responses import HTMLResponse, RedirectResponse

from gcal_mcp import __version__
from gcal_mcp.config import Settings
from gcal_mcp.oauth import (
    CalendarOAuthError,
    build_google_authorize_url,
    exchange_google_code,
    fetch_google_email,
)
from gcal_mcp.vault import CalendarVault


def create_onboard_app(settings: Settings, vault: CalendarVault) -> FastAPI:
    app = FastAPI(title="Google Calendar MCP — Local Onboarding", version=__version__)

    @app.get("/", response_class=RedirectResponse)
    async def root() -> RedirectResponse:
        return RedirectResponse(url="/onboard", status_code=302)

    @app.get("/onboard", response_class=HTMLResponse)
    async def onboard_page(
        notice: Optional[str] = Query(None),
        error: Optional[str] = Query(None),
    ) -> HTMLResponse:
        cred = vault.get_credential()
        notice_html = f'<div class="alert ok">{html.escape(notice)}</div>' if notice else ""
        error_html = f'<div class="alert err">{html.escape(error)}</div>' if error else ""

        if cred:
            status_block = (
                f"<p><strong>Connected Account:</strong> <code>{html.escape(cred.email)}</code> "
                f"(<span class='ok-txt'>Active</span> · Refresh token stored encrypted in "
                f"<code>{html.escape(str(settings.db_path))}</code>)</p>"
                "<p>You can now press <strong>Ctrl + C</strong> in Terminal — Antigravity / Claude uses zero-port Stdio automatically.</p>"
                '<form method="post" action="/disconnect"><button class="btn danger" type="submit">Disconnect</button></form>'
            )
        else:
            status_block = "<p>No Google Calendar account connected yet.</p>"

        connect_btn = (
            '<a class="btn primary" href="/connect/google">Connect Google Calendar (OAuth 2.0)</a>'
            if settings.google_configured
            else '<span class="btn disabled">Set GOOGLE_CLIENT_ID &amp; GOOGLE_CLIENT_SECRET in .env first</span>'
        )

        page = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>Google Calendar MCP — Local Onboarding</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; background: #0b1120; color: #e2e8f0; margin: 0; padding: 2rem; }}
    .wrap {{ max-width: 760px; margin: 0 auto; }}
    h1 {{ margin: 0 0 0.75rem 0; font-size: 1.55rem; color: #f8fafc; }}
    .badges {{ display: flex; gap: 0.5rem; flex-wrap: wrap; margin-bottom: 1.25rem; }}
    .badge {{ background: #064e3b; border: 1px solid #047857; color: #6ee7b7; padding: 0.3rem 0.7rem; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }}
    .card {{ background: #111827; border: 1px solid #1f2937; border-radius: 12px; padding: 1.5rem; }}
    p {{ color: #cbd5e1; line-height: 1.5; font-size: 0.93rem; }}
    code {{ background: #0f172a; padding: 0.15rem 0.4rem; border-radius: 5px; font-size: 0.85rem; color: #93c5fd; }}
    .btn {{ display: inline-block; padding: 0.7rem 1.1rem; border-radius: 8px; text-decoration: none; font-weight: 600; font-size: 0.92rem; border: none; cursor: pointer; margin: 0.75rem 0; }}
    .btn.primary {{ background: #2563eb; color: #fff; }}
    .btn.danger {{ background: #7f1d1d; color: #fecaca; }}
    .btn.disabled {{ background: #1e293b; color: #64748b; border: 1px dashed #334155; cursor: not-allowed; }}
    .alert {{ padding: 0.85rem 1rem; border-radius: 8px; margin-bottom: 1rem; font-size: 0.9rem; }}
    .alert.ok {{ background: #064e3b; color: #a7f3d0; border: 1px solid #047857; }}
    .alert.err {{ background: #7f1d1d; color: #fecaca; border: 1px solid #b91c1c; }}
    .ok-txt {{ color: #34d399; font-weight: 600; }}
  </style>
</head>
<body>
<div class="wrap">
  <h1>Google Calendar MCP</h1>
  <div class="badges">
    <span class="badge">Local-Only ({html.escape(settings.host)}:{settings.port})</span>
    <span class="badge">Encrypted Vault (chmod 600)</span>
    <span class="badge">Default Slot: {settings.default_slot_minutes} min</span>
    <span class="badge">TZ: {html.escape(settings.timezone)}</span>
  </div>
  {notice_html}
  {error_html}
  <div class="card">
    <p>Sign in directly on Google's domain to grant your local AI agent permission to view &amp; schedule 15-minute publishing slots with Social Media Kits on your Google Calendar.</p>
    <div>{connect_btn}</div>
    <p style="font-size:0.84rem;">Authorized Redirect URI to register in Google Cloud Console:<br/><code>{html.escape(settings.google_redirect_uri)}</code></p>
    <hr style="border:0;border-top:1px solid #1f2937;margin:1.25rem 0;" />
    {status_block}
  </div>
</div>
</body>
</html>"""
        return HTMLResponse(content=page)

    @app.get("/connect/google")
    async def connect_google() -> RedirectResponse:
        state = vault.create_state()
        try:
            url = build_google_authorize_url(settings, state=state)
        except CalendarOAuthError as exc:
            return RedirectResponse(url=f"/onboard?error={quote(str(exc))}", status_code=302)
        return RedirectResponse(url=url, status_code=302)

    @app.get("/callback/google")
    async def callback_google(
        code: Optional[str] = Query(None),
        state: Optional[str] = Query(None),
        error: Optional[str] = Query(None),
    ) -> RedirectResponse:
        if error:
            return RedirectResponse(url=f"/onboard?error={quote('Google OAuth error: ' + error)}", status_code=302)
        if not code or not state or not vault.consume_state(state):
            return RedirectResponse(url="/onboard?error=Invalid+or+expired+OAuth+state", status_code=302)
        try:
            tokens = await exchange_google_code(settings, code=code)
            email = await fetch_google_email(tokens["access_token"])
            vault.upsert_credential(
                email=email,
                access_token=tokens["access_token"],
                refresh_token=tokens.get("refresh_token"),
                expires_at=tokens.get("expires_at"),
                scopes=tokens.get("scopes", []),
            )
            return RedirectResponse(
                url=f"/onboard?notice={quote(f'Connected Google Calendar for {email}! You can now stop this server (Ctrl+C).')}",
                status_code=302,
            )
        except CalendarOAuthError as exc:
            return RedirectResponse(url=f"/onboard?error={quote(str(exc))}", status_code=302)

    @app.post("/disconnect")
    async def disconnect() -> RedirectResponse:
        vault.delete_credential()
        return RedirectResponse(url="/onboard?notice=Disconnected+Google+Calendar.", status_code=302)

    return app
