"""Log search tool over plain-text service logs (one file per service)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from opsagent.tools.base import ToolError

LEVELS = ["DEBUG", "INFO", "WARN", "ERROR"]

DESCRIPTION = (
    "Search service logs. Case-insensitive substring match on the log message, optionally filtered by "
    "service and level. Returns the total match count and the newest matches first."
)

PARAMETERS = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "Text to find, e.g. 'timeout'. Empty string matches all lines."},
        "service": {"type": "string", "description": "Service name, e.g. 'payments'. Omit to search all."},
        "level": {"type": "string", "enum": LEVELS, "description": "Only lines with this level."},
        "limit": {"type": "integer", "description": "Max lines to return (1-50, default 10)."},
    },
    "required": ["query"],
}


def _parse(line: str) -> dict[str, str] | None:
    # Format: <timestamp> <LEVEL> <service> req=<id> <message...>
    parts = line.rstrip("\n").split(" ", 4)
    if len(parts) < 5 or not parts[3].startswith("req="):
        return None
    ts, level, service, req, message = parts
    return {"timestamp": ts, "level": level, "service": service, "request_id": req[4:], "message": message}


def search_logs(
    log_dir: Path, query: str, service: str | None = None, level: str | None = None, limit: int | None = None
) -> dict[str, Any]:
    limit = 10 if limit is None else limit
    if not 1 <= limit <= 50:
        raise ToolError("limit must be between 1 and 50")
    available = sorted(p.stem for p in Path(log_dir).glob("*.log"))
    if service is not None and service not in available:
        raise ToolError(f"unknown service '{service}'; available: {', '.join(available)}")
    files = [Path(log_dir) / f"{service}.log"] if service else [Path(log_dir) / f"{s}.log" for s in available]
    needle = query.lower()
    matches = []
    for path in files:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                entry = _parse(line)
                if entry is None:
                    continue
                if level and entry["level"] != level:
                    continue
                if needle in entry["message"].lower():
                    matches.append(entry)
    matches.sort(key=lambda e: e["timestamp"], reverse=True)
    return {"total": len(matches), "matches": matches[:limit]}
