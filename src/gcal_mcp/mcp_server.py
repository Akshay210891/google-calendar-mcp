"""Zero-port Stdio JSON-RPC 2.0 MCP server for Google Calendar content scheduling."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, Dict, List, Optional

from gcal_mcp import __version__
from gcal_mcp.calendar_client import CalendarAPIError, GoogleCalendarClient
from gcal_mcp.config import Settings, load_settings
from gcal_mcp.vault import CalendarVault

SERVER_INFO = {"name": "google-calendar-mcp", "version": __version__}
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")

TOOL_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "gcal_status",
        "description": "Check Google Calendar connection status, connected email, default calendar ID, timezone, and default slot length.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "gcal_list_calendars",
        "description": "List all Google Calendars accessible to the connected Google account.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "gcal_list_schedule",
        "description": (
            "List upcoming scheduled content slots and events on Google Calendar. "
            "Optionally filter by channel name or date range to avoid double-booking across channels."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "calendar_id": {"type": "string", "description": "Calendar ID (defaults to GCAL_DEFAULT_CALENDAR_ID / 'primary')."},
                "days_ahead": {"type": "integer", "minimum": 1, "maximum": 90, "default": 14},
                "start_time": {"type": "string", "description": "Optional ISO-8601 start datetime (e.g. '2026-12-30T00:00:00')."},
                "end_time": {"type": "string", "description": "Optional ISO-8601 end datetime."},
                "channel": {"type": "string", "description": "Optional channel filter (e.g. 'YugDrop', '2:47 AM')."},
                "max_results": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "gcal_find_free_slots",
        "description": "Find conflict-free 15-minute (or custom length) publishing slots on a given YYYY-MM-DD date.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "Target date in YYYY-MM-DD format."},
                "window_start_hour": {"type": "integer", "minimum": 0, "maximum": 23, "default": 9},
                "window_end_hour": {"type": "integer", "minimum": 1, "maximum": 24, "default": 21},
                "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 120, "default": 15},
                "calendar_id": {"type": "string"},
                "timezone": {"type": "string", "description": "Optional IANA timezone (e.g. 'Europe/Dublin')."},
            },
            "required": ["date"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "gcal_create_event",
        "description": (
            "Create any general Google Calendar event (meeting, reminder, task, appointment, or focus block) "
            "with optional description, location, attendees, color, and popup reminder. Checks for overlapping events."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "summary": {"type": "string", "description": "Event title."},
                "start_time": {"type": "string", "description": "ISO-8601 start datetime (e.g. '2026-12-30T15:00:00')."},
                "end_time": {"type": "string", "description": "Optional ISO-8601 end datetime (overrides duration_minutes)."},
                "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 1440, "default": 30},
                "description": {"type": "string", "description": "Optional event notes or agenda."},
                "location": {"type": "string", "description": "Optional location or meeting link."},
                "attendees": {"type": "array", "items": {"type": "string"}, "description": "Optional list of attendee email addresses."},
                "reminder_minutes": {"type": "integer", "minimum": 0, "maximum": 1440, "default": 10},
                "color_id": {"type": "string", "description": "Optional Google Calendar colorId ('1' to '11')."},
                "calendar_id": {"type": "string"},
                "timezone": {"type": "string"},
            },
            "required": ["summary", "start_time"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
    },
    {
        "name": "gcal_schedule_content_slot",
        "description": (
            "Schedule a color-coded 15-minute publishing placeholder on Google Calendar with a complete "
            "Social Media Kit (hook, title, caption, hashtags, local media/thumbnail paths, pinned comment, "
            "and pre-publish checklist) inside the event description."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "description": "Channel or brand name (used for color-coding & filtering)."},
                "title": {"type": "string", "description": "Video, Short, Reel, or Post title."},
                "start_time": {
                    "type": "string",
                    "description": "ISO-8601 start datetime (e.g. '2026-12-30T17:00:00' or '2026-12-30T17:00:00+00:00').",
                },
                "platforms": {
                    "type": "array",
                    "items": {"type": "string"},
                    "default": ["YouTube"],
                    "description": "Target platforms, e.g. ['YouTube', 'Facebook', 'Instagram'].",
                },
                "content_format": {
                    "type": "string",
                    "default": "Short",
                    "description": "Format label, e.g. 'Short', 'Long-form Video', 'Reel', 'Carousel', 'Post'.",
                },
                "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 180, "default": 15},
                "hook": {"type": "string", "description": "Opening 0-3 second hook."},
                "caption": {"type": "string", "description": "Ready-to-paste description or caption copy."},
                "hashtags": {"type": "array", "items": {"type": "string"}, "description": "Hashtags or tags."},
                "asset_path": {"type": "string", "description": "Local path or filename of the exported video/media."},
                "thumbnail_path": {"type": "string", "description": "Local path or filename of the thumbnail image."},
                "pinned_comment": {"type": "string", "description": "Suggested first pinned engagement comment."},
                "notes": {"type": "string", "description": "Optional publishing notes."},
                "checklist": {"type": "array", "items": {"type": "string"}, "description": "Optional custom checklist items."},
                "reminder_minutes": {"type": "integer", "minimum": 0, "maximum": 1440, "default": 10},
                "color_id": {"type": "string", "description": "Optional Google Calendar colorId ('1' to '11')."},
                "calendar_id": {"type": "string"},
                "timezone": {"type": "string"},
            },
            "required": ["channel", "title", "start_time"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False},
    },
    {
        "name": "gcal_update_or_reschedule_slot",
        "description": "Reschedule an existing Google Calendar content slot or update its title and Social Media Kit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "event_id": {"type": "string", "description": "Event ID from gcal_list_schedule or gcal_schedule_content_slot."},
                "calendar_id": {"type": "string"},
                "start_time": {"type": "string", "description": "New ISO-8601 start datetime."},
                "duration_minutes": {"type": "integer", "minimum": 5, "maximum": 180, "default": 15},
                "title": {"type": "string"},
                "channel": {"type": "string"},
                "platforms": {"type": "array", "items": {"type": "string"}},
                "content_format": {"type": "string"},
                "hook": {"type": "string"},
                "caption": {"type": "string"},
                "hashtags": {"type": "array", "items": {"type": "string"}},
                "asset_path": {"type": "string"},
                "thumbnail_path": {"type": "string"},
                "pinned_comment": {"type": "string"},
                "notes": {"type": "string"},
                "timezone": {"type": "string"},
            },
            "required": ["event_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True},
    },
    {
        "name": "gcal_delete_slot",
        "description": "Delete a scheduled content slot from Google Calendar by event_id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "event_id": {"type": "string"},
                "calendar_id": {"type": "string"},
            },
            "required": ["event_id"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": True},
    },
]

PROMPT_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "name": "schedule_weekly_content_slots",
        "description": "Check existing calendar slots across all channels and book conflict-free 15-minute publishing placeholders with full Social Media Kits.",
        "arguments": [
            {"name": "channel", "description": "Channel/brand name to schedule.", "required": True},
        ],
    }
]


class CalendarMCPHandler:
    """Dispatches MCP JSON-RPC 2.0 requests to GoogleCalendarClient."""

    def __init__(self, client: GoogleCalendarClient) -> None:
        self.client = client

    async def handle_message(self, message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid JSON-RPC 2.0 request"}}

        req_id = message.get("id")
        method = message.get("method")
        params = message.get("params") or {}

        if req_id is None:
            return None

        if method == "initialize":
            ver = params.get("protocolVersion")
            negotiated = ver if ver in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": negotiated,
                    "capabilities": {"tools": {"listChanged": False}, "prompts": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                    "instructions": (
                        "Local Google Calendar MCP server for scheduling 15-minute creator publishing slots "
                        "with structured Social Media Kits across multiple channels. Always check `gcal_list_schedule` "
                        "or `gcal_find_free_slots` first to avoid overlapping slots across channels."
                    ),
                },
            }

        if method == "ping":
            return {"jsonrpc": "2.0", "id": req_id, "result": {}}

        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOL_DEFINITIONS}}

        if method == "prompts/list":
            return {"jsonrpc": "2.0", "id": req_id, "result": {"prompts": PROMPT_DEFINITIONS}}

        if method == "prompts/get":
            name = params.get("name")
            args = params.get("arguments") or {}
            if name == "schedule_weekly_content_slots":
                ch = args.get("channel", "My Channel")
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "description": "Schedule 15-minute content publishing slots with Social Media Kits",
                        "messages": [
                            {
                                "role": "user",
                                "content": {
                                    "type": "text",
                                    "text": (
                                        f"Check my upcoming calendar (`gcal_list_schedule`) so we don't overlap with any other channel, "
                                        f"propose optimal 15-minute publishing slots for '{ch}', and once I confirm, book each slot "
                                        "using `gcal_schedule_content_slot` with a complete Social Media Kit (hook, title, caption, hashtags, asset path, and pinned comment)."
                                    ),
                                },
                            }
                        ],
                    },
                }
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown prompt: {name}"}}

        if method == "tools/call":
            tool_name = params.get("name")
            args = params.get("arguments") or {}
            try:
                data = await self._call_tool(tool_name, args)
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps(data, indent=2, default=str)}],
                        "structuredContent": data,
                        "isError": False,
                    },
                }
            except KeyError as exc:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": str(exc)}}
            except (CalendarAPIError, ValueError) as exc:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": json.dumps({"error": str(exc)}, indent=2)}],
                        "isError": True,
                    },
                }

        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}

    async def _call_tool(self, tool_name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        if tool_name == "gcal_status":
            return self.client.get_status()
        if tool_name == "gcal_list_calendars":
            return await self.client.list_calendars()
        if tool_name == "gcal_list_schedule":
            return await self.client.list_schedule(
                calendar_id=args.get("calendar_id"),
                days_ahead=int(args.get("days_ahead", 14)),
                start_time=args.get("start_time"),
                end_time=args.get("end_time"),
                channel=args.get("channel"),
                max_results=int(args.get("max_results", 50)),
            )
        if tool_name == "gcal_find_free_slots":
            return await self.client.find_free_slots(
                date_str=args["date"],
                window_start_hour=int(args.get("window_start_hour", 9)),
                window_end_hour=int(args.get("window_end_hour", 21)),
                duration_minutes=args.get("duration_minutes"),
                calendar_id=args.get("calendar_id"),
                tz_name=args.get("timezone"),
            )
        if tool_name == "gcal_create_event":
            return await self.client.create_event(
                summary=args["summary"],
                start_time=args["start_time"],
                end_time=args.get("end_time"),
                duration_minutes=args.get("duration_minutes"),
                description=args.get("description"),
                location=args.get("location"),
                attendees=args.get("attendees"),
                reminder_minutes=int(args.get("reminder_minutes", 10)),
                color_id=args.get("color_id"),
                calendar_id=args.get("calendar_id"),
                tz_name=args.get("timezone"),
            )
        if tool_name == "gcal_schedule_content_slot":
            return await self.client.schedule_content_slot(
                channel=args["channel"],
                title=args["title"],
                start_time=args["start_time"],
                platforms=args.get("platforms"),
                content_format=args.get("content_format", "Short"),
                duration_minutes=args.get("duration_minutes"),
                hook=args.get("hook"),
                caption=args.get("caption"),
                hashtags=args.get("hashtags"),
                asset_path=args.get("asset_path"),
                thumbnail_path=args.get("thumbnail_path"),
                pinned_comment=args.get("pinned_comment"),
                notes=args.get("notes"),
                checklist=args.get("checklist"),
                reminder_minutes=int(args.get("reminder_minutes", 10)),
                color_id=args.get("color_id"),
                calendar_id=args.get("calendar_id"),
                tz_name=args.get("timezone"),
            )
        if tool_name == "gcal_update_or_reschedule_slot":
            return await self.client.update_or_reschedule_slot(
                event_id=args["event_id"],
                calendar_id=args.get("calendar_id"),
                start_time=args.get("start_time"),
                duration_minutes=args.get("duration_minutes"),
                title=args.get("title"),
                channel=args.get("channel"),
                platforms=args.get("platforms"),
                content_format=args.get("content_format"),
                hook=args.get("hook"),
                caption=args.get("caption"),
                hashtags=args.get("hashtags"),
                asset_path=args.get("asset_path"),
                thumbnail_path=args.get("thumbnail_path"),
                pinned_comment=args.get("pinned_comment"),
                notes=args.get("notes"),
                tz_name=args.get("timezone"),
            )
        if tool_name == "gcal_delete_slot":
            return await self.client.delete_slot(
                event_id=args["event_id"],
                calendar_id=args.get("calendar_id"),
            )
        raise KeyError(f"Unknown tool: {tool_name}")


async def run_stdio_server(settings: Optional[Settings] = None) -> None:
    cfg = settings or load_settings()
    vault = CalendarVault(db_path=cfg.db_path, vault_key=cfg.vault_key)
    client = GoogleCalendarClient(settings=cfg, vault=vault)
    handler = CalendarMCPHandler(client=client)

    print(
        f"[google-calendar-mcp] Stdio ready (tz={cfg.timezone}, db={cfg.db_path})",
        file=sys.stderr,
        flush=True,
    )
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        raw = line.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            sys.stdout.write(json.dumps(err) + "\n")
            sys.stdout.flush()
            continue

        resp = await handler.handle_message(msg)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
