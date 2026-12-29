"""Automated tests for Google Calendar MCP: encrypted vault, Social Media Kit, mocked API, auto-refresh, and Stdio."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
import respx
from cryptography.fernet import Fernet

from gcal_mcp.calendar_client import (
    GoogleCalendarClient,
    color_for_channel,
    format_social_media_kit,
)
from gcal_mcp.cli import main as cli_main
from gcal_mcp.config import Settings
from gcal_mcp.mcp_server import CalendarMCPHandler
from gcal_mcp.vault import CalendarVault


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(
        host="127.0.0.1",
        port=8766,
        base_url="http://127.0.0.1:8766",
        data_dir=tmp_path,
        db_path=tmp_path / "vault.db",
        vault_key=Fernet.generate_key().decode("utf-8"),
        default_calendar_id="primary",
        timezone="Europe/Dublin",
        default_slot_minutes=15,
        google_client_id="test-google-client-id",
        google_client_secret="test-google-client-secret",
    )


@pytest.fixture()
def vault(settings: Settings) -> CalendarVault:
    return CalendarVault(db_path=settings.db_path, vault_key=settings.vault_key)


def test_vault_encrypts_tokens_at_rest(vault: CalendarVault) -> None:
    secret_at = "ya29.CALENDAR_SECRET_ACCESS"
    secret_rt = "1//CALENDAR_SECRET_REFRESH"

    saved = vault.upsert_credential(
        email="creator@example.com",
        access_token=secret_at,
        refresh_token=secret_rt,
        expires_at=int(time.time()) + 3600,
        scopes=["https://www.googleapis.com/auth/calendar.events"],
    )
    assert saved.access_token == secret_at
    assert saved.refresh_token == secret_rt
    assert (vault.db_path.stat().st_mode & 0o777) == 0o600

    raw = vault.db_path.read_bytes()
    assert secret_at.encode("utf-8") not in raw
    assert secret_rt.encode("utf-8") not in raw

    # Single-use OAuth state
    st = vault.create_state()
    assert vault.consume_state(st) is True
    assert vault.consume_state(st) is False


def test_social_media_kit_and_channel_colors() -> None:
    kit = format_social_media_kit(
        channel="Channel A",
        platforms=["YouTube", "Facebook"],
        title="How History Flipped Overnight",
        content_format="Short",
        hook="3 minutes that changed everything",
        caption="Watch till the end!",
        hashtags=["history", "#shorts"],
        asset_path="Export/ep04.mp4",
        thumbnail_path="Export/ep04.png",
        pinned_comment="What topic next?",
    )
    assert "=== SOCIAL MEDIA KIT ===" in kit
    assert "Channel:     Channel A" in kit
    assert "#history #shorts" in kit
    assert "Media:     Export/ep04.mp4" in kit
    assert "[ ] Upload video/media" in kit

    # Deterministic color assignment
    assert color_for_channel("Channel A") == color_for_channel("channel a")
    assert color_for_channel("Channel A", explicit_color_id="6") == "6"


@pytest.mark.asyncio
async def test_auto_refresh_schedule_slot_and_free_slots(settings: Settings, vault: CalendarVault) -> None:
    # Store expired token to verify silent Google refresh
    vault.upsert_credential(
        email="creator@example.com",
        access_token="expired-token",
        refresh_token="valid-refresh-token",
        expires_at=int(time.time()) - 300,
        scopes=["https://www.googleapis.com/auth/calendar.events"],
    )

    with respx.mock(assert_all_called=True) as mock:
        mock.post("https://oauth2.googleapis.com/token").mock(
            return_value=httpx.Response(200, json={"access_token": "fresh-gcal-token", "expires_in": 3600})
        )
        # Overlap check returns empty, then POST creates the 15-min event
        events_get = mock.get("https://www.googleapis.com/calendar/v3/calendars/primary/events")
        events_get.side_effect = [
            httpx.Response(200, json={"items": []}),
            httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "ev_busy",
                            "summary": "Existing Slot",
                            "start": {"dateTime": "2026-12-30T10:00:00+00:00"},
                            "end": {"dateTime": "2026-12-30T10:15:00+00:00"},
                        }
                    ]
                },
            ),
        ]
        mock.post("https://www.googleapis.com/calendar/v3/calendars/primary/events").mock(
            return_value=httpx.Response(
                200,
                json={
                    "id": "ev_123",
                    "summary": "[Brand A | YouTube + Facebook] Episode 1",
                    "start": {"dateTime": "2026-12-30T17:00:00+00:00"},
                    "end": {"dateTime": "2026-12-30T17:15:00+00:00"},
                    "colorId": "9",
                    "htmlLink": "https://calendar.google.com/event?eid=ev_123",
                    "description": "=== SOCIAL MEDIA KIT ===",
                    "extendedProperties": {"private": {"channel": "brand a", "channel_display": "Brand A"}},
                },
            )
        )

        async with httpx.AsyncClient() as http:
            client = GoogleCalendarClient(settings=settings, vault=vault, http_client=http)
            handler = CalendarMCPHandler(client=client)

            resp = await handler.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {
                        "name": "gcal_schedule_content_slot",
                        "arguments": {
                            "channel": "Brand A",
                            "title": "Episode 1",
                            "start_time": "2026-12-30T17:00:00",
                            "platforms": ["YouTube", "Facebook"],
                            "hook": "Big hook!",
                            "hashtags": ["shorts"],
                        },
                    },
                }
            )
            assert resp is not None
            assert resp["result"]["isError"] is False
            booked = json.loads(resp["result"]["content"][0]["text"])
            assert booked["event_id"] == "ev_123"
            assert booked["overlap_warnings"] == []

            # Free slots check excludes 10:00-10:15 busy slot
            free = await client.find_free_slots(date_str="2026-12-30", window_start_hour=10, window_end_hour=11)
            assert free["busy_count"] == 1
            assert len(free["free_slots"]) == 3  # 10:15, 10:30, 10:45

    cred = vault.get_credential()
    assert cred is not None
    assert cred.access_token == "fresh-gcal-token"


def test_cli_mcp_config_and_install_skill(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GCAL_MCP_DATA_DIR", str(tmp_path / "data"))
    cfg = tmp_path / "mcp_config.json"
    cfg.write_text(json.dumps({"mcpServers": {"social-analytics": {"command": "x"}}}), encoding="utf-8")

    assert cli_main(["mcp-config", "--install-antigravity", "--config-path", str(cfg)]) == 0
    merged = json.loads(cfg.read_text(encoding="utf-8"))
    assert "social-analytics" in merged["mcpServers"]
    assert "google-calendar" in merged["mcpServers"]

    dest = tmp_path / "skills" / "content-calendar"
    assert cli_main(["install-skill", "--dest", str(dest)]) == 0
    assert (dest / "SKILL.md").is_file()


def test_stdio_roundtrip(tmp_path: Path) -> None:
    env = dict(os.environ)
    env["GCAL_MCP_DATA_DIR"] = str(tmp_path)
    reqs = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "gcal_status", "arguments": {}}}),
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "gcal_mcp.cli", "stdio"],
        input=reqs,
        text=True,
        capture_output=True,
        env=env,
        timeout=15,
        check=True,
    )
    lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip()]
    assert len(lines) == 3
    tools = json.loads(lines[1])["result"]["tools"]
    assert len(tools) == 8
    status = json.loads(json.loads(lines[2])["result"]["content"][0]["text"])
    assert status["connected"] is False
    assert status["default_slot_minutes"] == 15


@pytest.mark.asyncio
async def test_general_create_event(settings: Settings, vault: CalendarVault) -> None:
    vault.upsert_credential(
        email="user@example.com",
        access_token="valid-token",
        refresh_token="rt",
        expires_at=int(time.time()) + 3600,
        scopes=["https://www.googleapis.com/auth/calendar.events"],
    )
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://www.googleapis.com/calendar/v3/calendars/primary/events").mock(
            return_value=httpx.Response(200, json={"items": []})
        )
        mock.post("https://www.googleapis.com/calendar/v3/calendars/primary/events").mock(
            return_value=httpx.Response(
                200,
                json={
                    "id": "ev_meet_1",
                    "summary": "Design Review",
                    "start": {"dateTime": "2026-12-30T14:00:00+00:00"},
                    "end": {"dateTime": "2026-12-30T14:30:00+00:00"},
                    "htmlLink": "https://calendar.google.com/event?eid=ev_meet_1",
                },
            )
        )
        async with httpx.AsyncClient() as http:
            client = GoogleCalendarClient(settings=settings, vault=vault, http_client=http)
            handler = CalendarMCPHandler(client=client)
            resp = await handler.handle_message(
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {
                        "name": "gcal_create_event",
                        "arguments": {
                            "summary": "Design Review",
                            "start_time": "2026-12-30T14:00:00",
                            "duration_minutes": 30,
                            "location": "Google Meet",
                            "attendees": ["teammate@example.com"],
                        },
                    },
                }
            )
            assert resp is not None and resp["result"]["isError"] is False
            ev = json.loads(resp["result"]["content"][0]["text"])
            assert ev["event_id"] == "ev_meet_1"
            assert ev["summary"] == "Design Review"

