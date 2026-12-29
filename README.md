# Google Calendar MCP — Free Self-Hosted Google Calendar MCP Server for Claude, Antigravity, Cursor & AI Agents

[![CI](https://github.com/Akshay210891/google-calendar-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/Akshay210891/google-calendar-mcp/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)
[![MCP Compatible](https://img.shields.io/badge/MCP-Stdio%20(Zero%20Ports)-purple.svg)](https://modelcontextprotocol.io/)

**Let Claude Desktop, Claude Code, Google Antigravity, Cursor, Windsurf, or any MCP AI agent add, view, reschedule, and delete events on your Google Calendar — 100% free, open-source, encrypted locally on your machine, with zero third-party cloud servers.**

Use it for **any calendar workflow** (booking meetings with attendees, setting reminders, finding free slots, rescheduling appointments) **plus built-in creator superpowers** to schedule color-coded 15-minute social media publishing placeholders packed with a ready-to-paste **Social Media Kit** (title, hook, caption, hashtags, local media paths, pinned comment, and checklist).

> **Pairs seamlessly with [`social-analytics-mcp`](https://github.com/Akshay210891/social-analytics-mcp):** Keep your YouTube/Instagram/Facebook analytics strictly read-only in `social-analytics-mcp`, and let `google-calendar-mcp` turn your AI agent's weekly growth plan directly into live 15-minute calendar slots!

---

## Architecture & Security

```mermaid
flowchart LR
    P1["Project 1\n(Channel A)"] --> MCP["google-calendar-mcp\nLocal Stdio (0 open ports)"]
    P2["Project 2\n(Channel B)"] --> MCP
    P3["Project 3\n(Channel C)"] --> MCP
    MCP <--> Vault[("Encrypted Local Vault\nSQLite + Fernet AES\n(chmod 600)")]
    MCP -- "Google Calendar API v3\nAuto-Refreshed OAuth Token" --> GCal["Your Google Calendar\nColor-Coded 15-min Slots\n+ Social Media Kits"]
```

- **100% local token custody**: Google OAuth tokens are encrypted at rest with Fernet AES in `./data/vault.db` (`0600`) using an auto-generated local key (`./data/.vault.key`, `0600`).
- **Zero open ports at runtime**: Uses MCP **Stdio** transport — your AI client auto-spawns it silently when needed. You only run `gcal-mcp auth` once for ~30 seconds during initial OAuth setup.
- **Automatic channel color-coding**: Every channel name deterministically gets its own Google Calendar color (`colorId` 1–11), making multi-channel schedules scannable at a glance.
- **Cross-channel conflict detection**: Automatically checks for overlapping events before/when booking so multiple project workspaces never double-book the same 15-minute publishing window.

---

## Example Social Media Kit Created Inside Each 15-Minute Event

```text
Title: [Channel Name | YouTube + Facebook] The Turning Point Nobody Talks About
Duration: 15 minutes (10-min popup reminder)

=== SOCIAL MEDIA KIT ===
Channel:     Channel Name
Platform(s): YouTube, Facebook
Format:      Short
Hook (0-3s): Most people miss the 3-minute decision that flipped everything...

--- TITLE ---
The Turning Point Nobody Talks About

--- CAPTION / DESCRIPTION ---
Full copy ready to paste when your 10-minute reminder pops up.

--- HASHTAGS / TAGS ---
#shorts #history #storytelling

--- ASSETS / LOCAL FILES ---
Media:     Export/ep19_final.mp4
Thumbnail: Export/ep19_thumb.png

--- PINNED COMMENT ---
Which turning point should we cover next?

--- PRE-PUBLISH CHECKLIST ---
[ ] Upload video/media & verify processing quality
[ ] Paste title, hook, caption/description & hashtags
[ ] Verify thumbnail / cover frame
[ ] Publish & pin first engagement comment
```

---

## 1. Installation

```bash
git clone https://github.com/Akshay210891/google-calendar-mcp.git
cd google-calendar-mcp

python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip setuptools wheel
pip install -e ".[dev]"

cp .env.example .env
```

---

## 2. Google Cloud Setup (2 Minutes — Reuse Your Existing GCP Project!)

If you already set up a Google Cloud project for `social-analytics-mcp`, you can reuse the **exact same project and OAuth Client ID/Secret**:

1. Open [Google Cloud Console → APIs & Services → Library](https://console.cloud.google.com/apis/library) → search **Google Calendar API** → click **Enable**.
2. Open **Google Auth Platform → Clients** → edit your existing Web OAuth client → under **Authorized redirect URIs**, click **+ Add URI** and add:
   ```
   http://127.0.0.1:8766/callback/google
   ```
   → click **Save**.
3. Ensure your Gmail address is listed under **Google Auth Platform → Audience → Test users** (stays in Testing mode permanently — zero Google app verification required!).
4. Paste `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, and your IANA timezone (e.g., `Europe/Dublin`, `America/New_York`, `Asia/Kolkata`) into `.env`:
   ```env
   GOOGLE_CLIENT_ID=your-client-id.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=your-client-secret
   GCAL_TIMEZONE=Europe/Dublin
   GCAL_DEFAULT_SLOT_MINUTES=15
   ```

---

## 3. Connect Your Google Calendar (One-Time, ~30 Seconds)

```bash
gcal-mcp auth
```

1. Open **http://127.0.0.1:8766/onboard** in your browser.
2. Click **Connect Google Calendar (OAuth 2.0)** and allow access on Google's screen.
3. Once your email shows **Active**, press **`Ctrl + C`** in Terminal — you never need to run `gcal-mcp auth` again!

---

## 4. Connect to Your AI Agent

### Google Antigravity (One-Command Auto-Install)
```bash
# Registers google-calendar globally in ~/.gemini/config/mcp_config.json (preserves existing servers)
gcal-mcp mcp-config --install-antigravity

# Optional: Install the global content-calendar skill across all your projects
gcal-mcp install-skill
```
Refresh MCP servers (**`...` → MCP Servers → Refresh**) or open a new chat in any project!

### Claude Desktop
Add to `~/Library/Application Support/Claude/claude_desktop_config.json`:
```json
{
  "mcpServers": {
    "google-calendar": {
      "command": "/path/to/google-calendar-mcp/.venv/bin/gcal-mcp",
      "args": ["stdio"],
      "env": {
        "GCAL_MCP_DATA_DIR": "/path/to/google-calendar-mcp/data",
        "GCAL_TIMEZONE": "Europe/Dublin"
      }
    }
  }
}
```

### Claude Code CLI
```bash
claude mcp add google-calendar -- /path/to/google-calendar-mcp/.venv/bin/gcal-mcp stdio
```

---

## 5. Available MCP Tools

| Tool | Description |
| :--- | :--- |
| `gcal_status` | Connection health, connected email, default calendar, timezone, and slot duration |
| `gcal_list_calendars` | Lists all calendars in your Google account |
| `gcal_list_schedule` | Lists upcoming scheduled slots (filterable by `channel` or date range) |
| `gcal_find_free_slots` | Finds conflict-free 15-minute (or custom length) slots on a given `YYYY-MM-DD` date |
| `gcal_create_event` | Adds any general Google Calendar event (meetings, reminders, tasks, attendees, location) with overlap detection |
| `gcal_schedule_content_slot` | Books a color-coded 15-minute creator publishing placeholder with a full Social Media Kit + overlap check |
| `gcal_update_or_reschedule_slot` | Reschedules a slot or updates its Social Media Kit |
| `gcal_delete_slot` | Deletes a scheduled slot by `event_id` |

---

## 6. Running Tests

```bash
pytest -v
```

---

## License

[MIT](./LICENSE) — see [CONTRIBUTING.md](./CONTRIBUTING.md).
