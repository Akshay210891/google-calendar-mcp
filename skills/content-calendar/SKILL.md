---
name: content-calendar
description: >-
  Creator content calendar scheduler powered by the local google-calendar MCP server.
  Use when the user asks to "schedule my video/post", "add to my Google Calendar",
  "create a 15-minute publishing slot", "sync my content schedule", "add social media kit to calendar",
  "reschedule my upload", or "check my upcoming publishing calendar".
---

# Content Calendar & Social Media Kit Scheduler

Schedule conflict-free **15-minute publishing placeholders** packed with ready-to-paste **Social Media Kits** on Google Calendar across all of your social media channels.

## Step 1 — Check Connection & Upcoming Conflicts

1. Call `gcal_status` on the `google-calendar` MCP server.
   - If `connected` is `false`, tell the user to run `gcal-mcp auth` in Terminal and connect at `http://127.0.0.1:8766/onboard`.
2. Call `gcal_list_schedule` (`days_ahead=14`) to inspect **all** upcoming slots across every channel so you never double-book two channels in the same 15-minute window.
3. If the user asks for the best time on a specific day, call `gcal_find_free_slots(date="YYYY-MM-DD", duration_minutes=15)`.
   - If a `social-analytics-*` MCP server is also active in this workspace, check `get_audience_insights` for peak active hours before proposing times!

## Step 2 — Assemble the Complete Social Media Kit

Before calling `gcal_schedule_content_slot`, prepare every field you have from the conversation or workspace files:
- `channel`: Brand / channel name (automatically color-coded in Google Calendar!)
- `platforms`: e.g. `["YouTube", "Facebook"]` or `["YouTube", "Instagram"]`
- `content_format`: e.g. `"Short"`, `"Reel"`, `"Long-form Video"`, `"Carousel"`
- `title`: Final working title
- `hook`: First 0–3 second hook line
- `caption`: Ready-to-paste description / caption
- `hashtags`: Clean list of hashtags
- `asset_path` / `thumbnail_path`: Local export file paths if present in the workspace
- `pinned_comment`: Suggested first engagement comment
- `duration_minutes`: Default **`15`** (unless the user asks for a different duration)

## Step 3 — Confirm & Book (Or Reschedule)

- Present the proposed date, time, channel, and kit summary cleanly (or book directly when the user explicitly gave the exact date/time and asked to add it).
- Call `gcal_schedule_content_slot` (or `gcal_update_or_reschedule_slot` / `gcal_delete_slot`).
- If `overlap_warnings` is non-empty, immediately flag the conflicting event and offer to move the slot using `gcal_update_or_reschedule_slot`.
- Return the clickable `html_link` so the user can view the scheduled event in Google Calendar immediately.
