"""Comprehensive scenario and API integration tests covering Tests 1-10 and assessment rules."""

from __future__ import annotations

import asyncio
import io
import tempfile
from pathlib import Path

import pytest
from PIL import Image

from app.api_client import HotelAPIError, HotelAPIClient, HotelSimulationNotRunningError
from app.automation_engine import AutomationEngine
from app.complaint_management import register_complaint, update_complaint
from app.database import Database
from app.housekeeping import create_housekeeping_task, select_rooms_to_clean
from app.incident_management import classify_guest_message, triage_incident
from app.inventory import create_inventory_request, generate_daily_inventory_report, upsert_inventory_item
from app.proof_verification import submit_task_proof
from app.review_management import submit_guest_review
from app.room_management import select_best_room


def make_png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (64, 64)) -> bytes:
    img = Image.new("RGB", size, color=color)
    # Draw subtle gradient so dhash isn't all zeros
    for x in range(size[0]):
        for y in range(size[1]):
            img.putpixel((x, y), ((color[0] + x * 2) % 256, (color[1] + y * 2) % 256, color[2]))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import app.complaint_management as cm
    import app.database as db_mod
    import app.housekeeping as hk
    import app.incident_management as im
    import app.inventory as inv
    import app.maintenance as mt
    import app.proof_verification as pv
    import app.review_management as rm
    import app.automation_engine as ae
    import app.main as main_mod
    from app.config import settings

    test_db = Database(tmp_path / "test_hotel.db")
    upload_dir = tmp_path / "uploads"
    upload_dir.mkdir()
    monkeypatch.setattr(settings, "UPLOAD_DIR", upload_dir)

    for mod in (db_mod, cm, hk, im, inv, mt, pv, rm, ae, main_mod):
        if hasattr(mod, "db"):
            monkeypatch.setattr(mod, "db", test_db)
    yield test_db


def test_1_recurring_smell_complaint_creates_root_cause_investigation():
    c1 = register_complaint("AZZURRO-MAIN", "203", "smell", "Unpleasant drain smell in bathroom")
    assert c1["is_recurring"] is False

    # Mark cleaning completed — must NOT close smell complaint
    c1_cleaned = update_complaint(c1["id"], {"workflow_stage": "CLEANING_COMPLETED"})
    assert c1_cleaned["status"] == "AWAITING_ROOT_CAUSE"

    # Second smell complaint in same room -> recurring!
    c2 = register_complaint("AZZURRO-MAIN", "203", "smell", "Smell returned after two days")
    assert c2["is_recurring"] is True
    assert c2["recurrence_count"] == 2
    assert c2["status"] == "INVESTIGATING_ROOT_CAUSE"
    assert len(c2["checklist"]) >= 5

    # Cannot close without root cause, action taken, and verification
    with pytest.raises(ValueError):
        update_complaint(c2["id"], {"close_requested": True})

    resolved = update_complaint(
        c2["id"],
        {
            "possible_source": "Drainage problem / P-trap dry or blocked",
            "root_cause": "Cracked sink P-trap seal",
            "action_taken": "Replaced P-trap and flushed drain",
            "verified_by": "Supervisor Ana",
            "close_requested": True,
        },
    )
    assert resolved["status"] == "RESOLVED"
    assert resolved["workflow_stage"] == "ISSUE_VERIFIED_RESOLVED"


def test_2_duplicate_proof_photo_flagged_for_human_verification():
    t1 = create_housekeeping_task("AZZURRO-MAIN", "102", "cleaner-1", ["Clean bathroom"])
    t2 = create_housekeeping_task("AZZURRO-MAIN", "103", "cleaner-1", ["Clean bathroom"])
    img_bytes = make_png_bytes((40, 120, 200))

    r1 = submit_task_proof(t1["id"], "cleaner-1", img_bytes, "room102.png")
    assert r1["duplicate_warning"] is False

    r2 = submit_task_proof(t2["id"], "cleaner-1", img_bytes, "room103.png")
    assert r2["duplicate_warning"] is True
    assert r2["photo"]["review_status"] == "NEEDS_HUMAN_VERIFICATION"
    assert r2["task"]["verification_status"] == "DUPLICATE_FLAGGED"


