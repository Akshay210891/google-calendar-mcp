"""Command-line interface for Google Calendar MCP (`gcal-mcp`)."""

from __future__ import annotations

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path
from typing import Any, Dict

import uvicorn

from gcal_mcp.calendar_client import GoogleCalendarClient
from gcal_mcp.config import load_settings
from gcal_mcp.mcp_server import run_stdio_server
from gcal_mcp.onboard import create_onboard_app
from gcal_mcp.vault import CalendarVault


def _build_stdio_entry(data_dir: Path, timezone: str, default_calendar_id: str) -> Dict[str, Any]:
    exe = str(Path(sys.argv[0]).resolve())
    if not exe.endswith("gcal-mcp"):
        exe = str(Path(sys.executable).resolve().parent / "gcal-mcp")
    return {
        "command": exe,
        "args": ["stdio"],
        "env": {
            "GCAL_MCP_DATA_DIR": str(data_dir),
            "GCAL_TIMEZONE": timezone,
            "GCAL_DEFAULT_CALENDAR_ID": default_calendar_id,
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="gcal-mcp",
        description="Local-first Google Calendar MCP server for scheduling 15-minute creator publishing slots.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_auth = sub.add_parser("auth", help="Start one-time local OAuth onboarding UI at http://127.0.0.1:8766/onboard.")
    p_auth.add_argument("--host", default=None, help="Bind host (defaults strictly to 127.0.0.1).")
    p_auth.add_argument("--port", type=int, default=None, help="Bind port (defaults to 8766).")

    sub.add_parser("stdio", help="Run zero-port Stdio MCP server (used automatically by Antigravity/Claude).")
    sub.add_parser("status", help="Show local vault connection status and settings.")

    p_cfg = sub.add_parser("mcp-config", help="Print or merge google-calendar into ~/.gemini/config/mcp_config.json.")
    p_cfg.add_argument("--install-antigravity", action="store_true", help="Safely merge into ~/.gemini/config/mcp_config.json.")
    p_cfg.add_argument("--config-path", default=None, help="Optional custom mcp_config.json path.")

    p_skill = sub.add_parser("install-skill", help="Install the global content-calendar Antigravity skill.")
    p_skill.add_argument("--dest", default=None, help="Optional custom destination directory.")

    args = parser.parse_args(argv)
    settings = load_settings()

    if args.command == "stdio":
        asyncio.run(run_stdio_server(settings))
        return 0

    if args.command == "status":
        vault = CalendarVault(db_path=settings.db_path, vault_key=settings.vault_key)
        client = GoogleCalendarClient(settings=settings, vault=vault)
        print(json.dumps(client.get_status(), indent=2))
        return 0

    if args.command == "mcp-config":
        entry = {
            "google-calendar": _build_stdio_entry(
                data_dir=settings.data_dir,
                timezone=settings.timezone,
                default_calendar_id=settings.default_calendar_id,
            )
        }
        if args.install_antigravity:
            cfg_path = (
                Path(args.config_path).expanduser().resolve()
                if args.config_path
                else Path("~/.gemini/config/mcp_config.json").expanduser()
            )
            cfg_path.parent.mkdir(parents=True, exist_ok=True)
            existing: Dict[str, Any] = {}
            if cfg_path.exists():
                raw = cfg_path.read_text(encoding="utf-8").strip()
                if raw:
                    existing = json.loads(raw)
            existing.setdefault("mcpServers", {})
            existing["mcpServers"].update(entry)
            cfg_path.write_text(json.dumps(existing, indent=2) + "\n", encoding="utf-8")
            print(f"Updated {cfg_path} with MCP server: google-calendar")
            return 0
        print(json.dumps({"mcpServers": entry}, indent=2))
        return 0

    if args.command == "install-skill":
        project_root = Path(__file__).resolve().parents[2]
        src_skill = project_root / "skills" / "content-calendar"
        if not src_skill.is_dir():
            print(f"Skill directory not found: {src_skill}", file=sys.stderr)
            return 1
        dest_dir = (
            Path(args.dest).expanduser().resolve()
            if args.dest
            else Path("~/.gemini/config/skills/content-calendar").expanduser()
        )
        dest_dir.parent.mkdir(parents=True, exist_ok=True)
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
        shutil.copytree(src_skill, dest_dir)
        print(f"Installed Antigravity skill 'content-calendar' to {dest_dir}")
        return 0

    if args.command == "auth":
        host = args.host or settings.host
        port = args.port or settings.port
        if host not in {"127.0.0.1", "localhost", "::1"}:
            print(f"Refusing to bind onboarding server to non-loopback host '{host}'.", file=sys.stderr)
            return 2
        vault = CalendarVault(db_path=settings.db_path, vault_key=settings.vault_key)
        app = create_onboard_app(settings=settings, vault=vault)
        print(f"Google Calendar MCP Onboarding running at http://{host}:{port}/onboard", flush=True)
        print(f"  Redirect URI: {settings.google_redirect_uri}", flush=True)
        print("  Press Ctrl+C once connected.", flush=True)
        uvicorn.run(app, host=host, port=port, log_level="info")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
