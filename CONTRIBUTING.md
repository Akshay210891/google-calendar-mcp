# Contributing to Google Calendar MCP

Contributions are welcome! This project is **100% local-first, encrypted at rest, and free**.

## Development Setup

```bash
git clone https://github.com/Akshay210891/google-calendar-mcp.git
cd google-calendar-mcp
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip setuptools wheel
pip install -e ".[dev]"
pytest -v
```

## Guidelines

- Never log OAuth tokens or secrets.
- Maintain Python 3.9+ compatibility (`from __future__ import annotations`).
- Include mocked `pytest` + `respx` tests for all new tools or API changes.