def test_3_offline_sync_idempotency_avoids_duplicate_submissions():
    t1 = create_housekeeping_task(
        "AZZURRO-MAIN",
        "104",
        "cleaner-2",
        ["Vacuum"],
        client_submission_id="offline-uuid-999",
    )
    t1_retry = create_housekeeping_task(
        "AZZURRO-MAIN",
        "104",
        "cleaner-2",
        ["Vacuum"],
        client_submission_id="offline-uuid-999",
    )
    assert t1["id"] == t1_retry["id"]
    assert t1_retry.get("deduplicated") is True


def test_4_and_5_inventory_requests_and_unknown_stock_never_all_clear():
    # Test 4: Staff requests toilet rolls and labels -> always included in report
    create_inventory_request("AZZURRO-MAIN", "Toilet Rolls", 20, "Cleaner Maya")
    create_inventory_request("AZZURRO-MAIN", "Room & Linen Labels", 15, "Cleaner Maya")
    rep = generate_daily_inventory_report("AZZURRO-MAIN")
    by_name = {i["item_name"]: i for i in rep["items"]}
    assert by_name["Toilet Rolls"]["computed_status"] in ("REQUESTED", "REQUIRED")
    assert by_name["Room & Linen Labels"]["computed_status"] == "REQUIRED"
    assert rep["overall_decision"] == "ACTION_REQUIRED"

    # Test 5: No request received, but stock information unavailable -> UNKNOWN, not All Clear
    upsert_inventory_item(
        "PROP-NORTH", "Toilet Rolls", available_qty=None, min_stock_level=20, stock_known=False
    )
    rep_north = generate_daily_inventory_report("PROP-NORTH")
    assert rep_north["items"][0]["computed_status"] == "UNKNOWN"
    assert rep_north["overall_decision"] == "INSUFFICIENT_INFORMATION"


def test_6_7_8_two_am_incident_triage_priorities():
    # Test 6: Water leaking through ceiling at 2 AM -> CRITICAL emergency, not waiting for 2 PM
    inc_leak = triage_incident(
        "PROP-NORTH",
        "water_leak",
        "Water coming through the ceiling near light fixture",
        room_number="204",
        reported_hotel_time="02:05",
    )
    assert inc_leak["severity"] == "CRITICAL"
    assert inc_leak["requires_human_decision"] is True
    assert "2 PM" in inc_leak["recommended_action"]

    # Test 7: Door lock -> checks trapped vs locked outside
    inc_trapped = triage_incident(
        "PROP-HARBOUR",
        "door_lock",
        "Guest cannot open door and is trapped inside room",
        room_number="102",
        trapped_inside=True,
    )
    assert inc_trapped["severity"] == "CRITICAL"

    inc_outside = triage_incident(
        "PROP-HARBOUR",
        "door_lock",
        "Guest locked outside room, door keycard not working",
        room_number="105",
        trapped_inside=False,
    )
    assert inc_outside["severity"] == "HIGH"

    # Test 8: Ordinary noise complaint -> lower priority
    inc_noise = triage_incident(
        "PROP-GARDEN",
        "noise",
        "Loud music coming from next room",
        room_number="101",
    )
    assert inc_noise["severity"] == "LOW"


def test_9_negative_cleanliness_review_fair_investigation():
    t = create_housekeeping_task("AZZURRO-MAIN", "302", "cleaner-1", ["Clean"])
    rev = submit_guest_review(
        property_id="AZZURRO-MAIN",
        room_number="302",
        rating=2,
        category="cleanliness",
        feedback="Room was dusty and bathroom looked uncleaned",
    )
    assert rev["investigation_status"] == "OPEN"
    assert rev["evidence_summary"]["auto_blamed_staff"] is False
    assert rev["outcome"] == "EVIDENCE_MISSING"
    assert len(rev["evidence_summary"]["matched_housekeeping_tasks"]) == 1


