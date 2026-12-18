"""Central Hotel Automation & Decision-Making Engine."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any

from .api_client import (
    HotelAPIError,
    HotelAuthError,
    HotelSimulationNotRunningError,
    api_client,
)
from .complaint_management import get_problem_rooms, register_complaint
from .config import settings
from .database import db, utc_now
from .housekeeping import create_housekeeping_task, mark_task_completed_by_room, select_rooms_to_clean
from .incident_management import classify_guest_message, triage_incident
from .maintenance import enqueue_maintenance_request, mark_repair_finished
from .room_management import (
    ROOM_TYPE_RANK,
    find_room_exchange_candidate,
    infer_room_meta,
    list_exchange_options,
    parse_booking_requirements,
    parse_hotel_minutes,
    select_best_room,
)

logger = logging.getLogger("hotel.automation")


class AutomationEngine:
    """
    Continuously syncs live Azzurro Hotel API state (/status, /rooms, /bookings, /events)
    and executes automated hotel operations with strict safety & idempotency guards.
    """

    def __init__(self) -> None:
        self.auto_pilot: bool = settings.AUTO_PILOT_ENABLED
        self._running: bool = False
        self._task: asyncio.Task[None] | None = None
        self._cycle_lock = asyncio.Lock()

        # Authoritative live state merged from /rooms, /bookings, /events, and our own actions
        self.hotel_time: str | None = None
        self.simulation_running: bool = False
        self.simulation_finished: bool = False
        self.rooms: list[dict[str, Any]] = []
        self.bookings_by_id: dict[str, dict[str, Any]] = {}
        self.dirty_since_min: dict[str, int] = {}
        self.inflight_clean_rooms: dict[str, int] = {}
        self.inflight_repair_rooms: dict[str, int] = {}
        self.blocked_rooms: set[str] = set()
        self.timed_unblock_min: dict[str, int] = {}
        self.pending_notice_clean_rooms: set[str] = set()
        self.urgent_clean_rooms: set[str] = set()
        self.pending_assign_checks: dict[str, dict[str, Any]] = {}
        self.waiting_for_floor1_room: dict[str, str] = {}
        self.failed_exchanges: set[tuple[str, str]] = set()
        self.pending_upgrade_waitlist: dict[str, dict[str, Any]] = {}
        self.failed_assign_attempts: dict[str, int] = {}
        self.cleaners_available_override: int | None = None
        self.last_bookings_poll_min: int = -999
        self.last_hotel_min: int | None = None
        self.last_event_cursor: str = str(db.get_kv("last_event_cursor", "0") or "0")
        self.last_sync_at: str | None = None
        self.last_error: str | None = None
        self.decisions_log: list[dict[str, Any]] = []

    def _record_decision(self, category: str, summary: str, details: dict[str, Any] | None = None) -> None:
        entry = {
            "time": utc_now(),
            "hotel_time": self.hotel_time,
            "category": category,
            "summary": summary,
            "details": details or {},
        }
        self.decisions_log.insert(0, entry)
        if len(self.decisions_log) > 200:
            self.decisions_log.pop()
        logger.info("[%s @ %s] %s", category, self.hotel_time or "--:--", summary)

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("AutomationEngine background loop started (auto_pilot=%s)", self.auto_pilot)

    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        while self._running:
            try:
                await self.run_cycle()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.exception("Unhandled error in automation cycle: %s", exc)
                self.last_error = str(exc)
            await asyncio.sleep(settings.POLL_INTERVAL_SECONDS)

    def reset_for_new_day(self) -> None:
        db.clear_simulation_state()
        self.bookings_by_id.clear()
        self.dirty_since_min.clear()
        self.inflight_clean_rooms.clear()
        self.inflight_repair_rooms.clear()
        self.blocked_rooms.clear()
        self.timed_unblock_min.clear()
        self.pending_notice_clean_rooms.clear()
        self.urgent_clean_rooms.clear()
        self.pending_assign_checks.clear()
        self.waiting_for_floor1_room.clear()
        self.failed_exchanges.clear()
        self.pending_upgrade_waitlist.clear()
        self.failed_assign_attempts.clear()
        self.cleaners_available_override = None
        self.last_bookings_poll_min = -999
        self.last_hotel_min = None
        self.last_event_cursor = "0"
        self.simulation_finished = False
        self.decisions_log.clear()
        self._record_decision("SYSTEM", "State reset for a fresh simulation day.")

    async def run_cycle(self) -> dict[str, Any]:
        """Run one poll + decision cycle safely under a lock."""
        async with self._cycle_lock:
            try:
                status_res = await api_client.get_status()
            except HotelSimulationNotRunningError as exc:
                self.simulation_running = False
                self.last_error = str(exc)
                return self.get_snapshot()
            except (HotelAuthError, HotelAPIError) as exc:
                self.last_error = str(exc)
                return self.get_snapshot()

            self.hotel_time = status_res.get("hotel_time") or api_client.last_hotel_time
            new_finished = bool(status_res.get("finished", False))
            ht_min = parse_hotel_minutes(self.hotel_time)

            # Detect new simulation day:
            # 1) transition from finished -> active, or 409/idle -> active near 06:00
            # 2) hotel clock jumped backwards
            # 3) event E1 at after=0 is new / unseen
            if (self.simulation_finished and not new_finished) or (
                self.last_hotel_min is not None and ht_min is not None and ht_min + 60 < self.last_hotel_min
            ):
                self.reset_for_new_day()

            self.simulation_finished = new_finished
            self.simulation_running = not self.simulation_finished
            self.last_error = None
            self.last_sync_at = utc_now()
            if ht_min is not None:
                self.last_hotel_min = ht_min

            # Check if a fresh day started and cursor is non-zero
            if self.last_event_cursor != "0" and ht_min is not None and ht_min < 7 * 60:
                probe = await api_client.get_events(after="0")
                evs = probe.get("events", [])
                if not evs:
                    self.reset_for_new_day()
                else:
                    first_ev = evs[0]
                    with db.connect() as conn:
                        seen = conn.execute(
                            "SELECT occurred_at, data_json FROM processed_events WHERE event_id = ?",
                            (str(first_ev.get("event_id")),),
                        ).fetchone()
                    if not seen or seen["occurred_at"] != (first_ev.get("occurred_at") or self.hotel_time):
                        self.reset_for_new_day()

            try:
                # 1. Fetch rooms
                rooms_res = await api_client.get_rooms()
                self.rooms = rooms_res.get("rooms", rooms_res.get("data", []))
                self._sync_dirty_and_inflight_from_rooms(ht_min)

                # 2. Fetch bookings initially or every ~10 hotel minutes (and always on first sync)
                if not self.bookings_by_id or ht_min is None or abs(ht_min - self.last_bookings_poll_min) >= 10:
                    await self._refresh_bookings(ht_min)

                # 3. Drain all new events via pagination (?after=cursor, up to 50 per page)
                while True:
                    ev_res = await api_client.get_events(after=self.last_event_cursor)
                    events = ev_res.get("events", [])
                    if not events:
                        break
                    for ev in events:
                        await self._handle_event(ev)
                    nxt = ev_res.get("next")
                    new_cursor = str(nxt) if nxt is not None else str(events[-1]["event_id"])
                    if not new_cursor or new_cursor == self.last_event_cursor:
                        break
                    self.last_event_cursor = new_cursor
                    db.set_kv("last_event_cursor", self.last_event_cursor)
                    if len(events) < 50:
                        break

                # 4. Run automated decisions if auto_pilot is active and day is not finished
                if self.auto_pilot and self.simulation_running:
                    await self._run_decisions(ht_min)
            except HotelSimulationNotRunningError as exc:
                self.simulation_running = False
                self.simulation_finished = True
                self.last_error = str(exc)
            except (HotelAuthError, HotelAPIError) as exc:
                self.last_error = str(exc)
                logger.warning("Transient API error in cycle: %s", exc)

            return self.get_snapshot()

    def _sync_dirty_and_inflight_from_rooms(self, ht_min: int | None) -> None:
        now_min = ht_min if ht_min is not None else 360
        for r in self.rooms:
            rnum = str(r.get("room"))
            if r.get("clean", True):
                self.dirty_since_min.pop(rnum, None)
                self.inflight_clean_rooms.pop(rnum, None)
            else:
                if rnum not in self.dirty_since_min:
                    self.dirty_since_min[rnum] = now_min
            if r.get("cleaner_inside"):
                self.inflight_clean_rooms.pop(rnum, None)
        # Expire stale inflight trackers after safety timeout
        for rnum, started in list(self.inflight_clean_rooms.items()):
            if now_min - started > 45:
                self.inflight_clean_rooms.pop(rnum, None)
        for rnum, started in list(self.inflight_repair_rooms.items()):
            if now_min - started > 60:
                self.inflight_repair_rooms.pop(rnum, None)

    async def _handle_event(self, ev: dict[str, Any]) -> None:
        ev_id = str(ev["event_id"])
        ev_type = ev.get("type", "")
        occurred_at = ev.get("occurred_at") or self.hotel_time
        data = ev.get("data") or {}

        with db.connect() as conn:
            already = conn.execute("SELECT 1 FROM processed_events WHERE event_id = ?", (ev_id,)).fetchone()
            if already:
                return
            conn.execute(
                """
                INSERT INTO processed_events (event_id, type, occurred_at, data_json, processed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (ev_id, ev_type, occurred_at, json.dumps(data), utc_now()),
            )

        logger.info("Event %s %s @ %s: %s", ev_id, ev_type, occurred_at, data)

        if ev_type == "booking.created":
            b = data.get("booking") if isinstance(data.get("booking"), dict) else data
            bid = str(b.get("booking_id") or data.get("booking_id") or "")
            if bid:
                existing = self.bookings_by_id.get(bid, {})
                merged = {**b, **existing} if existing.get("status") in ("arrived", "staying", "checked_out", "cancelled") else {**existing, **b}
                merged["booking_id"] = bid
                if not merged.get("status"):
                    merged["status"] = "expected"
                self.bookings_by_id[bid] = merged

        elif ev_type == "booking.changed":
            bid = str(data.get("booking_id") or "")
            if bid:
                cur = self.bookings_by_id.get(bid, {"booking_id": bid})
                changes = data.get("changes") if isinstance(data.get("changes"), dict) else data
                cur.update(changes)
                self.bookings_by_id[bid] = cur

        elif ev_type == "booking.cancelled":
            bid = str(data.get("booking_id") or "")
            if bid and bid in self.bookings_by_id:
                self.bookings_by_id[bid]["status"] = "cancelled"
                self.bookings_by_id[bid]["room"] = None

        elif ev_type == "guest.arrived":
            bid = str(data.get("booking_id") or "")
            if bid and (bid not in self.bookings_by_id or not self.bookings_by_id[bid].get("room_type")):
                await self._refresh_bookings(parse_hotel_minutes(self.hotel_time))
            cur = self.bookings_by_id.get(bid, {"booking_id": bid})
            cur["status"] = "arrived"
            cur["arrived_at_min"] = parse_hotel_minutes(occurred_at)
            self.bookings_by_id[bid] = cur

        elif ev_type == "guest.checked_out":
            bid = str(data.get("booking_id") or "")
            room_num = str(data.get("room") or "")
            if bid and bid in self.bookings_by_id:
                self.bookings_by_id[bid]["status"] = "checked_out"
            if room_num:
                co_min = parse_hotel_minutes(occurred_at) or parse_hotel_minutes(self.hotel_time) or 360
                self.dirty_since_min[room_num] = co_min
                for r in self.rooms:
                    if str(r.get("room")) == room_num:
                        r["occupied_by"] = None
                        r["clean"] = False

        elif ev_type == "cleaning.finished":
            room_num = str(data.get("room") or "")
            self.dirty_since_min.pop(room_num, None)
            self.inflight_clean_rooms.pop(room_num, None)
            for r in self.rooms:
                if str(r.get("room")) == room_num:
                    r["clean"] = True
                    r["cleaner_inside"] = False
            mark_task_completed_by_room(room_num)
            self._record_decision("CLEANING", f"Cleaning finished for room {room_num}")

        elif ev_type == "repair.finished":
            room_num = str(data.get("room") or "")
            self.inflight_repair_rooms.pop(room_num, None)
            mark_repair_finished(room_num)
            self._record_decision("REPAIR", f"Repair finished for room {room_num}")

        elif ev_type == "message.received":
            await self._handle_guest_message(data, occurred_at)

        elif ev_type == "notice":
            await self._handle_notice(ev_id, data.get("text", ""), occurred_at)

    async def _handle_guest_message(self, data: dict[str, Any], occurred_at: str | None) -> None:
        mid = str(data.get("message_id") or "")
        bid = str(data.get("booking_id") or "")
        text = str(data.get("text") or "")
        if not mid:
            return

        with db.connect() as conn:
            replied = conn.execute("SELECT 1 FROM replied_messages WHERE message_id = ?", (mid,)).fetchone()
            if replied:
                return

        cls = classify_guest_message(text)
        booking = self.bookings_by_id.get(bid, {})
        room_num = str(booking.get("room") or "")
        matched_room_obj: dict[str, Any] | None = None
        if not room_num:
            guest_name = str(booking.get("guest") or "")
            for r in self.rooms:
                occ = str(r.get("occupied_by") or "")
                if occ and occ in (bid, guest_name):
                    room_num = str(r.get("room"))
                    matched_room_obj = r
                    break
        if room_num and bid:
            booking_obj = self.bookings_by_id.setdefault(bid, {"booking_id": bid})
            if not booking_obj.get("room"):
                booking_obj["room"] = room_num
            if not booking_obj.get("status"):
                booking_obj["status"] = "staying"
            if not booking_obj.get("room_type") and matched_room_obj and matched_room_obj.get("type"):
                booking_obj["room_type"] = matched_room_obj["type"]
            booking = booking_obj

        # Log into domain modules (complaints, 2 AM triage incidents, maintenance)
        if "room_problem" in cls["topics"] or "safety" in cls["topics"] or "noise" in cls["topics"]:
            if any(k in text.lower() for k in ("smell", "odour", "odor", "stink", "mould", "mold", "drain")):
                register_complaint(
                    property_id="AZZURRO-MAIN",
                    room_number=room_num or "UNKNOWN",
                    complaint_type="smell",
                    description=text,
                    booking_id=bid,
                    reported_hotel_time=occurred_at,
                )
            if cls["is_safety"] or "noise" in cls["topics"] or "lock" in text.lower() or "door" in text.lower() or "leak" in text.lower():
                triage_incident(
                    property_id="AZZURRO-MAIN",
                    incident_type="safety" if cls["is_safety"] else ("noise" if "noise" in cls["topics"] else "room_problem"),
                    description=text,
                    room_number=room_num,
                    booking_id=bid,
                    reported_hotel_time=occurred_at,
                )

        if cls["needs_repair"] and room_num:
            enqueue_maintenance_request(
                property_id="AZZURRO-MAIN",
                room_number=room_num,
                issue=text,
                priority="CRITICAL" if cls["is_safety"] else "HIGH",
                requested_hotel_time=occurred_at,
                dispatched_via_api=False,
            )

        # Detect accessibility, height, street-noise, room-size, or comfort preferences from guest messages
        text_lower = text.lower()
        wants_accessibility_move = any(
            k in text_lower
            for k in (
                "wheelchair",
                "cannot use stairs",
                "can't use stairs",
                "cant use stairs",
                "no stairs",
                "unable to use stairs",
                "cannot go up",
                "can't go up",
                "stay down",
                "step-free",
                "step free",
                "crutches",
                "walker",
                "zimmer",
                "mobility",
            )
        )
        msg_reqs = parse_booking_requirements(
            {
                "booking_id": bid,
                "room_type": booking.get("room_type"),
                "step_free": booking.get("step_free"),
                "comment": text,
            }
        )
        wants_heights_down = msg_reqs["max_floor"] is not None or any(
            k in text_lower
            for k in (
                "height",
                "heights",
                "too high",
                "lower floor",
                "move down",
                "get down",
                "scared of heights",
                "afraid of heights",
                "vertigo",
            )
        )
        wants_noise_up = msg_reqs["min_floor"] is not None or any(
            k in text_lower
            for k in (
                "too low",
                "lower floor is",
                "uncomfortable with lower",
                "street noise",
                "move up",
                "go up",
                "higher floor",
            )
        )
        wants_bigger_room = msg_reqs["require_bigger"] or any(
            k in text_lower for k in ("too small", "cramped", "bigger room", "bigger bed", "larger room", "larger bed")
        )
        wants_smaller_room = msg_reqs["prefer_smaller"] or any(
            k in text_lower for k in ("too big", "too large", "smaller room", "cozier room", "downsize")
        )
        wants_quiet_move = msg_reqs["prefer_quiet"] and any(
            k in text_lower for k in ("move", "change", "switch", "noisy", "noise", "awake", "sleep")
        )
        has_constraint_message = bool(
            wants_accessibility_move
            or wants_heights_down
            or wants_noise_up
            or wants_bigger_room
            or wants_smaller_room
            or wants_quiet_move
        )

        if has_constraint_message and bid:
            booking_obj = self.bookings_by_id.setdefault(bid, {"booking_id": bid})
            prev_comment = str(booking_obj.get("comment") or "").strip()
            if text not in prev_comment:
                booking_obj["comment"] = f"{prev_comment} | {text}".strip(" |")
            if wants_accessibility_move:
                booking_obj["step_free"] = True
            cur_floor = int(room_num[0]) if room_num and room_num.isdigit() else None
            cur_rank = None
            if room_num:
                cur_r_obj = next((r for r in self.rooms if str(r.get("room")) == room_num), None)
                if cur_r_obj:
                    cur_rank = ROOM_TYPE_RANK.get(infer_room_meta(cur_r_obj)[2], 1)

            if wants_heights_down and msg_reqs["max_floor"] is None:
                target_max = max(1, (cur_floor - 1)) if cur_floor and cur_floor >= 2 else 2
                booking_obj["comment"] += f" nothing above floor {target_max}"
            if wants_noise_up and msg_reqs["min_floor"] is None:
                target_min = min(4, (cur_floor + 1)) if cur_floor and cur_floor <= 3 else 3
                booking_obj["comment"] += f" floor {target_min} or higher"
            if wants_bigger_room:
                if cur_rank:
                    booking_obj["min_rank_override"] = max(int(booking_obj.get("min_rank_override") or 1), min(3, cur_rank + 1))
                elif booking_obj.get("room_type"):
                    br = ROOM_TYPE_RANK.get(str(booking_obj["room_type"]).lower(), 1)
                    booking_obj["min_rank_override"] = max(int(booking_obj.get("min_rank_override") or 1), min(3, br + 1))
            if wants_smaller_room and cur_rank and cur_rank > 1:
                booking_obj["allow_smaller_on_request"] = True
                booking_obj["preferred_max_rank"] = max(1, cur_rank - 1)
            booking = booking_obj

            if wants_accessibility_move and room_num and not str(room_num).startswith("1"):
                triage_incident(
                    property_id="AZZURRO-MAIN",
                    incident_type="accessibility_relocation",
                    description=f"HIGH PRIORITY: Guest in room {room_num} requires Floor 1 step-free access: {text}",
                    room_number=room_num,
                    booking_id=bid,
                    safety_concern=True,
                    reported_hotel_time=occurred_at,
                )

        # Determine if guest needs to relocate (constraint violated in current room, safety issue, or move request)
        reply_text = cls["reply_text"]
        booking = self.bookings_by_id.get(bid, booking)
        updated_reqs = parse_booking_requirements(booking) if bid else msg_reqs
        current_room_violates = False
        if room_num:
            cur_r_obj = next((r for r in self.rooms if str(r.get("room")) == room_num), None)
            cur_floor_val = infer_room_meta(cur_r_obj)[1] if cur_r_obj else (int(room_num[0]) if room_num.isdigit() else 1)
            cur_rank_val = ROOM_TYPE_RANK.get(infer_room_meta(cur_r_obj)[2], 1) if cur_r_obj else 1
            if updated_reqs["step_free"] and cur_floor_val != 1:
                current_room_violates = True
            if updated_reqs["max_floor"] is not None and cur_floor_val > updated_reqs["max_floor"]:
                current_room_violates = True
            if updated_reqs["min_floor"] is not None and cur_floor_val < updated_reqs["min_floor"]:
                current_room_violates = True
            if cur_rank_val < updated_reqs["strict_min_rank"]:
                current_room_violates = True
            if updated_reqs["preferred_max_rank"] is not None and cur_rank_val > int(updated_reqs["preferred_max_rank"]):
                current_room_violates = True

        should_relocate = bool(
            (wants_accessibility_move and (not room_num or not str(room_num).startswith("1")))
            or current_room_violates
            or (room_num and (cls.get("wants_room_move") or cls["is_safety"] or wants_quiet_move))
        )

        # Detect follow-up agreement if guest is on the bigger-room upgrade waitlist
        if bid in self.pending_upgrade_waitlist and not self.pending_upgrade_waitlist[bid].get("agreed"):
            if any(k in text_lower for k in ("yes", "ok", "okay", "sure", "agree", "fine", "please do", "go ahead", "wait", "sounds good")):
                self.pending_upgrade_waitlist[bid]["agreed"] = True
                self._resolve_decisions_for_booking(bid, "Guest agreed via message to wait for bigger room")
                self._record_decision(
                    "UPGRADE_WAITLIST",
                    f"Guest {booking.get('guest', bid)} agreed to wait for a bigger room; will auto-move as soon as one is free.",
                )

        if self.auto_pilot and bid and should_relocate:
            if booking and str(booking.get("status") or "").lower() in ("staying", "checked_in", "arrived"):
                if room_num:
                    booking.setdefault("excluded_rooms", set()).add(room_num)
                if room_num and (cls["is_safety"] or "room_problem" in cls["topics"]):
                    self.blocked_rooms.add(room_num)
                new_room, _ = select_best_room(
                    booking,
                    self.rooms,
                    all_bookings=list(self.bookings_by_id.values()),
                    blocked_rooms=self.blocked_rooms,
                    strict_comments=True,
                )
                if not new_room and not updated_reqs["has_strict_preference"] and (cls["is_safety"] or cls.get("wants_room_move") or wants_quiet_move):
                    new_room, _ = select_best_room(
                        booking,
                        self.rooms,
                        all_bookings=list(self.bookings_by_id.values()),
                        blocked_rooms=self.blocked_rooms,
                        strict_comments=False,
                    )
                if new_room:
                    new_rnum = str(new_room["room"])
                    try:
                        await api_client.assign_room(bid, new_rnum)
                        booking["room"] = new_rnum
                        booking["status"] = "staying"
                        for r in self.rooms:
                            if room_num and str(r.get("room")) == room_num and str(r.get("occupied_by")) in (bid, str(booking.get("guest") or "")):
                                r["occupied_by"] = None
                            if str(r.get("room")) == new_rnum:
                                r["occupied_by"] = bid
                        reason = (
                            "accessibility/step-free access"
                            if updated_reqs["step_free"]
                            else ("guest floor/size/comfort preference" if has_constraint_message else ("safety hazard" if cls["is_safety"] else "room move request"))
                        )
                        reply_text = f"{reply_text} We have also moved you immediately to clean room {new_rnum} to match your request."
                        self._record_decision(
                            "RELOCATE",
                            f"Relocated guest {booking.get('guest', bid)} from {room_num or 'lobby'} -> {new_rnum} due to {reason}",
                        )
                    except HotelAPIError as exc:
                        logger.warning("Could not relocate guest %s from %s: %s", bid, room_num, exc)
                elif has_constraint_message or cls.get("wants_room_move"):
                    reserved_now = {str(r["room"]) for r in self.rooms if r.get("occupied_by")}
                    relocated_target = await self._prepare_constrained_room(
                        booking,
                        reserved_rooms=reserved_now,
                        problem_rooms=get_problem_rooms("AZZURRO-MAIN"),
                        ht_min=parse_hotel_minutes(self.hotel_time),
                    )
                    if relocated_target:
                        reply_text = (
                            f"{reply_text} We are arranging a room exchange and preparing room {relocated_target} "
                            f"to meet your requirements right away."
                        )
                    elif wants_bigger_room and bid:
                        self.pending_upgrade_waitlist[bid] = {
                            "booking_id": bid,
                            "guest": booking.get("guest", bid),
                            "from_room": room_num,
                            "target_min_rank": updated_reqs["strict_min_rank"],
                            "agreed": False,
                        }
                        reply_text = (
                            f"Sorry, all bigger rooms are currently occupied and it will take some time to arrange an exchange. "
                            f"In the meantime you may stay in room {room_num or 'your current room'}, and once a bigger room is free "
                            f"we will move you if you agree to wait for this arrangement."
                        )
                        self._create_pending_decision(
                            dedupe_key=f"upgrade-wait-{bid}",
                            priority="HIGH",
                            title=f"Bigger Room Unavailable for {booking.get('guest', bid)}",
                            description=(
                                f"Guest requested a bigger room ({text}), but all family/bigger rooms and direct exchanges are occupied. "
                                f"Asked guest if they agree to stay in room {room_num or 'current room'} until a bigger room frees up."
                            ),
                            booking=booking,
                            requested_constraint=f"Bigger room (rank >= {updated_reqs['strict_min_rank']})",
                            reserved_rooms=reserved_now,
                        )
                    elif bid:
                        self._create_pending_decision(
                            dedupe_key=f"relocate-help-{bid}-{room_num}",
                            priority="CRITICAL" if wants_accessibility_move else "HIGH",
                            title=f"Manual Room Change Needed: {booking.get('guest', bid)}",
                            description=(
                                f"Guest in room {room_num or 'N/A'} requested: \"{text}\". "
                                f"No free matching room or clean automatic exchange succeeded; please choose a room or exchange."
                            ),
                            booking=booking,
                            requested_constraint=text,
                            reserved_rooms=reserved_now,
                        )

        # Queue message durably so any transient 503/504 reply error is automatically retried on next cycle
        with db.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO pending_messages (
                    message_id, booking_id, guest_text, reply_text, topics_json, escalate, occurred_at, attempts, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (mid, bid, text, reply_text, json.dumps(cls["topics"]), 1 if cls["escalate"] else 0, occurred_at, utc_now()),
            )

        if self.auto_pilot:
            await self._send_pending_message(mid, bid, text, reply_text, cls["topics"], cls["escalate"])

    async def _send_pending_message(
        self,
        mid: str,
        bid: str,
        text: str,
        reply_text: str,
        topics: list[str],
        escalate: bool,
    ) -> None:
        try:
            await api_client.reply_message(
                message_id=mid,
                text=reply_text,
                topics=topics,
                escalate=escalate,
            )
            with db.connect() as conn:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO replied_messages (
                        message_id, booking_id, guest_text, reply_text, topics_json, escalate, hotel_time, replied_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (mid, bid, text, reply_text, json.dumps(topics), 1 if escalate else 0, self.hotel_time, utc_now()),
                )
                conn.execute("DELETE FROM pending_messages WHERE message_id = ?", (mid,))
            self._record_decision(
                "MESSAGE_REPLY",
                f"Replied to {mid} (booking {bid}) topics={topics} escalate={escalate}",
            )
        except HotelAPIError as exc:
            if exc.status_code == 409:
                # Already replied on server (e.g. previous 504 actually succeeded) -> clear pending queue
                with db.connect() as conn:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO replied_messages (
                            message_id, booking_id, guest_text, reply_text, topics_json, escalate, hotel_time, replied_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (mid, bid, text, reply_text, json.dumps(topics), 1 if escalate else 0, self.hotel_time, utc_now()),
                    )
                    conn.execute("DELETE FROM pending_messages WHERE message_id = ?", (mid,))
            else:
                with db.connect() as conn:
                    conn.execute("UPDATE pending_messages SET attempts = attempts + 1 WHERE message_id = ?", (mid,))
                logger.warning("Will retry reply for message %s on next cycle: %s", mid, exc)

    async def _handle_notice(self, event_id: str, text: str, occurred_at: str | None) -> None:
        low = text.lower()
        analysis: dict[str, Any] = {"detected_actions": [], "rooms_mentioned": [], "floors_mentioned": []}

        # Extract any room numbers (e.g. 101-405) or floor mentions
        rooms_found = re.findall(r"\b([1-4]0[1-5])\b", text)
        floors_found = re.findall(r"\bfloor\s*([1-4])\b", low)
        analysis["rooms_mentioned"] = rooms_found
        analysis["floors_mentioned"] = floors_found

        # Detect cleaner/staff availability notice
        if any(k in low for k in ("cleaner", "housekeeping")) and any(k in low for k in ("sick", "ill", "off", "unavailable", "absent", "gone home", "only 1", "one cleaner")):
            self.cleaners_available_override = 1
            analysis["detected_actions"].append("Reduced active cleaner limit to 1")

        # Detect out-of-order rooms, floor closures, or inspector/vacate/move notices
        if any(
            k in low
            for k in (
                "out of order",
                "closed",
                "close",
                "unusable",
                "evacuate",
                "do not use",
                "broken",
                "leak",
                "flood",
                "power out",
                "no water",
                "no heating",
                "empty",
                "vacate",
                "clear",
                "inspector",
                "inspection",
                "stay that way",
                "need to be moved",
                "must be moved",
                "move guest",
            )
        ):
            # Parse optional timed window e.g. "at 17:15 and stay that way for one hour"
            unblock_at: int | None = None
            t_match = re.search(r"\b(\d{1,2}):(\d{2})\b", text)
            if t_match:
                start_min = int(t_match.group(1)) * 60 + int(t_match.group(2))
                if "one hour" in low or "1 hour" in low or "an hour" in low:
                    unblock_at = start_min + 60
                elif "two hour" in low or "2 hour" in low:
                    unblock_at = start_min + 120

            for rnum in rooms_found:
                self.blocked_rooms.add(rnum)
                if "clean" in low:
                    self.pending_notice_clean_rooms.add(rnum)
                if unblock_at is not None:
                    self.timed_unblock_min[rnum] = unblock_at
                analysis["detected_actions"].append(f"Blocked room {rnum} from new assignments")
                # Relocate any guest currently staying in that room to a suitable clean room!
                for r in self.rooms:
                    if str(r.get("room")) == rnum and r.get("occupied_by"):
                        occ = str(r["occupied_by"])
                        booking = self.bookings_by_id.get(occ) or next(
                            (
                                b
                                for b in self.bookings_by_id.values()
                                if (str(b.get("room") or "") == rnum or str(b.get("guest") or "") == occ)
                                and str(b.get("status") or "").lower() in ("staying", "checked_in", "arrived")
                            ),
                            None,
                        )
                        if not booking:
                            booking = {"booking_id": occ, "room_type": r.get("type", "double"), "step_free": str(r.get("floor")) == "1"}
                        if self.auto_pilot:
                            bid = str(booking["booking_id"])
                            new_room, _ = select_best_room(
                                booking,
                                self.rooms,
                                all_bookings=list(self.bookings_by_id.values()),
                                blocked_rooms=self.blocked_rooms,
                            )
                            if new_room:
                                await api_client.assign_room(bid, new_room["room"])
                                booking["room"] = str(new_room["room"])
                                r["occupied_by"] = None
                                new_room["occupied_by"] = bid
                                analysis["detected_actions"].append(f"Relocated guest {bid} from {rnum} -> {new_room['room']}")
            for fl in floors_found:
                for r in self.rooms:
                    if str(r.get("floor")) == fl:
                        self.blocked_rooms.add(str(r.get("room")))
                analysis["detected_actions"].append(f"Blocked floor {fl} from new assignments")

        with db.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO notices (event_id, text, occurred_at, status, analysis_json, received_at)
                VALUES (?, ?, ?, 'ACTIVE', ?, ?)
                """,
                (event_id, text, occurred_at, json.dumps(analysis), utc_now()),
            )

        # Also create a CRITICAL incident so the operator sees it immediately
        triage_incident(
            property_id="AZZURRO-MAIN",
            incident_type="hotel_notice",
            description=f"MID-DAY NOTICE: {text}",
            room_number=",".join(rooms_found),
            safety_concern=True,
            reported_hotel_time=occurred_at,
        )
        self._record_decision("NOTICE", f"Mid-day notice received: {text}", analysis)

    def _create_pending_decision(
        self,
        dedupe_key: str,
        priority: str,
        title: str,
        description: str,
        booking: dict[str, Any],
        requested_constraint: str = "",
        reserved_rooms: set[str] | None = None,
    ) -> None:
        suggestions = list_exchange_options(
            booking,
            self.rooms,
            self.bookings_by_id,
            blocked_rooms=self.blocked_rooms,
            reserved_rooms=reserved_rooms,
            failed_exchanges=self.failed_exchanges,
        )
        bid = str(booking.get("booking_id") or "")
        guest = str(booking.get("guest") or bid)
        cur_room = str(booking.get("room") or "")
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO pending_decisions (
                    dedupe_key, priority, title, description, booking_id, guest_name,
                    current_room, requested_constraint, suggested_actions_json, status, hotel_time, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?)
                ON CONFLICT(dedupe_key) DO UPDATE SET
                    description = excluded.description,
                    suggested_actions_json = excluded.suggested_actions_json,
                    hotel_time = excluded.hotel_time
                """,
                (
                    dedupe_key,
                    priority,
                    title,
                    description,
                    bid,
                    guest,
                    cur_room,
                    requested_constraint,
                    json.dumps(suggestions),
                    self.hotel_time,
                    utc_now(),
                ),
            )

    def _resolve_decisions_for_booking(self, booking_id: str, note: str) -> None:
        if not booking_id:
            return
        with db.connect() as conn:
            conn.execute(
                """
                UPDATE pending_decisions
                SET status = 'RESOLVED', resolution_note = ?, resolved_at = ?
                WHERE booking_id = ? AND status = 'OPEN'
                """,
                (note, utc_now(), str(booking_id)),
            )

    async def resolve_pending_decision(
        self,
        decision_id: int,
        action_type: str,
        target_room: str | None = None,
        swap_occupant_booking_id: str | None = None,
        swap_dest_room: str | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        with db.connect() as conn:
            row = conn.execute("SELECT * FROM pending_decisions WHERE id = ?", (decision_id,)).fetchone()
            if not row:
                raise ValueError(f"Decision {decision_id} not found")
            dec = dict(row)

        bid = str(dec.get("booking_id") or "")
        booking = self.bookings_by_id.get(bid)
        action_summary = note or action_type

        if action_type == "assign_room" and bid and target_room:
            await api_client.assign_room(bid, target_room)
            old_room = str((booking or {}).get("room") or "")
            if booking:
                booking["room"] = str(target_room)
                booking["status"] = "staying"
            for r in self.rooms:
                if old_room and str(r.get("room")) == old_room and str(r.get("occupied_by")) == bid:
                    r["occupied_by"] = None
                if str(r.get("room")) == str(target_room):
                    r["occupied_by"] = bid
            self.pending_upgrade_waitlist.pop(bid, None)
            action_summary = f"Operator assigned {bid} -> room {target_room}"
            self._record_decision("HUMAN_DECISION", action_summary)

        elif action_type == "exchange_and_assign" and swap_occupant_booking_id and swap_dest_room and target_room:
            await api_client.assign_room(swap_occupant_booking_id, swap_dest_room)
            occ_b = self.bookings_by_id.get(str(swap_occupant_booking_id))
            if occ_b:
                occ_b["room"] = str(swap_dest_room)
                occ_b["relocated_for_constraint"] = True
            for r in self.rooms:
                if str(r.get("room")) == str(target_room):
                    r["occupied_by"] = None
                    r["clean"] = False
                if str(r.get("room")) == str(swap_dest_room):
                    r["occupied_by"] = str(swap_occupant_booking_id)
            self.dirty_since_min[str(target_room)] = parse_hotel_minutes(self.hotel_time) or 360
            self.urgent_clean_rooms.add(str(target_room))
            if bid:
                self.waiting_for_floor1_room[bid] = str(target_room)
            try:
                await api_client.clean_room(str(target_room))
                self.inflight_clean_rooms[str(target_room)] = parse_hotel_minutes(self.hotel_time) or 360
            except HotelAPIError:
                pass
            action_summary = (
                f"Operator exchanged {swap_occupant_booking_id} ({target_room} -> {swap_dest_room}); "
                f"queued clean on {target_room} for {bid}"
            )
            self._record_decision("HUMAN_DECISION", action_summary)

        elif action_type == "agree_upgrade_wait" and bid:
            entry = self.pending_upgrade_waitlist.setdefault(
                bid,
                {
                    "booking_id": bid,
                    "guest": dec.get("guest_name") or bid,
                    "from_room": dec.get("current_room") or "",
                    "target_min_rank": 3,
                    "agreed": True,
                },
            )
            entry["agreed"] = True
            action_summary = f"Operator confirmed {bid} agreed to wait for next available bigger room"
            self._record_decision("HUMAN_DECISION", action_summary)

        elif action_type == "clean_room" and target_room:
            await api_client.clean_room(target_room)
            self.urgent_clean_rooms.add(str(target_room))
            if bid:
                self.waiting_for_floor1_room[bid] = str(target_room)
            action_summary = f"Operator dispatched cleaner to room {target_room} for {bid}"
            self._record_decision("HUMAN_DECISION", action_summary)

        with db.connect() as conn:
            conn.execute(
                """
                UPDATE pending_decisions
                SET status = 'RESOLVED', resolution_note = ?, resolved_at = ?
                WHERE id = ?
                """,
                (action_summary, utc_now(), decision_id),
            )
            updated = dict(conn.execute("SELECT * FROM pending_decisions WHERE id = ?", (decision_id,)).fetchone())
        updated["suggested_actions"] = json.loads(updated.pop("suggested_actions_json", "[]"))
        return updated

    async def _prepare_constrained_room(
        self,
        target_booking: dict[str, Any],
        reserved_rooms: set[str],
        problem_rooms: set[str],
        ht_min: int | None,
    ) -> str | None:
        """
        Ensure a strictly matching room becomes available for ANY constrained guest
        (step-free Floor 1, heights max_floor, street-noise min_floor, bigger/smaller size).
        1. Fastest: claim an unoccupied dirty / already-cleaning room matching all strict constraints.
        2. Exchange: relocate an unconstrained occupant to a clean room matching THEIR constraints,
           and dispatch cleaning on the vacated target room immediately.
        Returns the target room number being prepared, or None.
        """
        target_bid = str(target_booking.get("booking_id") or "")
        if not target_bid:
            return None

        existing_wait = self.waiting_for_floor1_room.get(target_bid)
        if existing_wait:
            room_obj = next((r for r in self.rooms if str(r.get("room")) == existing_wait), None)
            if room_obj and not room_obj.get("occupied_by") and existing_wait not in self.blocked_rooms:
                if not room_obj.get("clean", False):
                    self.urgent_clean_rooms.add(existing_wait)
                return existing_wait
            self.waiting_for_floor1_room.pop(target_bid, None)

        target_reqs = parse_booking_requirements(target_booking)
        excluded = {str(x) for x in (target_booking.get("excluded_rooms") or ())}
        claimed_wait_rooms = {r for bid_k, r in self.waiting_for_floor1_room.items() if bid_k != target_bid}

        # 1. Fastest option: an unoccupied dirty/cleaning room strictly satisfies target_booking
        dirty_candidates: list[tuple[int, str]] = []
        for r in self.rooms:
            rnum, floor, rtype = infer_room_meta(r)
            if r.get("occupied_by") or r.get("clean", False):
                continue
            if rnum in self.blocked_rooms or rnum in excluded or rnum in claimed_wait_rooms:
                continue
            rank = ROOM_TYPE_RANK.get(rtype, 1)
            if rank < target_reqs["strict_min_rank"]:
                continue
            if target_reqs["preferred_max_rank"] is not None and rank > int(target_reqs["preferred_max_rank"]):
                continue
            if target_reqs["step_free"] and floor != 1:
                continue
            if target_reqs["max_floor"] is not None and floor > target_reqs["max_floor"]:
                continue
            if target_reqs["min_floor"] is not None and floor < target_reqs["min_floor"]:
                continue
            # Prefer a room where a cleaner is already inside (finishes sooner!)
            dirty_candidates.append((0 if r.get("cleaner_inside") else 1, rnum))

        if dirty_candidates:
            dirty_candidates.sort(key=lambda x: x[0])
            chosen_rnum = dirty_candidates[0][1]
            self.urgent_clean_rooms.add(chosen_rnum)
            self.waiting_for_floor1_room[target_bid] = chosen_rnum
            self._record_decision(
                "RELOCATE",
                f"Prioritizing room {chosen_rnum} cleaning immediately for guest {target_booking.get('guest', target_bid)}",
            )
            return chosen_rnum

        # 2. All strict-matching rooms are occupied -> try exchange candidates (skipping 409-rejected pairs)
        for _attempt in range(3):
            candidate = find_room_exchange_candidate(
                target_booking,
                self.rooms,
                self.bookings_by_id,
                blocked_rooms=self.blocked_rooms,
                reserved_rooms=reserved_rooms | claimed_wait_rooms,
                problem_rooms=problem_rooms,
                allow_unknown_occupant=False,
                failed_exchanges=self.failed_exchanges,
            )
            if candidate is None and target_reqs["step_free"]:
                candidate = find_room_exchange_candidate(
                    target_booking,
                    self.rooms,
                    self.bookings_by_id,
                    blocked_rooms=self.blocked_rooms,
                    reserved_rooms=reserved_rooms | claimed_wait_rooms,
                    problem_rooms=problem_rooms,
                    allow_unknown_occupant=True,
                    floor1_only=True,
                    failed_exchanges=self.failed_exchanges,
                )
            if candidate is None:
                return None

            target_room, occ_booking, dest_room = candidate
            t_rnum = str(target_room["room"])
            occ_bid = str(occ_booking["booking_id"])
            dest_rnum = str(dest_room["room"])

            try:
                await api_client.assign_room(occ_bid, dest_rnum)
            except HotelAPIError as exc:
                self.failed_exchanges.add((occ_bid, dest_rnum))
                occ_booking.setdefault("excluded_rooms", set()).add(dest_rnum)
                logger.warning("Room exchange failed (%s -> %s): %s (trying next candidate)", occ_bid, dest_rnum, exc)
                continue

            occ_booking["room"] = dest_rnum
            occ_booking["relocated_for_accessibility"] = True
            occ_booking["relocated_for_constraint"] = True
            dest_room["occupied_by"] = occ_bid
            reserved_rooms.add(dest_rnum)

            target_room["occupied_by"] = None
            target_room["clean"] = False
            self.dirty_since_min.setdefault(t_rnum, ht_min or 360)
            self.urgent_clean_rooms.add(t_rnum)
            self.waiting_for_floor1_room[target_bid] = t_rnum

            self._record_decision(
                "RELOCATE",
                f"Exchanged guest {occ_booking.get('guest', occ_bid)} from {t_rnum} -> {dest_rnum} to satisfy requirements for guest {target_booking.get('guest', target_bid)}",
            )
            return t_rnum

        return None

    async def _relocate_floor1_for_guest(
        self,
        target_booking: dict[str, Any],
        reserved_rooms: set[str],
        problem_rooms: set[str],
        ht_min: int | None,
    ) -> str | None:
        return await self._prepare_constrained_room(target_booking, reserved_rooms, problem_rooms, ht_min)

    async def _refresh_bookings(self, ht_min: int | None) -> None:
        status_rank = {
            "expected": 1,
            "confirmed": 1,
            "arrived": 2,
            "waiting": 2,
            "staying": 3,
            "checked_in": 3,
            "checked_out": 4,
            "cancelled": 4,
        }
        all_raw_bookings: list[dict[str, Any]] = []
        page1_res = await api_client.get_bookings(page=1)
        all_raw_bookings.extend(page1_res.get("bookings", page1_res.get("data", [])))
        total_pages = int(page1_res.get("pages") or 1)
        for p in range(2, min(total_pages + 1, 25)):
            page_res = await api_client.get_bookings(page=p)
            all_raw_bookings.extend(page_res.get("bookings", page_res.get("data", [])))

        logger.info(
            "Refreshed /bookings: received %d records across %d page(s) (keys=%s)",
            len(all_raw_bookings),
            total_pages,
            list(page1_res.keys()),
        )
        for b in all_raw_bookings:
            bid = str(b.get("booking_id"))
            if bid:
                existing = self.bookings_by_id.get(bid, {})
                merged = {**existing, **b}
                if existing.get("room") and not b.get("room") and existing.get("status") != "checked_out":
                    merged["room"] = existing["room"]
                ex_st = str(existing.get("status") or "").lower()
                new_st = str(b.get("status") or "").lower()
                if status_rank.get(ex_st, 0) > status_rank.get(new_st, 0):
                    merged["status"] = existing["status"]
                self.bookings_by_id[bid] = merged
        self.last_bookings_poll_min = ht_min or 0

    async def _run_decisions(self, ht_min: int | None) -> None:
        # 0. Retry any pending replies that suffered transient 503/504 errors
        with db.connect() as conn:
            pending_msgs = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM pending_messages WHERE attempts < 10 ORDER BY created_at ASC"
                ).fetchall()
            ]
        for pm in pending_msgs:
            await self._send_pending_message(
                pm["message_id"],
                pm["booking_id"] or "",
                pm["guest_text"],
                pm["reply_text"],
                json.loads(pm["topics_json"]),
                bool(pm["escalate"]),
            )

        # Unblock timed notice rooms once window ends
        if ht_min is not None:
            for rnum, end_min in list(self.timed_unblock_min.items()):
                if ht_min >= end_min:
                    self.blocked_rooms.discard(rnum)
                    self.timed_unblock_min.pop(rnum, None)
                    self.pending_notice_clean_rooms.discard(rnum)
                    self._record_decision("NOTICE", f"Unblocked room {rnum} after inspection/hold window ended.")

        # Reconcile authoritative /rooms occupancy back into bookings_by_id
        occupied_map: dict[str, str] = {}
        rooms_by_num: dict[str, dict[str, Any]] = {}
        for r in self.rooms:
            rnum_key = str(r["room"])
            rooms_by_num[rnum_key] = r
            occ = r.get("occupied_by")
            if occ:
                occupied_map[str(occ)] = rnum_key
            if r.get("clean", False):
                self.urgent_clean_rooms.discard(rnum_key)

        for b in self.bookings_by_id.values():
            bid = str(b.get("booking_id") or "")
            guest = str(b.get("guest") or "")
            actual_room = occupied_map.get(bid) or occupied_map.get(guest)
            if actual_room:
                b["room"] = actual_room
                if str(b.get("status") or "").lower() in ("expected", "confirmed", "arrived", "waiting"):
                    b["status"] = "staying"

        # Detect rejected room assignments via authoritative /rooms state on the following cycle
        for bid, chk in list(self.pending_assign_checks.items()):
            b = self.bookings_by_id.get(bid)
            if not b or str(b.get("status") or "").lower() in ("checked_out", "cancelled", "left"):
                self.pending_assign_checks.pop(bid, None)
                self.waiting_for_floor1_room.pop(bid, None)
                continue
            guest = str(b.get("guest") or "")
            if bid in occupied_map or (guest and guest in occupied_map):
                self.pending_assign_checks.pop(bid, None)
                self.waiting_for_floor1_room.pop(bid, None)
                self._resolve_decisions_for_booking(bid, f"Guest seated in room {occupied_map.get(bid) or occupied_map.get(guest)}")
                continue
            tried_rnum = str(chk["room"])
            tried_room = rooms_by_num.get(tried_rnum)
            if tried_room and not tried_room.get("occupied_by"):
                self.pending_assign_checks.pop(bid, None)
                b["room"] = None
                b["status"] = "arrived"
                self.failed_assign_attempts.pop(bid, None)
                b.setdefault("excluded_rooms", set()).add(tried_rnum)

                tried_floor = int(chk["floor"])
                tried_rank = ROOM_TYPE_RANK.get(str(chk["rtype"]).lower(), 1)
                # NEVER downgrade to a smaller room rank than the one just rejected!
                b["min_rank_override"] = max(int(b.get("min_rank_override") or 1), tried_rank)

                if tried_floor == 1:
                    # Floor is already 1 -> MUST have failed because room was too small!
                    b["min_rank_override"] = max(int(b["min_rank_override"]), min(3, tried_rank + 1))
                    self._record_decision(
                        "REJECTION_DETECTED",
                        f"Floor 1 room {tried_rnum} rejected for {guest or bid}; increasing required size rank to {b['min_rank_override']}",
                    )
                elif tried_rank < 3 and not b.get("room_type"):
                    # Unknown metadata & single/double failed on upper floor -> try next size UP (e.g. family) BEFORE assuming step_free!
                    b["min_rank_override"] = max(int(b["min_rank_override"]), min(3, tried_rank + 1))
                    self._record_decision(
                        "REJECTION_DETECTED",
                        f"Upper-floor {chk['rtype']} {tried_rnum} rejected for unknown booking {guest or bid}; bumping min_rank_override={b['min_rank_override']} (prefers Floor 1 family first)",
                    )
                else:
                    # Family room failed on upper floor OR known room_type already met -> MUST be step_free=True (Floor 1)!
                    b["step_free"] = True
                    self._record_decision(
                        "REJECTION_DETECTED",
                        f"Upper-floor room {tried_rnum} rejected for {guest or bid}; promoted to step_free=True (Floor 1 required)",
                    )

        all_bookings = list(self.bookings_by_id.values())
        problem_rooms = get_problem_rooms("AZZURRO-MAIN")

        # Track rooms already reserved/assigned to active bookings not yet marked occupied in /rooms
        reserved_rooms: set[str] = set()
        for r in self.rooms:
            if r.get("occupied_by"):
                reserved_rooms.add(str(r["room"]))
        for b in all_bookings:
            st = str(b.get("status") or "").lower()
            if st in ("arrived", "staying", "checked_in") and b.get("room"):
                reserved_rooms.add(str(b["room"]))

        # 0b. Complete any pending constrained room transfers once the prepared target room is clean
        for wait_bid, target_rnum in list(self.waiting_for_floor1_room.items()):
            wait_b = self.bookings_by_id.get(wait_bid)
            if not wait_b or str(wait_b.get("status") or "").lower() in ("checked_out", "cancelled", "left"):
                self.waiting_for_floor1_room.pop(wait_bid, None)
                continue
            target_obj = rooms_by_num.get(target_rnum)
            if (
                target_obj
                and target_obj.get("clean", False)
                and not target_obj.get("occupied_by")
                and not target_obj.get("cleaner_inside", False)
                and target_rnum not in self.blocked_rooms
            ):
                cur_room = str(wait_b.get("room") or "")
                if cur_room == target_rnum:
                    self.waiting_for_floor1_room.pop(wait_bid, None)
                    continue
                try:
                    await api_client.assign_room(wait_bid, target_rnum)
                    if cur_room and cur_room in rooms_by_num:
                        rooms_by_num[cur_room]["occupied_by"] = None
                    wait_b["room"] = target_rnum
                    wait_b["status"] = "staying"
                    target_obj["occupied_by"] = wait_bid
                    reserved_rooms.add(target_rnum)
                    t_meta = infer_room_meta(target_obj)
                    self.pending_assign_checks[wait_bid] = {"room": target_rnum, "floor": t_meta[1], "rtype": t_meta[2]}
                    self.waiting_for_floor1_room.pop(wait_bid, None)
                    self.urgent_clean_rooms.discard(target_rnum)
                    self._record_decision(
                        "ASSIGN",
                        f"Seated guest {wait_b.get('guest', wait_bid)} in freshly prepared room {target_rnum}",
                    )
                except HotelAPIError as exc:
                    logger.warning("Failed delayed constrained transfer %s -> %s: %s", wait_bid, target_rnum, exc)

        # Keep prepared target rooms reserved so unconstrained arrivals don't snatch them
        for wait_bid, target_rnum in self.waiting_for_floor1_room.items():
            reserved_rooms.add(target_rnum)

        # 0c. Auto-upgrade guests on the waitlist who AGREED to move once a bigger clean room becomes free
        for w_bid, w_info in list(self.pending_upgrade_waitlist.items()):
            if not w_info.get("agreed"):
                continue
            wb = self.bookings_by_id.get(w_bid)
            if not wb or str(wb.get("status") or "").lower() in ("checked_out", "cancelled", "left"):
                self.pending_upgrade_waitlist.pop(w_bid, None)
                continue
            cur_rm = str(wb.get("room") or "")
            upgrade_room, _ = select_best_room(
                wb,
                self.rooms,
                all_bookings=all_bookings,
                blocked_rooms=self.blocked_rooms,
                reserved_rooms=reserved_rooms,
                problem_rooms=problem_rooms,
                strict_comments=True,
            )
            if upgrade_room and str(upgrade_room["room"]) != cur_rm:
                up_rnum = str(upgrade_room["room"])
                try:
                    await api_client.assign_room(w_bid, up_rnum)
                    if cur_rm and cur_rm in rooms_by_num:
                        rooms_by_num[cur_rm]["occupied_by"] = None
                    wb["room"] = up_rnum
                    wb["status"] = "staying"
                    upgrade_room["occupied_by"] = w_bid
                    reserved_rooms.add(up_rnum)
                    self.pending_upgrade_waitlist.pop(w_bid, None)
                    self._resolve_decisions_for_booking(w_bid, f"Auto-upgraded to {up_rnum}")
                    self._record_decision(
                        "UPGRADE_ASSIGN",
                        f"Promoted agreed waitlist guest {wb.get('guest', w_bid)} from {cur_rm} -> bigger room {up_rnum}",
                    )
                except HotelAPIError as exc:
                    logger.warning("Waitlist upgrade failed for %s -> %s: %s", w_bid, up_rnum, exc)

        # 1. Assign rooms to arrived guests FIRST (30 hotel min timeout!)
        arrived_unassigned = [
            b
            for b in all_bookings
            if str(b.get("status") or "").lower() in ("arrived", "waiting") and not b.get("room")
        ]
        # Sort strict/step_free and unknown_step_free first, then earliest arrival
        arrived_unassigned.sort(
            key=lambda b: (
                0 if (b.get("step_free") or "step_free" not in b or parse_booking_requirements(b)["has_strict_preference"]) else 1,
                b.get("arrived_at_min") or 9999,
            )
        )

        for b in arrived_unassigned:
            bid = str(b["booking_id"])
            arr_min = b.get("arrived_at_min")
            wait_elapsed = (ht_min - arr_min) if (ht_min is not None and arr_min is not None) else 0
            if ht_min is not None and arr_min is not None and wait_elapsed > 35:
                b["status"] = "left"
                continue
            if self.failed_assign_attempts.get(bid, 0) >= 2:
                continue

            best_room, reqs = select_best_room(
                b,
                self.rooms,
                all_bookings=all_bookings,
                blocked_rooms=self.blocked_rooms,
                reserved_rooms=reserved_rooms,
                problem_rooms=problem_rooms,
                strict_comments=True,
            )
            if not best_room and reqs["has_strict_preference"] and wait_elapsed < 22:
                prepared = await self._prepare_constrained_room(b, reserved_rooms, problem_rooms, ht_min)
                if prepared:
                    reserved_rooms.add(prepared)
                    continue
            if not best_room and not reqs["step_free"]:
                self.waiting_for_floor1_room.pop(bid, None)
                # Fallback to best non-strict clean room so guest gets a bed before 30-minute walkout
                best_room, reqs = select_best_room(
                    b,
                    self.rooms,
                    all_bookings=all_bookings,
                    blocked_rooms=self.blocked_rooms,
                    reserved_rooms=reserved_rooms,
                    problem_rooms=problem_rooms,
                    strict_comments=False,
                )

            if best_room:
                rnum = str(best_room["room"])
                r_meta = infer_room_meta(best_room)
                try:
                    await api_client.assign_room(bid, rnum)
                    b["room"] = rnum
                    b["status"] = "staying"
                    best_room["occupied_by"] = bid
                    reserved_rooms.add(rnum)
                    self.pending_assign_checks[bid] = {"room": rnum, "floor": r_meta[1], "rtype": r_meta[2]}
                    self.failed_assign_attempts.pop(bid, None)
                    self._record_decision(
                        "ASSIGN",
                        f"Assigned room {rnum} to arriving guest {b.get('guest', bid)} (step_free={reqs['step_free']}, unknown_meta={reqs['unknown_step_free']})",
                    )
                except HotelAPIError as exc:
                    if exc.status_code == 409:
                        self.failed_assign_attempts[bid] = self.failed_assign_attempts.get(bid, 0) + 1
                        logger.warning("Assign 409 for %s -> %s (attempt %d): %s", bid, rnum, self.failed_assign_attempts[bid], exc)
                    else:
                        logger.error("Failed to assign room %s to %s: %s", rnum, bid, exc)
            else:
                logger.warning("No suitable clean room currently available for arrived guest %s", bid)
                self._create_pending_decision(
                    dedupe_key=f"arrival-blocked-{bid}",
                    priority="CRITICAL",
                    title=f"Arriving Guest Waiting: {b.get('guest', bid)}",
                    description=(
                        f"Guest {b.get('guest', bid)} (booked={b.get('room_type') or 'unknown'}, step_free={reqs['step_free']}, "
                        f"comment='{b.get('comment') or ''}') could not be automatically seated in a suitable clean room. "
                        f"Select a room or execute an exchange below before the 30-minute timeout."
                    ),
                    booking=b,
                    requested_constraint=b.get("comment") or f"step_free={reqs['step_free']}, min_rank={reqs['strict_min_rank']}",
                    reserved_rooms=reserved_rooms,
                )

        # 2. Dispatch cleaning for dirty unoccupied rooms (max 2 cleaners, 4h SLA)
        rooms_to_clean = select_rooms_to_clean(
            self.rooms,
            self.dirty_since_min,
            all_bookings,
            ht_min,
            set(self.inflight_clean_rooms.keys()),
            available_cleaners_override=self.cleaners_available_override,
            priority_rooms=self.pending_notice_clean_rooms | self.urgent_clean_rooms,
        )
        for room in rooms_to_clean:
            rnum = str(room["room"])
            if room.get("occupied_by"):
                continue  # Double safety check
            try:
                await api_client.clean_room(rnum)
                self.inflight_clean_rooms[rnum] = ht_min or 360
                room["cleaner_inside"] = True
                create_housekeeping_task(
                    property_id="AZZURRO-MAIN",
                    room_number=rnum,
                    cleaner_id="cleaner-1" if len(self.inflight_clean_rooms) == 1 else "cleaner-2",
                    activities=["Full checkout sanitization", "Change linens", "Inspect drains & amenities"],
                    dirty_since_hotel_time=self.hotel_time,
                    dispatched_via_api=True,
                )
                self._record_decision("CLEAN", f"Dispatched cleaner to room {rnum}")
            except HotelAPIError as exc:
                logger.error("Failed to dispatch cleaner to room %s: %s", rnum, exc)

        # 3. Dispatch 1 repair person if idle and queued maintenance requests exist
        if not self.inflight_repair_rooms:
            with db.connect() as conn:
                next_job = conn.execute(
                    """
                    SELECT * FROM maintenance_requests
                    WHERE property_id = 'AZZURRO-MAIN' AND status = 'QUEUED'
                    ORDER BY CASE priority WHEN 'CRITICAL' THEN 1 WHEN 'HIGH' THEN 2 ELSE 3 END ASC, id ASC
                    LIMIT 1
                    """
                ).fetchone()
            if next_job and str(next_job["room_number"]).isdigit():
                rnum = str(next_job["room_number"])
                try:
                    await api_client.repair_room(rnum)
                    self.inflight_repair_rooms[rnum] = ht_min or 360
                    with db.connect() as conn:
                        conn.execute(
                            "UPDATE maintenance_requests SET status = 'IN_PROGRESS', dispatched_via_api = 1 WHERE id = ?",
                            (next_job["id"],),
                        )
                    self._record_decision("REPAIR", f"Dispatched repair person to room {rnum}: {next_job['issue'][:80]}")
                except HotelAPIError as exc:
                    if exc.status_code == 409:
                        logger.info("Repair person busy (will auto-retry queued room %s): %s", rnum, exc)
                    else:
                        logger.error("Failed to dispatch repair to room %s: %s", rnum, exc)

    def get_snapshot(self) -> dict[str, Any]:
        with db.connect() as conn:
            notices = [dict(r) for r in conn.execute("SELECT * FROM notices ORDER BY id DESC LIMIT 20").fetchall()]
            for n in notices:
                n["analysis"] = json.loads(n.pop("analysis_json", "{}"))
            replied = [dict(r) for r in conn.execute("SELECT * FROM replied_messages ORDER BY replied_at DESC LIMIT 50").fetchall()]
            for m in replied:
                m["topics"] = json.loads(m.pop("topics_json", "[]"))
                m["escalate"] = bool(m["escalate"])
            events = [dict(r) for r in conn.execute("SELECT * FROM processed_events ORDER BY rowid DESC LIMIT 60").fetchall()]
            for e in events:
                e["data"] = json.loads(e.pop("data_json", "{}"))
            pending_decisions = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM pending_decisions ORDER BY CASE status WHEN 'OPEN' THEN 0 ELSE 1 END ASC, id DESC LIMIT 30"
                ).fetchall()
            ]
            for d in pending_decisions:
                d["suggested_actions"] = json.loads(d.pop("suggested_actions_json", "[]"))

        return {
            "mode": api_client.mode,
            "auto_pilot": self.auto_pilot,
            "api_reachable": api_client.api_reachable,
            "simulation_running": self.simulation_running,
            "simulation_finished": self.simulation_finished,
            "hotel_time": self.hotel_time,
            "last_sync_at": self.last_sync_at,
            "last_error": self.last_error or api_client.last_error,
            "blocked_rooms": sorted(self.blocked_rooms),
            "rooms": self.rooms,
            "bookings": list(self.bookings_by_id.values()),
            "recent_events": events,
            "notices": notices,
            "replied_messages": replied,
            "decisions": self.decisions_log[:50],
            "pending_decisions": pending_decisions,
            "upgrade_waitlist": list(self.pending_upgrade_waitlist.values()),
        }


automation_engine = AutomationEngine()
