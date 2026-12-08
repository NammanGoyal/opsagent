"""SQLite incidents database: schema and deterministic seed data."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE services (
    name  TEXT PRIMARY KEY,
    team  TEXT NOT NULL,
    tier  INTEGER NOT NULL CHECK (tier IN (1, 2, 3))
);
CREATE TABLE incidents (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    service     TEXT NOT NULL REFERENCES services(name),
    severity    TEXT NOT NULL CHECK (severity IN ('SEV1', 'SEV2', 'SEV3')),
    status      TEXT NOT NULL CHECK (status IN ('open', 'mitigated', 'resolved')),
    started_at  TEXT NOT NULL,  -- ISO-8601 UTC
    resolved_at TEXT,           -- NULL while open/mitigated
    root_cause  TEXT
);
CREATE INDEX idx_incidents_service ON incidents(service);
CREATE INDEX idx_incidents_status ON incidents(status);
"""

SERVICES = [
    ("payments", "payments-team", 1),
    ("auth", "identity-team", 1),
    ("checkout", "commerce-team", 1),
    ("search", "discovery-team", 2),
    ("notifications", "messaging-team", 3),
]

# (id, title, service, severity, status, started_at, resolved_at, root_cause)
INCIDENTS = [
    (1, "Card authorization failures", "payments", "SEV1", "resolved",
     "2026-11-02T09:10:00Z", "2026-11-02T10:25:00Z", "database connection pool exhausted"),
    (2, "Login latency spike", "auth", "SEV2", "resolved",
     "2026-11-03T14:00:00Z", "2026-11-03T14:40:00Z", "token cache eviction storm"),
    (3, "Cart service 5xx after deploy", "checkout", "SEV2", "resolved",
     "2026-11-05T08:30:00Z", "2026-11-05T09:45:00Z", "bad deploy v2.14.0"),
    (4, "Stale search results", "search", "SEV3", "resolved",
     "2026-11-06T11:00:00Z", "2026-11-06T13:00:00Z", "indexer lag"),
    (5, "Delayed push notifications", "notifications", "SEV3", "resolved",
     "2026-11-08T16:00:00Z", "2026-11-08T16:30:00Z", "queue consumer crash loop"),
    (6, "Refund job timeouts", "payments", "SEV2", "resolved",
     "2026-11-10T02:15:00Z", "2026-11-10T03:05:00Z", "slow query on refunds table"),
    (7, "Expired TLS certificate on auth gateway", "auth", "SEV1", "resolved",
     "2026-11-12T19:00:00Z", "2026-11-12T20:30:00Z", "TLS certificate expired"),
    (8, "Promo code validation errors", "checkout", "SEV3", "resolved",
     "2026-11-14T10:00:00Z", "2026-11-14T10:20:00Z", "config typo"),
    (9, "Intermittent payment gateway timeouts", "payments", "SEV2", "mitigated",
     "2026-11-18T07:45:00Z", None, "upstream provider latency"),
    (10, "Search API high latency", "search", "SEV2", "resolved",
     "2026-11-20T13:30:00Z", "2026-11-20T14:15:00Z", "missing index after migration"),
    (11, "Email bounce spike", "notifications", "SEV2", "resolved",
     "2026-11-21T22:00:00Z", "2026-11-21T23:10:00Z", "DNS misconfiguration"),
    (12, "Checkout outage during sale", "checkout", "SEV1", "resolved",
     "2026-11-24T12:00:00Z", "2026-11-24T13:20:00Z", "database connection pool exhausted"),
    (13, "Elevated token refresh errors", "auth", "SEV3", "open",
     "2026-11-27T09:00:00Z", None, None),
    (14, "Payment API 5xx errors", "payments", "SEV1", "open",
     "2026-11-29T18:20:00Z", None, "database connection pool exhausted"),
    (15, "Autocomplete returns empty results", "search", "SEV3", "open",
     "2026-11-30T08:00:00Z", None, None),
    (16, "Disk full on checkout worker nodes", "checkout", "SEV2", "open",
     "2026-12-01T15:30:00Z", None, "log volume growth filled the disk"),
    (17, "SMS provider rate limiting", "notifications", "SEV3", "resolved",
     "2026-12-02T10:00:00Z", "2026-12-02T10:15:00Z", "third-party rate limit exceeded"),
    (18, "Webhook retries piling up", "payments", "SEV3", "resolved",
     "2026-12-03T06:00:00Z", "2026-12-03T06:40:00Z", "consumer lag"),
]


def ensure_db(path: Path, *, reset: bool = False) -> Path:
    """Create and seed the database at `path` if it does not exist (or if `reset`)."""
    path = Path(path)
    if path.exists() and not reset:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    try:
        with conn:
            conn.executescript(SCHEMA)
            conn.executemany("INSERT INTO services VALUES (?, ?, ?)", SERVICES)
            conn.executemany("INSERT INTO incidents VALUES (?, ?, ?, ?, ?, ?, ?, ?)", INCIDENTS)
    finally:
        conn.close()
    return path