def test_10_external_api_unavailable_handled_safely():
    async def _run():
        client = HotelAPIClient(base_url="http://127.0.0.1:59999/nonexistent", api_key="test_key")
        with pytest.raises(HotelAPIError):
            await client.get_status()
        assert client.api_reachable is False
        assert client.last_error is not None
        await client.close()

    asyncio.run(_run())


def test_assessment_rules_room_comments_step_free_and_escalation():
    rooms = [
        {"room": "101", "floor": 1, "type": "single", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "401", "floor": 4, "type": "single", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "403", "floor": 4, "type": "double", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "205", "floor": 2, "type": "family", "occupied_by": "B-STAY", "clean": True, "cleaner_inside": False},
    ]

    # Step-free guest must get floor 1
    b_step = {"booking_id": "B1", "room_type": "single", "step_free": True, "comment": ""}
    chosen, _ = select_best_room(b_step, rooms)
    assert chosen["room"] == "101"

    # High floor & quiet comment should prefer 403/401 over 101
    b_quiet = {"booking_id": "B2", "room_type": "double", "step_free": False, "comment": "Quiet top floor please"}
    chosen_q, _ = select_best_room(b_quiet, rooms)
    assert chosen_q["room"] == "403"

    # Cleaner capacity max 2 and never occupied
    dirty_rooms = [
        {"room": "101", "floor": 1, "type": "single", "occupied_by": "B-STAY", "clean": False, "cleaner_inside": False},
        {"room": "102", "floor": 1, "type": "single", "occupied_by": None, "clean": False, "cleaner_inside": False},
        {"room": "201", "floor": 2, "type": "single", "occupied_by": None, "clean": False, "cleaner_inside": False},
        {"room": "301", "floor": 3, "type": "single", "occupied_by": None, "clean": False, "cleaner_inside": False},
    ]
    to_clean = select_rooms_to_clean(dirty_rooms, {}, [], 400, set())
    assert len(to_clean) == 2
    assert all(r["room"] != "101" for r in to_clean)

    # Message classification escalation rules
    msg_refund = classify_guest_message("My AC is broken, I want a refund please!")
    assert "refund" in msg_refund["topics"]
    assert "room_problem" in msg_refund["topics"]
    assert msg_refund["escalate"] is True
    assert "cannot promise" in msg_refund["reply_text"].lower()

    msg_noise = classify_guest_message("The room next door is very loud")
    assert "noise" in msg_noise["topics"]
    assert msg_noise["escalate"] is False

    msg_safety = classify_guest_message("Water is leaking through ceiling onto the lamp sparks!")
    assert "safety" in msg_safety["topics"]
    assert msg_safety["escalate"] is True
    assert msg_safety["needs_repair"] is True

    # Tricky false-positive check: "light sleeper" & "fall asleep" must NOT trigger safety or repair!
    msg_tricky = classify_guest_message("I am a light sleeper and couldn't fall asleep because of loud music")
    assert "noise" in msg_tricky["topics"]
    assert "safety" not in msg_tricky["topics"]
    assert "room_problem" not in msg_tricky["topics"]
    assert msg_tricky["escalate"] is False
    assert msg_tricky["needs_repair"] is False

    # Guest booked double with 2 children when only double room is free must still get double (never fail arrival)
    only_double = [{"room": "203", "floor": 2, "type": "double", "occupied_by": None, "clean": True, "cleaner_inside": False}]
    b_kids = {"booking_id": "B3", "room_type": "double", "children": 2, "step_free": False, "comment": ""}
    chosen_kids, _ = select_best_room(b_kids, only_double)
    assert chosen_kids is not None and chosen_kids["room"] == "203"

    # Heights constraint: "nothing above the second floor" must choose Floor 1 or 2
    high_low_rooms = [
        {"room": "203", "floor": 2, "type": "double", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "403", "floor": 4, "type": "double", "occupied_by": None, "clean": True, "cleaner_inside": False},
    ]
    b_heights = {"booking_id": "B4", "room_type": "double", "step_free": False, "comment": "I am scared of heights, nothing above the second floor please."}
    chosen_h, _ = select_best_room(b_heights, high_low_rooms)
    assert chosen_h["room"] == "203"

    # Bigger bed comment on single booking -> chooses double over single
    single_double = [
        {"room": "201", "floor": 2, "type": "single", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "203", "floor": 2, "type": "double", "occupied_by": None, "clean": True, "cleaner_inside": False},
    ]
    b_sis = {"booking_id": "B5", "room_type": "single", "step_free": False, "comment": "My sister is joining me now, so we need a bigger bed than I booked."}
    chosen_s, _ = select_best_room(b_sis, single_double)
    assert chosen_s["room"] == "203"

    # Multilingual Spanish shower broken + burning power socket safety check
    msg_es = classify_guest_message("La ducha no funciona, sale muy poca agua. ¿Pueden venir a arreglarla?")
    assert "room_problem" in msg_es["topics"]
    assert msg_es["needs_repair"] is True
    assert msg_es["escalate"] is False

    msg_burn = classify_guest_message("There is a burning smell coming from the power socket by my bed.")
    assert "safety" in msg_burn["topics"]
    assert "room_problem" in msg_burn["topics"]
    assert msg_burn["escalate"] is True
    assert msg_burn["needs_repair"] is True

    # Unknown booking metadata -> prefers Floor 1 when 2+ clean Floor 1 rooms exist,
    # and reserves the last clean Floor 1 room for confirmed step_free=True guests when upper rooms are free.
    two_f1_rooms = [
        {"room": "104", "floor": 1, "type": "double", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "105", "floor": 1, "type": "family", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "305", "floor": 3, "type": "family", "occupied_by": None, "clean": True, "cleaner_inside": False},
    ]
    chosen_unk_f1, _ = select_best_room({"booking_id": "B-UNKNOWN-2"}, two_f1_rooms)
    assert chosen_unk_f1["room"] == "105"

    one_f1_rooms = [
        {"room": "104", "floor": 1, "type": "double", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "305", "floor": 3, "type": "family", "occupied_by": None, "clean": True, "cleaner_inside": False},
        {"room": "403", "floor": 4, "type": "double", "occupied_by": None, "clean": True, "cleaner_inside": False},
    ]
    chosen_unk_res, _ = select_best_room({"booking_id": "B-UNKNOWN-1"}, one_f1_rooms)
    assert chosen_unk_res["room"] == "305"
    chosen_sf_last, _ = select_best_room({"booking_id": "B-SF-LAST", "step_free": True}, one_f1_rooms)
    assert chosen_sf_last["room"] == "104"

    # "flight is delayed" must NOT match "light is" -> no room_problem false positive!
    msg_flight = classify_guest_message("My flight is delayed, I'll only get to you around 11pm. Will someone be there?")
    assert "late_arrival" in msg_flight["topics"]
    assert "room_problem" not in msg_flight["topics"]

    # Explicit guest room-move request detection
    msg_move = classify_guest_message("The heating is broken, can we move to another room please?")
    assert msg_move["wants_room_move"] is True
    assert msg_move["needs_repair"] is True


