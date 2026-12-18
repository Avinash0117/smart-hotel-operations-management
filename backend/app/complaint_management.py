"""Recurring guest complaint tracking & root-cause investigation engine (Requirement 1)."""

from __future__ import annotations

import json
import logging
from typing import Any

from .database import db, utc_now

logger = logging.getLogger("hotel.complaints")

SMELL_SOURCES = [
    "Drainage problem / P-trap dry or blocked",
    "Damp walls / moisture ingress",
    "Hidden water leak",
    "Mould growth",
    "Air conditioning / HVAC filters or coils",
    "Dirty carpets or upholstery",
    "Foreign object or forgotten waste inside room",
    "Guest belongings / external item",
]

DEFAULT_SMELL_CHECKLIST = [
    {"step": "Inspect sink, shower, and floor drains / traps", "done": False},
    {"step": "Check walls, ceilings, and window seals for dampness or mould", "done": False},
    {"step": "Check under sink & behind toilet for hidden water leaks", "done": False},
    {"step": "Inspect AC unit, filters, and condensate drip pan", "done": False},
    {"step": "Inspect carpets, mattress, curtains, and furniture", "done": False},
    {"step": "Check closets, bins, under bed for forgotten objects or guest items", "done": False},
]


def register_complaint(
    property_id: str,
    room_number: str,
    complaint_type: str,
    description: str,
    booking_id: str | None = None,
    reported_hotel_time: str | None = None,
) -> dict[str, Any]:
    """Register complaint, detect room recurrence, and escalate recurring issues to root-cause inspection."""
    now = utc_now()
    ctype = complaint_type.strip().lower()
    rnum = str(room_number)

    with db.connect() as conn:
        prior = conn.execute(
            """
            SELECT id, complaint_type, workflow_stage, root_cause, status
            FROM complaints
            WHERE property_id = ? AND room_number = ? AND LOWER(complaint_type) = ?
            ORDER BY id DESC
            """,
            (property_id, rnum, ctype),
        ).fetchall()

        recurrence_count = len(prior) + 1
        is_recurring = recurrence_count >= 2
        checklist = list(DEFAULT_SMELL_CHECKLIST) if ("smell" in ctype or "odour" in ctype or "odor" in ctype or is_recurring) else [
            {"step": "Inspect reported issue directly in room", "done": False},
            {"step": "Verify no underlying maintenance defect", "done": False},
        ]
        assigned_team = "maintenance_and_housekeeping" if is_recurring else "housekeeping"
        workflow_stage = "SOURCE_INVESTIGATED" if is_recurring else "CLEANING_PENDING"

        cur = conn.execute(
            """
            INSERT INTO complaints (
                property_id, room_number, booking_id, complaint_type, description,
                reported_hotel_time, reported_at, is_recurring, recurrence_count,
                workflow_stage, assigned_team, checklist_json, status
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                property_id,
                rnum,
                booking_id,
                ctype,
                description,
                reported_hotel_time,
                now,
                1 if is_recurring else 0,
                recurrence_count,
                workflow_stage,
                assigned_team,
                json.dumps(checklist),
                "INVESTIGATING_ROOT_CAUSE" if is_recurring else "OPEN",
            ),
        )
        new_id = cur.lastrowid

        # If recurring, automatically create a maintenance inspection task so cleaning alone doesn't close it
        if is_recurring:
            conn.execute(
                """
                INSERT INTO maintenance_requests (
                    property_id, room_number, issue, priority, status, assigned_staff,
                    requested_hotel_time, created_at
                )
                VALUES (?, ?, ?, 'HIGH', 'QUEUED', 'repair-1', ?, ?)
                """,
                (
                    property_id,
                    rnum,
                    f"Root-cause inspection required: recurring '{ctype}' complaint (#{recurrence_count}) - {description}",
                    reported_hotel_time,
                    now,
                ),
            )
            logger.warning(
                "Recurring %s complaint (#%d) detected for %s room %s. Root-cause investigation & maintenance task created.",
                ctype,
                recurrence_count,
                property_id,
                rnum,
            )

        row = conn.execute("SELECT * FROM complaints WHERE id = ?", (new_id,)).fetchone()
    return _hydrate_complaint(row)


def update_complaint(complaint_id: int, updates: dict[str, Any]) -> dict[str, Any]:
    """Advance complaint workflow while enforcing root-cause & verification before closing recurring issues."""
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM complaints WHERE id = ?", (complaint_id,)).fetchone()
        if not row:
            raise ValueError(f"Complaint {complaint_id} not found")
        current = dict(row)

        next_stage = updates.get("workflow_stage") or current["workflow_stage"]
        root_cause = updates.get("root_cause") if updates.get("root_cause") is not None else current["root_cause"]
        possible_source = (
            updates.get("possible_source") if updates.get("possible_source") is not None else current["possible_source"]
        )
        action_taken = updates.get("action_taken") if updates.get("action_taken") is not None else current["action_taken"]
        verified_by = updates.get("verified_by") if updates.get("verified_by") is not None else current["verified_by"]
        assigned_team = updates.get("assigned_team") or current["assigned_team"]
        checklist_json = (
            json.dumps(updates["checklist"]) if updates.get("checklist") is not None else current["checklist_json"]
        )

        # Guard: Do NOT treat CLEANING_COMPLETED as solving a recurring or smell complaint, and require verification to close!
        if updates.get("close_requested") or next_stage == "ISSUE_VERIFIED_RESOLVED":
            if current["is_recurring"] and not root_cause.strip():
                raise ValueError(
                    "Recurring complaint cannot be closed until a root cause is identified (cleaning alone is not sufficient)."
                )
            if not action_taken.strip():
                raise ValueError("Cannot verify/close complaint without recording the corrective action taken.")
            if not verified_by.strip():
                raise ValueError("Verification step requires 'verified_by' sign-off before closing.")
            next_stage = "ISSUE_VERIFIED_RESOLVED"
            new_status = "RESOLVED"
            verified_at = utc_now()
        else:
            if next_stage == "CLEANING_COMPLETED" and (
                current["is_recurring"] or "smell" in current["complaint_type"]
            ):
                # Keep status open / investigating so cleaning doesn't close the smell complaint
                new_status = "AWAITING_ROOT_CAUSE"
            elif next_stage in ("SOURCE_INVESTIGATED", "ROOT_CAUSE_IDENTIFIED", "CORRECTIVE_ACTION_COMPLETED"):
                new_status = "INVESTIGATING_ROOT_CAUSE"
            else:
                new_status = current["status"]
            verified_at = current["verified_at"]

        conn.execute(
            """
            UPDATE complaints
            SET workflow_stage = ?, possible_source = ?, root_cause = ?, assigned_team = ?,
                checklist_json = ?, action_taken = ?, verified_by = ?, verified_at = ?, status = ?
            WHERE id = ?
            """,
            (
                next_stage,
                possible_source,
                root_cause,
                assigned_team,
                checklist_json,
                action_taken,
                verified_by,
                verified_at,
                new_status,
                complaint_id,
            ),
        )
        updated = conn.execute("SELECT * FROM complaints WHERE id = ?", (complaint_id,)).fetchone()
    return _hydrate_complaint(updated)


def list_complaints(property_id: str | None = None, room_number: str | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM complaints WHERE 1=1"
    params: list[Any] = []
    if property_id:
        query += " AND property_id = ?"
        params.append(property_id)
    if room_number:
        query += " AND room_number = ?"
        params.append(str(room_number))
    query += " ORDER BY id DESC"
    with db.connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_hydrate_complaint(r) for r in rows]


def get_recurring_patterns() -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT property_id, room_number, complaint_type, COUNT(*) AS count,
                   MAX(reported_at) AS last_reported_at,
                   GROUP_CONCAT(DISTINCT NULLIF(root_cause, '')) AS identified_causes
            FROM complaints
            GROUP BY property_id, room_number, complaint_type
            HAVING COUNT(*) >= 2
            ORDER BY count DESC
            """
        ).fetchall()
    return [dict(r) for r in rows]


def get_problem_rooms(property_id: str = "AZZURRO-MAIN") -> set[str]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT DISTINCT room_number FROM complaints
            WHERE property_id = ? AND status != 'RESOLVED' AND (is_recurring = 1 OR complaint_type = 'smell')
            """,
            (property_id,),
        ).fetchall()
    return {str(r["room_number"]) for r in rows}


def _hydrate_complaint(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["is_recurring"] = bool(d["is_recurring"])
    d["checklist"] = json.loads(d.pop("checklist_json", "[]"))
    d["possible_sources_catalog"] = SMELL_SOURCES
    return d
