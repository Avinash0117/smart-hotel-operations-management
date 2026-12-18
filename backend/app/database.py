"""SQLite database initialization and helper accessors for operational state."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import settings


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Thread-safe SQLite wrapper using per-operation connections (WAL mode)."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path or settings.SQLITE_DB_PATH)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS properties (
                    property_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    floors INTEGER NOT NULL DEFAULT 4,
                    total_rooms INTEGER NOT NULL DEFAULT 20,
                    notes TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS simulation_kv (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS processed_events (
                    event_id TEXT PRIMARY KEY,
                    type TEXT NOT NULL,
                    occurred_at TEXT,
                    data_json TEXT NOT NULL,
                    processed_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS replied_messages (
                    message_id TEXT PRIMARY KEY,
                    booking_id TEXT,
                    guest_text TEXT,
                    reply_text TEXT NOT NULL,
                    topics_json TEXT NOT NULL,
                    escalate INTEGER NOT NULL,
                    hotel_time TEXT,
                    replied_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS pending_messages (
                    message_id TEXT PRIMARY KEY,
                    booking_id TEXT,
                    guest_text TEXT NOT NULL,
                    reply_text TEXT NOT NULL,
                    topics_json TEXT NOT NULL,
                    escalate INTEGER NOT NULL,
                    occurred_at TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS complaints (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    property_id TEXT NOT NULL DEFAULT 'AZZURRO-MAIN',
                    room_number TEXT NOT NULL,
                    booking_id TEXT,
                    complaint_type TEXT NOT NULL,
                    description TEXT NOT NULL,
                    reported_hotel_time TEXT,
                    reported_at TEXT NOT NULL,
                    is_recurring INTEGER NOT NULL DEFAULT 0,
                    recurrence_count INTEGER NOT NULL DEFAULT 1,
                    workflow_stage TEXT NOT NULL DEFAULT 'CLEANING_PENDING',
                    possible_source TEXT DEFAULT '',
                    root_cause TEXT DEFAULT '',
                    assigned_team TEXT DEFAULT 'housekeeping',
                    checklist_json TEXT NOT NULL DEFAULT '[]',
                    action_taken TEXT DEFAULT '',
                    verified_by TEXT DEFAULT '',
                    verified_at TEXT,
                    status TEXT NOT NULL DEFAULT 'OPEN'
                );

                CREATE TABLE IF NOT EXISTS housekeeping_tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    property_id TEXT NOT NULL DEFAULT 'AZZURRO-MAIN',
                    room_number TEXT NOT NULL,
                    cleaner_id TEXT NOT NULL DEFAULT 'cleaner-1',
                    activities_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    verification_status TEXT NOT NULL DEFAULT 'AWAITING_EVIDENCE',
                    dirty_since_hotel_time TEXT,
                    deadline_hotel_time TEXT,
                    dispatched_via_api INTEGER NOT NULL DEFAULT 0,
                    client_submission_id TEXT UNIQUE,
                    submitted_at TEXT,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS proof_photos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    property_id TEXT NOT NULL DEFAULT 'AZZURRO-MAIN',
                    room_number TEXT NOT NULL,
                    cleaner_id TEXT NOT NULL,
                    file_path TEXT NOT NULL,
                    sha256_hash TEXT NOT NULL,
                    perceptual_hash TEXT NOT NULL,
                    duplicate_warning INTEGER NOT NULL DEFAULT 0,
                    similar_to_photo_id INTEGER,
                    similarity_score REAL DEFAULT 0.0,
                    review_status TEXT NOT NULL DEFAULT 'PENDING_REVIEW',
                    reviewer_notes TEXT DEFAULT '',
                    submitted_at TEXT NOT NULL,
                    FOREIGN KEY (task_id) REFERENCES housekeeping_tasks(id)
                );

                CREATE TABLE IF NOT EXISTS inventory_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    property_id TEXT NOT NULL DEFAULT 'AZZURRO-MAIN',
                    item_name TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'consumables',
                    available_qty REAL,
                    min_stock_level REAL NOT NULL DEFAULT 10,
                    ordered_qty REAL NOT NULL DEFAULT 0,
                    issued_qty REAL NOT NULL DEFAULT 0,
                    stock_known INTEGER NOT NULL DEFAULT 1,
                    conflicting_record INTEGER NOT NULL DEFAULT 0,
                    last_updated TEXT NOT NULL,
                    UNIQUE(property_id, item_name)
                );

                CREATE TABLE IF NOT EXISTS inventory_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    property_id TEXT NOT NULL DEFAULT 'AZZURRO-MAIN',
                    item_name TEXT NOT NULL,
                    requested_qty REAL NOT NULL,
                    staff_member TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'staff_app',
                    status TEXT NOT NULL DEFAULT 'PENDING',
                    requested_at TEXT NOT NULL,
                    processed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    property_id TEXT NOT NULL DEFAULT 'AZZURRO-MAIN',
                    room_number TEXT DEFAULT '',
                    booking_id TEXT DEFAULT '',
                    incident_type TEXT NOT NULL,
                    description TEXT NOT NULL,
                    severity TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    escalation_status TEXT NOT NULL DEFAULT 'NONE',
                    requires_human_decision INTEGER NOT NULL DEFAULT 0,
                    safety_checks_json TEXT NOT NULL DEFAULT '{}',
                    assigned_staff TEXT DEFAULT '',
                    recommended_action TEXT DEFAULT '',
                    actions_taken_json TEXT NOT NULL DEFAULT '[]',
                    reported_hotel_time TEXT,
                    reported_at TEXT NOT NULL,
                    acknowledged_at TEXT,
                    escalated_at TEXT,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS pending_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dedupe_key TEXT UNIQUE,
                    priority TEXT NOT NULL DEFAULT 'HIGH',
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    booking_id TEXT DEFAULT '',
                    guest_name TEXT DEFAULT '',
                    current_room TEXT DEFAULT '',
                    requested_constraint TEXT DEFAULT '',
                    suggested_actions_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    resolution_note TEXT DEFAULT '',
                    hotel_time TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS maintenance_requests (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    property_id TEXT NOT NULL DEFAULT 'AZZURRO-MAIN',
                    room_number TEXT NOT NULL,
                    issue TEXT NOT NULL,
                    priority TEXT NOT NULL DEFAULT 'HIGH',
                    status TEXT NOT NULL DEFAULT 'QUEUED',
                    assigned_staff TEXT DEFAULT 'repair-1',
                    dispatched_via_api INTEGER NOT NULL DEFAULT 0,
                    requested_hotel_time TEXT,
                    deadline_hotel_time TEXT,
                    created_at TEXT NOT NULL,
                    completed_at TEXT
                );

                CREATE TABLE IF NOT EXISTS notices (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT UNIQUE,
                    text TEXT NOT NULL,
                    occurred_at TEXT,
                    status TEXT NOT NULL DEFAULT 'ACTIVE',
                    analysis_json TEXT NOT NULL DEFAULT '{}',
                    resolution_notes TEXT DEFAULT '',
                    received_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS pending_decisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    dedupe_key TEXT UNIQUE,
                    priority TEXT NOT NULL DEFAULT 'HIGH',
                    title TEXT NOT NULL,
                    description TEXT NOT NULL,
                    booking_id TEXT DEFAULT '',
                    guest_name TEXT DEFAULT '',
                    current_room TEXT DEFAULT '',
                    requested_constraint TEXT DEFAULT '',
                    suggested_actions_json TEXT NOT NULL DEFAULT '[]',
                    status TEXT NOT NULL DEFAULT 'OPEN',
                    resolution_note TEXT DEFAULT '',
                    hotel_time TEXT,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS guest_reviews (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    property_id TEXT NOT NULL DEFAULT 'AZZURRO-MAIN',
                    room_number TEXT DEFAULT '',
                    booking_id TEXT DEFAULT '',
                    guest_name TEXT DEFAULT '',
                    rating INTEGER NOT NULL,
                    category TEXT NOT NULL DEFAULT 'cleanliness',
                    feedback TEXT NOT NULL,
                    review_date TEXT NOT NULL,
                    investigation_status TEXT NOT NULL DEFAULT 'OPEN',
                    outcome TEXT DEFAULT '',
                    evidence_summary_json TEXT NOT NULL DEFAULT '{}',
                    corrective_action TEXT DEFAULT '',
                    phase TEXT NOT NULL DEFAULT 'baseline',
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS api_audit_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    method TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    status_code INTEGER,
                    hotel_time TEXT,
                    duration_ms REAL,
                    error TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._migrate_processed_events(conn)
            self._seed_defaults(conn)

    def _migrate_processed_events(self, conn: sqlite3.Connection) -> None:
        cols = conn.execute("PRAGMA table_info(processed_events)").fetchall()
        for c in cols:
            if c["name"] == "event_id" and str(c["type"]).upper() != "TEXT":
                conn.execute("DROP TABLE processed_events")
                conn.execute(
                    """
                    CREATE TABLE processed_events (
                        event_id TEXT PRIMARY KEY,
                        type TEXT NOT NULL,
                        occurred_at TEXT,
                        data_json TEXT NOT NULL,
                        processed_at TEXT NOT NULL
                    );
                    """
                )
                break
        ncols = conn.execute("PRAGMA table_info(notices)").fetchall()
        for c in ncols:
            if c["name"] == "event_id" and str(c["type"]).upper() != "TEXT":
                conn.execute("DROP TABLE notices")
                conn.execute(
                    """
                    CREATE TABLE notices (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        event_id TEXT UNIQUE,
                        text TEXT NOT NULL,
                        occurred_at TEXT,
                        status TEXT NOT NULL DEFAULT 'ACTIVE',
                        analysis_json TEXT NOT NULL DEFAULT '{}',
                        resolution_notes TEXT DEFAULT '',
                        received_at TEXT NOT NULL,
                        resolved_at TEXT
                    );
                    """
                )
                break

    def _seed_defaults(self, conn: sqlite3.Connection) -> None:
        now = utc_now()
        default_props = [
            ("AZZURRO-MAIN", "Azzurro Main Hotel (Live API)", 4, 20, "Primary assessment hotel connected to Azzurro API"),
            ("PROP-NORTH", "Azzurro North Wing", 3, 15, "Multi-property triage & operations support"),
            ("PROP-HARBOUR", "Azzurro Harbour Suites", 4, 20, "Multi-property triage & operations support"),
            ("PROP-GARDEN", "Azzurro Garden Annex", 2, 10, "Multi-property triage & operations support"),
        ]
        for pid, name, floors, rooms, notes in default_props:
            conn.execute(
                """
                INSERT OR IGNORE INTO properties (property_id, name, floors, total_rooms, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (pid, name, floors, rooms, notes, now),
            )

        # Seed realistic baseline inventory items (toilet rolls, labels, cleaning supplies, amenities)
        # Note: stock_known=1 with actual numbers or 0 if unavailable can be tested cleanly.
        default_inv = [
            ("AZZURRO-MAIN", "Toilet Rolls", "guest_amenities", 45, 30, 1),
            ("AZZURRO-MAIN", "Room & Linen Labels", "housekeeping", 18, 25, 1),
            ("AZZURRO-MAIN", "All-Purpose Disinfectant", "cleaning_supplies", 14, 10, 1),
            ("AZZURRO-MAIN", "Mould & Drain Treatment", "cleaning_supplies", 6, 8, 1),
            ("AZZURRO-MAIN", "Soap & Shampoo Kits", "guest_amenities", 40, 20, 1),
        ]
        for pid, item, cat, qty, min_qty, known in default_inv:
            conn.execute(
                """
                INSERT OR IGNORE INTO inventory_items
                (property_id, item_name, category, available_qty, min_stock_level, stock_known, last_updated)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (pid, item, cat, qty, min_qty, known, now),
            )

    def get_kv(self, key: str, default: str | None = None) -> str | None:
        with self.connect() as conn:
            row = conn.execute("SELECT value FROM simulation_kv WHERE key = ?", (key,)).fetchone()
            return row["value"] if row else default

    def set_kv(self, key: str, value: str) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO simulation_kv (key, value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
                """,
                (key, value, utc_now()),
            )

    def clear_simulation_state(self) -> None:
        """Reset per-day simulation caches when a new simulation day begins."""
        with self.connect() as conn:
            conn.execute("DELETE FROM processed_events")
            conn.execute("DELETE FROM replied_messages")
            conn.execute("DELETE FROM pending_messages")
            conn.execute("DELETE FROM notices")
            conn.execute("DELETE FROM pending_decisions")
            conn.execute("DELETE FROM simulation_kv WHERE key IN ('last_event_cursor', 'day_signature')")

    def log_api_call(
        self,
        method: str,
        endpoint: str,
        status_code: int | None,
        hotel_time: str | None,
        duration_ms: float,
        error: str | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO api_audit_logs (method, endpoint, status_code, hotel_time, duration_ms, error, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (method, endpoint, status_code, hotel_time, round(duration_ms, 2), error, utc_now()),
            )


db = Database()