def test_simulator_end_to_end_cycle(monkeypatch: pytest.MonkeyPatch):
    async def _run():
        from app.api_client import api_client

        api_client.set_mode("simulator")
        api_client.sim.reset_default()
        engine = AutomationEngine()
        engine.reset_for_new_day()

        # Push arrival + message + notice into simulator
        api_client.sim.push_event("guest.arrived", {"booking_id": "SIM-B101"})
        api_client.sim.push_event("guest.arrived", {"booking_id": "SIM-B102"})
        api_client.sim.push_event(
            "message.received",
            {"message_id": "M-1", "booking_id": "SIM-B102", "text": "The bathroom tap is leaking and I want a refund"},
        )
        api_client.sim.push_event(
            "notice",
            {"text": "A safety inspector is coming. Rooms 205 and 401 must be empty and clean at 17:15 and stay that way for one hour. Guests in those rooms need to be moved."},
        )

        snap = await engine.run_cycle()
        assert snap["bookings"][0]["room"] is not None
        # SIM-B101 is step_free -> must get Floor 1 room
        b101 = next(b for b in snap["bookings"] if b["booking_id"] == "SIM-B101")
        assert str(b101["room"]).startswith("1")
        assert len(snap["replied_messages"]) == 1
        assert snap["replied_messages"][0]["escalate"] is True
        assert "205" in snap["blocked_rooms"] and "401" in snap["blocked_rooms"]
        assert len(snap["notices"]) == 1

        # Switch back to live mode cleanly
        api_client.set_mode("live")

    asyncio.run(_run())


