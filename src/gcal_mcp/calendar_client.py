"""Async Google Calendar API v3 client with 15-minute Social Media Kit formatting and conflict checking."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from gcal_mcp.config import Settings
from gcal_mcp.oauth import refresh_google_token
from gcal_mcp.vault import CalendarCredential, CalendarVault

GCAL_API_BASE = "https://www.googleapis.com/calendar/v3"

# Google Calendar official event colorIds (1..11) — nice distinct palette for multi-channel creators
CHANNEL_COLOR_PALETTE: List[str] = ["9", "6", "2", "3", "7", "10", "5", "4", "1", "11", "8"]

DEFAULT_CHECKLIST: List[str] = [
    "Upload video/media & verify processing quality",
    "Paste title, hook, caption/description & hashtags",
    "Verify thumbnail / cover frame",
    "Publish & pin first engagement comment",
]


class CalendarAPIError(RuntimeError):
    """Raised when Google Calendar API returns an error or credentials are missing."""


def color_for_channel(channel: str, explicit_color_id: Optional[str] = None) -> str:
    """Deterministically map any channel name to a distinct Google Calendar colorId (1..11)."""
    if explicit_color_id and str(explicit_color_id).strip() in {str(i) for i in range(1, 12)}:
        return str(explicit_color_id).strip()
    digest = hashlib.sha256(channel.strip().lower().encode("utf-8")).digest()
    return CHANNEL_COLOR_PALETTE[digest[0] % len(CHANNEL_COLOR_PALETTE)]


def _get_tz(tz_name: str) -> Any:
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone.utc


def parse_start_datetime(start_iso: str, tz_name: str) -> datetime:
    """Parse an ISO-8601 datetime string (with or without offset) into an aware datetime."""
    cleaned = start_iso.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_get_tz(tz_name))
    return dt


def format_social_media_kit(
    *,
    channel: str,
    platforms: List[str],
    title: str,
    content_format: str = "Short",
    hook: Optional[str] = None,
    caption: Optional[str] = None,
    hashtags: Optional[List[str]] = None,
    asset_path: Optional[str] = None,
    thumbnail_path: Optional[str] = None,
    pinned_comment: Optional[str] = None,
    notes: Optional[str] = None,
    checklist: Optional[List[str]] = None,
) -> str:
    """Format a copy-paste-ready Social Media Kit for a 15-minute publishing calendar event."""
    lines: List[str] = [
        "=== SOCIAL MEDIA KIT ===",
        f"Channel:     {channel}",
        f"Platform(s): {', '.join(platforms) if platforms else 'Unspecified'}",
        f"Format:      {content_format}",
    ]
    if hook:
        lines.append(f"Hook (0-3s): {hook}")

    lines.extend(["", "--- TITLE ---", title])

    if caption:
        lines.extend(["", "--- CAPTION / DESCRIPTION ---", caption.strip()])

    if hashtags:
        normalized = [h if h.startswith("#") else f"#{h}" for h in hashtags if h.strip()]
        if normalized:
            lines.extend(["", "--- HASHTAGS / TAGS ---", " ".join(normalized)])

    if asset_path or thumbnail_path:
        lines.append("")
        lines.append("--- ASSETS / LOCAL FILES ---")
        if asset_path:
            lines.append(f"Media:     {asset_path}")
        if thumbnail_path:
            lines.append(f"Thumbnail: {thumbnail_path}")

    if pinned_comment:
        lines.extend(["", "--- PINNED COMMENT ---", pinned_comment.strip()])

    if notes:
        lines.extend(["", "--- NOTES ---", notes.strip()])

    items = checklist if checklist is not None else DEFAULT_CHECKLIST
    if items:
        lines.append("")
        lines.append("--- PRE-PUBLISH CHECKLIST ---")
        for item in items:
            prefix = "" if item.lstrip().startswith("[") else "[ ] "
            lines.append(f"{prefix}{item}")

    return "\n".join(lines)


class GoogleCalendarClient:
    """Handles authenticated Google Calendar v3 calls with automatic OAuth token refresh."""

    def __init__(
        self,
        settings: Settings,
        vault: CalendarVault,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.settings = settings
        self.vault = vault
        self._external_client = http_client

    async def _ensure_credential(self) -> CalendarCredential:
        cred = self.vault.get_credential()
        if not cred:
            raise CalendarAPIError(
                "Google Calendar is not connected yet. Run `gcal-mcp auth` in your terminal and "
                f"complete OAuth at {self.settings.base_url}/onboard."
            )
        if cred.is_expired and cred.refresh_token and self.settings.google_configured:
            refreshed = await refresh_google_token(
                self.settings,
                cred.refresh_token,
                client=self._external_client,
            )
            self.vault.update_tokens(
                access_token=refreshed["access_token"],
                expires_at=refreshed["expires_at"],
                refresh_token=refreshed.get("refresh_token"),
            )
            updated = self.vault.get_credential()
            if updated:
                return updated
        return cred

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        cred = await self._ensure_credential()
        owns = self._external_client is None
        http = self._external_client or httpx.AsyncClient(timeout=25.0)
        try:
            resp = await http.request(
                method,
                f"{GCAL_API_BASE}/{path.lstrip('/')}",
                params=params,
                json=json_body,
                headers={"Authorization": f"Bearer {cred.access_token}"},
            )
            if resp.status_code == 204:
                return {"deleted": True}
            if resp.status_code >= 400:
                raise CalendarAPIError(
                    f"Google Calendar API error ({resp.status_code}) on {method} {path}: {resp.text}"
                )
            return resp.json()
        finally:
            if owns:
                await http.aclose()

    def get_status(self) -> Dict[str, Any]:
        cred = self.vault.get_credential()
        return {
            "connected": cred is not None,
            "account": cred.public_summary() if cred else None,
            "default_calendar_id": self.settings.default_calendar_id,
            "timezone": self.settings.timezone,
            "default_slot_minutes": self.settings.default_slot_minutes,
            "google_oauth_configured": self.settings.google_configured,
            "onboard_url": f"{self.settings.base_url}/onboard",
        }

    async def list_calendars(self) -> Dict[str, Any]:
        data = await self._request("GET", "/users/me/calendarList")
        calendars = [
            {
                "id": item.get("id"),
                "summary": item.get("summary"),
                "primary": bool(item.get("primary", False)),
                "time_zone": item.get("timeZone"),
                "access_role": item.get("accessRole"),
            }
            for item in data.get("items", [])
        ]
        return {"count": len(calendars), "calendars": calendars}

    async def list_schedule(
        self,
        *,
        calendar_id: Optional[str] = None,
        days_ahead: int = 14,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        channel: Optional[str] = None,
        max_results: int = 50,
    ) -> Dict[str, Any]:
        cal = calendar_id or self.settings.default_calendar_id
        now = datetime.now(_get_tz(self.settings.timezone))
        t_min = parse_start_datetime(start_time, self.settings.timezone) if start_time else now
        t_max = (
            parse_start_datetime(end_time, self.settings.timezone)
            if end_time
            else t_min + timedelta(days=days_ahead)
        )

        params: Dict[str, Any] = {
            "timeMin": t_min.isoformat(),
            "timeMax": t_max.isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": min(max_results, 100),
        }
        if channel:
            params["privateExtendedProperty"] = f"channel={channel.strip().lower()}"

        data = await self._request(
            "GET",
            f"/calendars/{quote(cal, safe='')}/events",
            params=params,
        )
        events = [self._normalize_event(ev) for ev in data.get("items", [])]
        return {
            "calendar_id": cal,
            "time_min": t_min.isoformat(),
            "time_max": t_max.isoformat(),
            "channel_filter": channel,
            "count": len(events),
            "events": events,
        }

    async def find_free_slots(
        self,
        *,
        date_str: str,
        window_start_hour: int = 9,
        window_end_hour: int = 21,
        duration_minutes: Optional[int] = None,
        calendar_id: Optional[str] = None,
        tz_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Find conflict-free 15-minute (or custom duration) slots on a specific YYYY-MM-DD date."""
        tz_str = tz_name or self.settings.timezone
        tz = _get_tz(tz_str)
        dur = int(duration_minutes or self.settings.default_slot_minutes)
        day_start = datetime.fromisoformat(f"{date_str}T{window_start_hour:02d}:00:00").replace(tzinfo=tz)
        day_end = datetime.fromisoformat(f"{date_str}T{window_end_hour:02d}:00:00").replace(tzinfo=tz)

        cal = calendar_id or self.settings.default_calendar_id
        data = await self._request(
            "GET",
            f"/calendars/{quote(cal, safe='')}/events",
            params={
                "timeMin": day_start.isoformat(),
                "timeMax": day_end.isoformat(),
                "singleEvents": "true",
                "orderBy": "startTime",
            },
        )
        busy: List[tuple[datetime, datetime]] = []
        for ev in data.get("items", []):
            s_raw = ev.get("start", {}).get("dateTime")
            e_raw = ev.get("end", {}).get("dateTime")
            if s_raw and e_raw:
                busy.append((parse_start_datetime(s_raw, tz_str), parse_start_datetime(e_raw, tz_str)))

        free_slots: List[Dict[str, str]] = []
        cursor = day_start
        step = timedelta(minutes=dur)
        while cursor + step <= day_end:
            slot_end = cursor + step
            overlaps = any(cursor < b_end and slot_end > b_start for b_start, b_end in busy)
            if not overlaps:
                free_slots.append({"start": cursor.isoformat(), "end": slot_end.isoformat()})
            cursor = slot_end

        return {
            "calendar_id": cal,
            "date": date_str,
            "timezone": tz_str,
            "slot_minutes": dur,
            "busy_count": len(busy),
            "free_slots": free_slots,
        }

    async def create_event(
        self,
        *,
        summary: str,
        start_time: str,
        end_time: Optional[str] = None,
        duration_minutes: Optional[int] = None,
        description: Optional[str] = None,
        location: Optional[str] = None,
        attendees: Optional[List[str]] = None,
        reminder_minutes: int = 10,
        color_id: Optional[str] = None,
        calendar_id: Optional[str] = None,
        tz_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create any general Google Calendar event (meetings, reminders, tasks, or custom blocks)."""
        tz_str = tz_name or self.settings.timezone
        start_dt = parse_start_datetime(start_time, tz_str)
        if end_time:
            end_dt = parse_start_datetime(end_time, tz_str)
        else:
            dur = int(duration_minutes or 30)
            end_dt = start_dt + timedelta(minutes=dur)
        if end_dt <= start_dt:
            raise ValueError("end_time must be after start_time.")

        cal = calendar_id or self.settings.default_calendar_id
        existing = await self._request(
            "GET",
            f"/calendars/{quote(cal, safe='')}/events",
            params={
                "timeMin": start_dt.isoformat(),
                "timeMax": end_dt.isoformat(),
                "singleEvents": "true",
            },
        )
        conflicts = [
            {"id": e.get("id"), "summary": e.get("summary"), "start": e.get("start", {}).get("dateTime")}
            for e in existing.get("items", [])
        ]

        body: Dict[str, Any] = {
            "summary": summary,
            "start": {"dateTime": start_dt.isoformat(), "timeZone": tz_str},
            "end": {"dateTime": end_dt.isoformat(), "timeZone": tz_str},
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": max(0, int(reminder_minutes))}],
            },
        }
        if description:
            body["description"] = description
        if location:
            body["location"] = location
        if attendees:
            body["attendees"] = [{"email": email.strip()} for email in attendees if email.strip()]
        if color_id and str(color_id).strip() in {str(i) for i in range(1, 12)}:
            body["colorId"] = str(color_id).strip()

        created = await self._request(
            "POST",
            f"/calendars/{quote(cal, safe='')}/events",
            json_body=body,
        )
        result = self._normalize_event(created)
        result["overlap_warnings"] = conflicts
        return result

    async def schedule_content_slot(
        self,
        *,
        channel: str,
        title: str,
        start_time: str,
        platforms: Optional[List[str]] = None,
        content_format: str = "Short",
        duration_minutes: Optional[int] = None,
        hook: Optional[str] = None,
        caption: Optional[str] = None,
        hashtags: Optional[List[str]] = None,
        asset_path: Optional[str] = None,
        thumbnail_path: Optional[str] = None,
        pinned_comment: Optional[str] = None,
        notes: Optional[str] = None,
        checklist: Optional[List[str]] = None,
        reminder_minutes: int = 10,
        color_id: Optional[str] = None,
        calendar_id: Optional[str] = None,
        tz_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a 15-minute color-coded publishing placeholder packed with a Social Media Kit."""
        tz_str = tz_name or self.settings.timezone
        dur = int(duration_minutes or self.settings.default_slot_minutes)
        start_dt = parse_start_datetime(start_time, tz_str)
        end_dt = start_dt + timedelta(minutes=dur)
        plat_list = platforms or ["YouTube"]
        cal = calendar_id or self.settings.default_calendar_id

        # Check for overlapping slots on the same calendar so the user gets an immediate warning
        existing = await self._request(
            "GET",
            f"/calendars/{quote(cal, safe='')}/events",
            params={
                "timeMin": start_dt.isoformat(),
                "timeMax": end_dt.isoformat(),
                "singleEvents": "true",
            },
        )
        conflicts = [
            {"id": e.get("id"), "summary": e.get("summary"), "start": e.get("start", {}).get("dateTime")}
            for e in existing.get("items", [])
        ]

        plat_tag = " + ".join(plat_list)
        summary = f"[{channel} | {plat_tag}] {title}"
        description = format_social_media_kit(
            channel=channel,
            platforms=plat_list,
            title=title,
            content_format=content_format,
            hook=hook,
            caption=caption,
            hashtags=hashtags,
            asset_path=asset_path,
            thumbnail_path=thumbnail_path,
            pinned_comment=pinned_comment,
            notes=notes,
            checklist=checklist,
        )

        body: Dict[str, Any] = {
            "summary": summary,
            "description": description,
            "start": {"dateTime": start_dt.isoformat(), "timeZone": tz_str},
            "end": {"dateTime": end_dt.isoformat(), "timeZone": tz_str},
            "colorId": color_for_channel(channel, explicit_color_id=color_id),
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": max(0, int(reminder_minutes))}],
            },
            "extendedProperties": {
                "private": {
                    "managed_by": "google-calendar-mcp",
                    "channel": channel.strip().lower(),
                    "channel_display": channel.strip(),
                    "platforms": ",".join(plat_list),
                    "format": content_format,
                }
            },
        }

        created = await self._request(
            "POST",
            f"/calendars/{quote(cal, safe='')}/events",
            json_body=body,
        )
        result = self._normalize_event(created)
        result["overlap_warnings"] = conflicts
        return result

    async def update_or_reschedule_slot(
        self,
        *,
        event_id: str,
        calendar_id: Optional[str] = None,
        start_time: Optional[str] = None,
        duration_minutes: Optional[int] = None,
        title: Optional[str] = None,
        channel: Optional[str] = None,
        platforms: Optional[List[str]] = None,
        content_format: Optional[str] = None,
        hook: Optional[str] = None,
        caption: Optional[str] = None,
        hashtags: Optional[List[str]] = None,
        asset_path: Optional[str] = None,
        thumbnail_path: Optional[str] = None,
        pinned_comment: Optional[str] = None,
        notes: Optional[str] = None,
        tz_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reschedule an existing slot and/or update its title or Social Media Kit description."""
        cal = calendar_id or self.settings.default_calendar_id
        tz_str = tz_name or self.settings.timezone
        patch: Dict[str, Any] = {}

        if start_time:
            dur = int(duration_minutes or self.settings.default_slot_minutes)
            start_dt = parse_start_datetime(start_time, tz_str)
            end_dt = start_dt + timedelta(minutes=dur)
            patch["start"] = {"dateTime": start_dt.isoformat(), "timeZone": tz_str}
            patch["end"] = {"dateTime": end_dt.isoformat(), "timeZone": tz_str}

        if title and channel:
            plat_tag = " + ".join(platforms or ["YouTube"])
            patch["summary"] = f"[{channel} | {plat_tag}] {title}"
        elif title:
            patch["summary"] = title

        kit_fields_provided = any(
            v is not None for v in (hook, caption, hashtags, asset_path, thumbnail_path, pinned_comment, notes)
        )
        if kit_fields_provided:
            patch["description"] = format_social_media_kit(
                channel=channel or "Channel",
                platforms=platforms or ["YouTube"],
                title=title or "Updated Post",
                content_format=content_format or "Short",
                hook=hook,
                caption=caption,
                hashtags=hashtags,
                asset_path=asset_path,
                thumbnail_path=thumbnail_path,
                pinned_comment=pinned_comment,
                notes=notes,
            )

        updated = await self._request(
            "PATCH",
            f"/calendars/{quote(cal, safe='')}/events/{quote(event_id, safe='')}",
            json_body=patch,
        )
        return self._normalize_event(updated)

    async def delete_slot(
        self,
        *,
        event_id: str,
        calendar_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        cal = calendar_id or self.settings.default_calendar_id
        await self._request(
            "DELETE",
            f"/calendars/{quote(cal, safe='')}/events/{quote(event_id, safe='')}",
        )
        return {"deleted": True, "calendar_id": cal, "event_id": event_id}

    @staticmethod
    def _normalize_event(ev: Dict[str, Any]) -> Dict[str, Any]:
        ext = (ev.get("extendedProperties") or {}).get("private") or {}
        return {
            "event_id": ev.get("id"),
            "summary": ev.get("summary"),
            "start": (ev.get("start") or {}).get("dateTime") or (ev.get("start") or {}).get("date"),
            "end": (ev.get("end") or {}).get("dateTime") or (ev.get("end") or {}).get("date"),
            "color_id": ev.get("colorId"),
            "channel": ext.get("channel_display") or ext.get("channel"),
            "platforms": ext.get("platforms"),
            "format": ext.get("format"),
            "html_link": ev.get("htmlLink"),
            "description": ev.get("description"),
        }
