"""Maintenance request queue and 1-repair-person scheduler (45 min/job, 2h SLA)."""

from __future__ import annotations

from typing import Any

from .database import db, utc_now
from .room_management import format_hotel_minutes, parse_hotel_minutes

REPAIR_DURATION_MIN = 45
REPAIR_SLA_MIN = 120


def enqueue_maintenance_request(
    property_id: str,
    room_number: str,
    issue: str,
    priority: str = "HIGH",
    requested_hotel_time: str | None = None,
    dispatched_via_api: bool = False,
) -> dict[str, Any]:
    now = utc_now()
    req_min = parse_hotel_minutes(requested_hotel_time)
    deadline_ht = format_hotel_minutes(req_min + REPAIR_SLA_MIN) if req_min is not None else None

    with db.connect() as conn:
        # Avoid duplicate active requests for the same room & issue
        existing = conn.execute(
            """
            SELECT * FROM maintenance_requests
            WHERE property_id = ? AND room_number = ? AND status IN ('QUEUED', 'IN_PROGRESS')
            ORDER BY id DESC LIMIT 1
            """,
            (property_id, str(room_number)),
        ).fetchone()
        if existing and not dispatched_via_api:
            return dict(existing)

        cur = conn.execute(
            """
            INSERT INTO maintenance_requests (
                property_id, room_number, issue, priority, status, assigned_staff,
                dispatched_via_api, requested_hotel_time, deadline_hotel_time, created_at
            )
            VALUES (?, ?, ?, ?, ?, 'repair-1', ?, ?, ?, ?)
            """,
            (
                property_id,
                str(room_number),
                issue,
                priority.upper(),
                "IN_PROGRESS" if dispatched_via_api else "QUEUED",
                1 if dispatched_via_api else 0,
                requested_hotel_time,
                deadline_ht,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM maintenance_requests WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


def mark_repair_finished(room_number: str) -> None:
    now = utc_now()
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE maintenance_requests
            SET status = 'COMPLETED', completed_at = ?
            WHERE room_number = ? AND status IN ('QUEUED', 'IN_PROGRESS')
            """,
            (now, str(room_number)),
        )


def list_maintenance_requests(property_id: str | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM maintenance_requests"
    params: list[Any] = []
    if property_id:
        query += " WHERE property_id = ?"
        params.append(property_id)
    query += " ORDER BY CASE status WHEN 'COMPLETED' THEN 1 ELSE 0 END ASC, id DESC"
    with db.connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]