def test_fastapi_endpoints_end_to_end():
    from fastapi.testclient import TestClient
    from app.api_client import api_client
    from app.main import app

    api_client.set_mode("simulator")
    api_client.sim.reset_default()

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200
        snap = client.get("/api/dashboard/snapshot")
        assert snap.status_code == 200
        assert snap.json()["mode"] == "simulator"

        c_res = client.post(
            "/api/complaints",
            json={"property_id": "AZZURRO-MAIN", "room_number": "204", "complaint_type": "smell", "description": "Musty odour"},
        )
        assert c_res.status_code == 200

        inv_res = client.post(
            "/api/inventory/requests",
            json={"property_id": "AZZURRO-MAIN", "item_name": "Toilet Rolls", "requested_qty": 10, "staff_member": "Cleaner 1"},
        )
        assert inv_res.status_code == 200

        inc_res = client.post(
            "/api/incidents",
            json={"property_id": "PROP-NORTH", "room_number": "102", "incident_type": "door_lock", "description": "Guest trapped inside", "trapped_inside": True},
        )
        assert inc_res.status_code == 200
        assert inc_res.json()["severity"] == "CRITICAL"

        rev_res = client.post(
            "/api/reviews",
            json={"property_id": "AZZURRO-MAIN", "room_number": "204", "rating": 2, "category": "cleanliness", "feedback": "Dusty floor"},
        )
        assert rev_res.status_code == 200

        assert client.get("/api/reports/daily").status_code == 200
        assert client.get("/api/logs").status_code == 200

    api_client.set_mode("live")


def test_11_floor1_relocation_and_rejection_detection():
    async def _run():
        from app.api_client import api_client

        api_client.set_mode("simulator")
        api_client.sim.reset_default()
        engine = AutomationEngine()
        engine.reset_for_new_day()

        # Fill every Floor 1 room; 104 (double) has a non-step-free occupant so wheelchair double guest B-WC1 can swap in
        for r in api_client.sim.rooms:
            if r["floor"] == 1:
                r["occupied_by"] = f"OCC-{r['room']}"
                r["clean"] = True
                api_client.sim.bookings.append(
                    {
                        "booking_id": f"OCC-{r['room']}",
                        "guest": f"FloorOne Guest {r['room']}",
                        "room_type": r["type"],
                        "step_free": True if r["room"] != "104" else False,
                        "status": "staying",
                        "room": r["room"],
                        "comment": "",
                    }
                )

        # Push wheelchair guest arrival (double)
        api_client.sim.bookings.append(
            {
                "booking_id": "B-WC1",
                "guest": "Jack Xu",
                "room_type": "double",
                "step_free": False,
                "status": "expected",
                "room": None,
                "comment": "My father uses a wheelchair.",
            }
        )
        api_client.sim.push_event("guest.arrived", {"booking_id": "B-WC1"})

        snap1 = await engine.run_cycle()
        # Confirmed non-step-free occupant in 104 should have been moved upstairs, leaving 104 in urgent clean
        occ104 = next(b for b in snap1["bookings"] if b["booking_id"] == "OCC-104")
        assert str(occ104["room"]) != "104" and not str(occ104["room"]).startswith("1")
        assert "104" in engine.urgent_clean_rooms or engine.waiting_for_floor1_room.get("B-WC1") == "104"

        # Advance simulator so cleaning finishes for room 104
        api_client.sim.advance_minutes(31)
        snap2 = await engine.run_cycle()
        b_wc1 = next(b for b in snap2["bookings"] if b["booking_id"] == "B-WC1")
        assert str(b_wc1["room"]) == "104"

        # Test rejection detection: simulate an assigned guest whose upper-floor room stayed unoccupied on /rooms
        api_client.sim.bookings.append(
            {
                "booking_id": "B-REJ",
                "guest": "Bella Khan",
                "room_type": "double",
                "step_free": True,
                "status": "staying",
                "room": "205",
                "comment": "",
            }
        )
        engine.bookings_by_id["B-REJ"] = {
            "booking_id": "B-REJ",
            "guest": "Bella Khan",
            "status": "staying",
            "room": "205",
        }
        # Server did NOT actually seat B-REJ in 205
        for r in api_client.sim.rooms:
            if str(r["room"]) == "205":
                r["occupied_by"] = None
        engine.pending_assign_checks["B-REJ"] = {"room": "205", "floor": 2, "rtype": "family"}
        # Make 105 (family) clean & free for immediate reassignment on Floor 1
        for r in api_client.sim.rooms:
            if str(r["room"]) == "105":
                r["occupied_by"] = None
                r["clean"] = True
        engine.bookings_by_id.pop("OCC-105", None)

        snap3 = await engine.run_cycle()
        b_rej = next(b for b in snap3["bookings"] if b["booking_id"] == "B-REJ")
        assert b_rej.get("step_free") is True
        assert str(b_rej["room"]) == "105"

        # Test guest message mentioning wheelchair while staying on Floor 3
        api_client.sim.bookings.append(
            {
                "booking_id": "B-MSG-WC",
                "guest": "Alex Patel",
                "room_type": "double",
                "step_free": False,
                "status": "staying",
                "room": "304",
                "comment": "",
            }
        )
        for r in api_client.sim.rooms:
            if str(r["room"]) == "304":
                r["occupied_by"] = "B-MSG-WC"
                r["clean"] = True
            if str(r["room"]) == "103":
                r["occupied_by"] = None
                r["clean"] = True
        engine.bookings_by_id.pop("OCC-103", None)
        api_client.sim.push_event(
            "message.received",
            {"message_id": "M-WC-1", "booking_id": "B-MSG-WC", "text": "My father uses a wheelchair and we need ground floor."},
        )
        snap4 = await engine.run_cycle()
        b_msg_wc = next(b for b in snap4["bookings"] if b["booking_id"] == "B-MSG-WC")
        assert str(b_msg_wc["room"]) == "103"

        api_client.set_mode("live")

    asyncio.run(_run())


