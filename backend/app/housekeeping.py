"""Housekeeping scheduler respecting 2-cleaner capacity, 4h SLA, and occupancy safety."""

from __future__ import annotations

import json
import logging
from typing import Any

from .database import db, utc_now
from .room_management import format_hotel_minutes, infer_room_meta, parse_booking_requirements, parse_hotel_minutes

logger = logging.getLogger("hotel.housekeeping")

MAX_CLEANERS = 2
CLEAN_DURATION_MIN = 30
CLEAN_SLA_MIN = 240  # 4 hotel hours


def select_rooms_to_clean(
    rooms: list[dict[str, Any]],
    dirty_since_map: dict[str, int],
    bookings: list[dict[str, Any]],
    hotel_minutes: int | None,
    inflight_clean_rooms: set[str],
    available_cleaners_override: int | None = None,
    priority_rooms: set[str] | None = None,
) -> list[dict[str, Any]]:
    """
    Determine which dirty rooms should be dispatched to cleaners right now.
    Strictly enforces:
      - Never clean an occupied room.
      - Never exceed MAX_CLEANERS (2, or override if a notice reduces staff).
      - Prioritize rooms needed by waiting/upcoming bookings and earliest 4h SLA deadline.
    """
    max_cleaners = MAX_CLEANERS if available_cleaners_override is None else max(0, available_cleaners_override)
    active_cleaners = sum(1 for r in rooms if r.get("cleaner_inside"))
    # Include inflight rooms not yet reflected in /rooms
    room_map = {str(r["room"]): r for r in rooms}
    for rnum in inflight_clean_rooms:
        r = room_map.get(rnum)
        if r and not r.get("cleaner_inside"):
            active_cleaners += 1

    free_slots = max(0, max_cleaners - active_cleaners)
    if free_slots <= 0:
        return []

    # Identify what room types / step-free rooms are needed soon
    waiting_needs: list[dict[str, Any]] = []
    for b in bookings:
        status = str(b.get("status") or "").lower()
        if status in ("arrived", "expected", "confirmed") and not b.get("room"):
            reqs = parse_booking_requirements(b)
            waiting_needs.append({"status": status, "reqs": reqs})

    candidates: list[tuple[float, dict[str, Any]]] = []
    for room in rooms:
        rnum, floor, rtype = infer_room_meta(room)
        if room.get("clean", True):
            continue
        if room.get("occupied_by"):
            continue  # CRITICAL RULE: Never send a cleaner into an occupied room
        if room.get("cleaner_inside"):
            continue
        if rnum in inflight_clean_rooms:
            continue

        dirty_since = dirty_since_map.get(rnum, hotel_minutes or 360)
        elapsed = max(0, (hotel_minutes or dirty_since) - dirty_since)
        urgency = float(elapsed)
        if priority_rooms and rnum in priority_rooms:
            urgency += 500.0

        # Boost if an arrived or upcoming guest needs this room type or Floor 1 step-free
        for need in waiting_needs:
            reqs = need["reqs"]
            if reqs["step_free"] and floor == 1:
                urgency += 300.0 if need["status"] == "arrived" else 150.0
            elif not reqs["step_free"]:
                urgency += 120.0 if need["status"] == "arrived" else 40.0

        candidates.append((urgency, room))

    candidates.sort(key=lambda x: x[0], reverse=True)
    return [c[1] for c in candidates[:free_slots]]


def list_housekeeping_tasks(property_id: str | None = None) -> list[dict[str, Any]]:
    with db.connect() as conn:
        if property_id:
            rows = conn.execute(
                "SELECT * FROM housekeeping_tasks WHERE property_id = ? ORDER BY id DESC",
                (property_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM housekeeping_tasks ORDER BY id DESC").fetchall()
    result = []
    for r in rows:
        item = dict(r)
        item["activities"] = json.loads(item.pop("activities_json", "[]"))
        result.append(item)
    return result


def create_housekeeping_task(
    property_id: str,
    room_number: str,
    cleaner_id: str,
    activities: list[str],
    dirty_since_hotel_time: str | None = None,
    dispatched_via_api: bool = False,
    client_submission_id: str | None = None,
) -> dict[str, Any]:
    now = utc_now()
    deadline_ht = None
    dirty_min = parse_hotel_minutes(dirty_since_hotel_time)
    if dirty_min is not None:
        deadline_ht = format_hotel_minutes(dirty_min + CLEAN_SLA_MIN)

    with db.connect() as conn:
        if client_submission_id:
            existing = conn.execute(
                "SELECT * FROM housekeeping_tasks WHERE client_submission_id = ?",
                (client_submission_id,),
            ).fetchone()
            if existing:
                item = dict(existing)
                item["activities"] = json.loads(item.pop("activities_json", "[]"))
                item["deduplicated"] = True
                return item

        cur = conn.execute(
            """
            INSERT INTO housekeeping_tasks (
                property_id, room_number, cleaner_id, activities_json, status,
                verification_status, dirty_since_hotel_time, deadline_hotel_time,
                dispatched_via_api, client_submission_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                property_id,
                str(room_number),
                cleaner_id,
                json.dumps(activities),
                "IN_PROGRESS" if dispatched_via_api else "PENDING",
                "AWAITING_EVIDENCE",
                dirty_since_hotel_time,
                deadline_ht,
                1 if dispatched_via_api else 0,
                client_submission_id,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM housekeeping_tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
    item = dict(row)
    item["activities"] = json.loads(item.pop("activities_json", "[]"))
    return item


def mark_task_completed_by_room(room_number: str) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE housekeeping_tasks
            SET status = 'COMPLETED', submitted_at = COALESCE(submitted_at, ?)
            WHERE room_number = ? AND status IN ('PENDING', 'IN_PROGRESS')
            """,
            (utc_now(), str(room_number)),
        )