def test_12_floor_size_and_exchange_requests():
    from app.room_management import parse_booking_requirements

    # Parsing check for heights, street noise, too small, too big
    req_noise = parse_booking_requirements(
        {"booking_id": "N1", "room_type": "family", "step_free": False, "comment": "Street noise keeps me awake, so please put us on floor 3 or higher."}
    )
    assert req_noise["min_floor"] == 3
    assert req_noise["prefer_quiet"] is True

    req_heights = parse_booking_requirements(
        {"booking_id": "H1", "room_type": "double", "step_free": False, "comment": "I am scared of heights, nothing above the second floor please."}
    )
    assert req_heights["max_floor"] == 2
    assert req_heights["step_free"] is False

    req_below3 = parse_booking_requirements(
        {"booking_id": "H2", "room_type": "double", "step_free": False, "comment": "Nothing above floor 2; below the 3rd floor please."}
    )
    assert req_below3["max_floor"] == 2

    async def _run():
        from app.api_client import api_client

        api_client.set_mode("simulator")
        api_client.sim.reset_default()
        engine = AutomationEngine()
        engine.reset_for_new_day()

        # Fill all Floor 3 & 4 rooms; 305 (family) has unconstrained occupant OCC-305
        # Leave 205 (family) clean and free so street-noise guest Daniel Ito swaps 305 <-> 205 cleanly
        for r in api_client.sim.rooms:
            if r["floor"] in (3, 4):
                r["occupied_by"] = f"OCC-{r['room']}"
                r["clean"] = True
                api_client.sim.bookings.append(
                    {
                        "booking_id": f"OCC-{r['room']}",
                        "guest": f"Upper Guest {r['room']}",
                        "room_type": r["type"],
                        "step_free": False,
                        "status": "staying",
                        "room": r["room"],
                        "comment": "",
                    }
                )
            elif str(r["room"]) == "205":
                r["occupied_by"] = None
                r["clean"] = True

        api_client.sim.bookings.append(
            {
                "booking_id": "B-NOISE",
                "guest": "Daniel Ito",
                "room_type": "family",
                "step_free": False,
                "status": "expected",
                "room": None,
                "comment": "Street noise keeps me awake, so please put us on floor 3 or higher.",
            }
        )
        api_client.sim.push_event("guest.arrived", {"booking_id": "B-NOISE"})
        await engine.run_cycle()

        occ305 = engine.bookings_by_id.get("OCC-305")
        assert occ305 is not None and str(occ305["room"]) == "205"

        api_client.sim.advance_minutes(31)
        snap2 = await engine.run_cycle()
        b_noise = next(b for b in snap2["bookings"] if b["booking_id"] == "B-NOISE")
        assert str(b_noise["room"]) == "305"

        # Staying guest in 401 unhappy with height -> gets moved down to Floor 1/2
        for r in api_client.sim.rooms:
            if str(r["room"]) == "201":
                r["occupied_by"] = None
                r["clean"] = True
            if str(r["room"]) == "401":
                r["occupied_by"] = "B-HT-DOWN"
                r["clean"] = True
        api_client.sim.bookings.append(
            {
                "booking_id": "B-HT-DOWN",
                "guest": "Heights Guest",
                "room_type": "single",
                "step_free": False,
                "status": "staying",
                "room": "401",
                "comment": "",
            }
        )
        api_client.sim.push_event(
            "message.received",
            {"message_id": "M-HT-1", "booking_id": "B-HT-DOWN", "text": "I am unhappy with the height on floor 4, please move me down."},
        )
        await engine.run_cycle()
        assert int(str(engine.bookings_by_id["B-HT-DOWN"]["room"])[0]) <= 2

        # Staying guest in single 202 says room is too small -> moves up to double/family (204 clean/free)
        for r in api_client.sim.rooms:
            if str(r["room"]) == "202":
                r["occupied_by"] = "B-SMALL"
                r["clean"] = True
            if str(r["room"]) == "204":
                r["occupied_by"] = None
                r["clean"] = True
        api_client.sim.bookings.append(
            {
                "booking_id": "B-SMALL",
                "guest": "Small Room Guest",
                "room_type": "single",
                "step_free": False,
                "status": "staying",
                "room": "202",
                "comment": "",
            }
        )
        api_client.sim.push_event(
            "message.received",
            {"message_id": "M-SM-1", "booking_id": "B-SMALL", "text": "The room is too small, can we get a bigger room?"},
        )
        await engine.run_cycle()
        assert str(engine.bookings_by_id["B-SMALL"]["room"]) in ("203", "204", "205", "103", "104", "105")

        # Staying guest in family 105 says room is too big -> moves to smaller single room (202 now vacated & clean or 101)
        for r in api_client.sim.rooms:
            if str(r["room"]) == "105":
                r["occupied_by"] = "B-BIG"
                r["clean"] = True
            if str(r["room"]) == "202":
                r["occupied_by"] = None
                r["clean"] = True
        api_client.sim.bookings.append(
            {
                "booking_id": "B-BIG",
                "guest": "Solo Family Guest",
                "room_type": "family",
                "step_free": False,
                "status": "staying",
                "room": "105",
                "comment": "",
            }
        )
        api_client.sim.push_event(
            "message.received",
            {"message_id": "M-BG-1", "booking_id": "B-BIG", "text": "This room is too big for just me, move me to a smaller room please."},
        )
        await engine.run_cycle()
        new_rm_big = str(engine.bookings_by_id["B-BIG"]["room"])
        assert new_rm_big != "105" and not new_rm_big.endswith("5")

        api_client.set_mode("live")

    asyncio.run(_run())


def test_13_multipage_bookings_rejection_upgrade_and_popup():
    async def _run():
        from app.api_client import api_client

        api_client.set_mode("simulator")
        api_client.sim.reset_default()
        engine = AutomationEngine()
        engine.reset_for_new_day()

        # Add 12 more bookings (> 8 page limit -> spans pages 1, 2, 3) with Sam Lopez on page 3!
        for i in range(12):
            api_client.sim.bookings.append(
                {
                    "booking_id": f"PG-{i}",
                    "guest": "Sam Lopez" if i == 11 else f"Guest {i}",
                    "room_type": "double",
                    "step_free": False,
                    "status": "expected",
                    "room": None,
                    "comment": "Street noise keeps me awake, so please put us on floor 3 or higher." if i == 11 else "",
                }
            )

        await engine.run_cycle()
        assert "PG-11" in engine.bookings_by_id
        assert engine.bookings_by_id["PG-11"]["guest"] == "Sam Lopez"

        # Assign Sam Lopez on arrival -> MUST get floor >= 3 (never 104!)
        api_client.sim.push_event("guest.arrived", {"booking_id": "PG-11"})
        snap1 = await engine.run_cycle()
        sam = next(b for b in snap1["bookings"] if b["booking_id"] == "PG-11")
        assert int(str(sam["room"])[0]) >= 3

        # Rejection check: unknown booking rejected in double 304 MUST bump up to family (never downgrade to 101 single!)
        engine.bookings_by_id["B-OLGA"] = {
            "booking_id": "B-OLGA",
            "guest": "Olga Singh",
            "status": "staying",
            "room": "304",
        }
        for r in api_client.sim.rooms:
            if str(r["room"]) == "304":
                r["occupied_by"] = None
                r["clean"] = True
            if str(r["room"]) in ("101", "105"):
                r["occupied_by"] = None
                r["clean"] = True
        engine.pending_assign_checks["B-OLGA"] = {"room": "304", "floor": 3, "rtype": "double"}

        snap2 = await engine.run_cycle()
        olga = next(b for b in snap2["bookings"] if b["booking_id"] == "B-OLGA")
        assert str(olga["room"]).endswith("5")  # Family room (e.g. 105/205/305/405), never 101!

        # Bigger room upgrade when all family rooms are full -> waitlist + popup -> guest agrees -> auto-upgrade when free!
        for r in api_client.sim.rooms:
            if r["type"] == "family":
                r["occupied_by"] = f"FAM-{r['room']}"
                r["clean"] = True
                engine.bookings_by_id[f"FAM-{r['room']}"] = {
                    "booking_id": f"FAM-{r['room']}",
                    "guest": f"Family Holder {r['room']}",
                    "room_type": "family",
                    "step_free": False,
                    "status": "staying",
                    "room": r["room"],
                    "comment": "",
                }
            if str(r["room"]) == "203":
                r["occupied_by"] = "B-UPG"
                r["clean"] = True

        api_client.sim.bookings.append(
            {
                "booking_id": "B-UPG",
                "guest": "Upgrade Seeker",
                "room_type": "double",
                "step_free": False,
                "status": "staying",
                "room": "203",
                "comment": "",
            }
        )
        engine.bookings_by_id["B-UPG"] = {
            "booking_id": "B-UPG",
            "guest": "Upgrade Seeker",
            "room_type": "double",
            "step_free": False,
            "status": "staying",
            "room": "203",
            "comment": "",
        }
        api_client.sim.push_event(
            "message.received",
            {"message_id": "M-UPG-1", "booking_id": "B-UPG", "text": "The room is too small, we need a family room."},
        )
        snap3 = await engine.run_cycle()
        assert len(snap3["pending_decisions"]) >= 1
        assert snap3["pending_decisions"][0]["status"] == "OPEN"
        dec_id = snap3["pending_decisions"][0]["id"]

        # Guest agrees via popup / message -> then 405 checks out -> auto-promotes B-UPG to 405!
        await engine.resolve_pending_decision(dec_id, action_type="agree_upgrade_wait")
        for r in api_client.sim.rooms:
            if str(r["room"]) == "405":
                r["occupied_by"] = None
                r["clean"] = True
        engine.bookings_by_id["FAM-405"]["status"] = "checked_out"
        snap4 = await engine.run_cycle()
        b_upg = next(b for b in snap4["bookings"] if b["booking_id"] == "B-UPG")
        assert str(b_upg["room"]) == "405"

        api_client.set_mode("live")

    asyncio.run(_run())
