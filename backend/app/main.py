"""FastAPI application entrypoint and REST API endpoints."""

from __future__ import annotations

import base64
import json
import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from .api_client import HotelAPIError, api_client
from .automation_engine import automation_engine
from .complaint_management import get_recurring_patterns, list_complaints, register_complaint, update_complaint
from .config import settings
from .database import db, utc_now
from .housekeeping import create_housekeeping_task, list_housekeeping_tasks
from .incident_management import add_incident_action, list_incidents, triage_incident
from .inventory import (
    create_inventory_request,
    generate_daily_inventory_report,
    process_inventory_request,
    upsert_inventory_item,
)
from .logging_config import get_recent_logs, setup_logging
from .maintenance import enqueue_maintenance_request, list_maintenance_requests
from .models import (
    AssignRoomRequest,
    AutoPilotToggle,
    CleanRoomRequest,
    ComplaintCreate,
    ComplaintUpdate,
    HousekeepingTaskCreate,
    IncidentActionRequest,
    IncidentCreate,
    InventoryItemUpdate,
    InventoryRequestCreate,
    ModeSwitchRequest,
    NoticeResolveRequest,
    OfflineSyncBatch,
    PhotoReviewRequest,
    RepairRoomRequest,
    ReplyMessageRequest,
    ResolveDecisionRequest,
    ReviewCreate,
    ReviewInvestigationUpdate,
)
from .proof_verification import get_verification_summary, list_proof_photos, review_proof_photo, submit_task_proof
from .reporting import generate_daily_report
from .review_management import get_review_analytics, submit_guest_review, update_review_investigation
from .room_management import is_room_suitable, parse_booking_requirements, parse_hotel_minutes

setup_logging(settings.LOG_LEVEL)
logger = logging.getLogger("hotel.main")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await automation_engine.start()
    yield
    await automation_engine.stop()
    await api_client.close()


app = FastAPI(
    title="Smart Hotel Operations & Management System",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.mount("/uploads", StaticFiles(directory=str(settings.UPLOAD_DIR)), name="uploads")


# --- Health, Live Snapshot, Mode & Auto-Pilot ---


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "mode": api_client.mode,
        "auto_pilot": automation_engine.auto_pilot,
        "api_reachable": api_client.api_reachable,
        "simulation_running": automation_engine.simulation_running,
        "hotel_time": automation_engine.hotel_time,
    }


@app.get("/api/dashboard/snapshot")
def get_dashboard_snapshot() -> dict[str, Any]:
    snap = automation_engine.get_snapshot()
    inv = generate_daily_inventory_report()
    complaints = list_complaints()
    incidents = list_incidents()
    hk_tasks = list_housekeeping_tasks()
    proof = get_verification_summary()
    maintenance = list_maintenance_requests()
    reviews = get_review_analytics()

    with db.connect() as conn:
        properties = [dict(r) for r in conn.execute("SELECT * FROM properties ORDER BY property_id").fetchall()]

    # Enrich bookings with parsed comment requirements
    enriched_bookings = []
    for b in snap["bookings"]:
        enriched_bookings.append({**b, "parsed_requirements": parse_booking_requirements(b)})

    return {
        **snap,
        "bookings": enriched_bookings,
        "properties": properties,
        "inventory_summary": {
            "overall_decision": inv["overall_decision"],
            "alerts_count": len(inv["alerts"]),
            "low_or_required": sum(1 for i in inv["items"] if i["computed_status"] in ("REQUIRED", "REQUESTED", "UNKNOWN", "NEEDS_VERIFICATION")),
        },
        "complaints_open": sum(1 for c in complaints if c["status"] != "RESOLVED"),
        "incidents_active": sum(1 for i in incidents if i["status"] != "RESOLVED"),
        "incidents_critical": sum(1 for i in incidents if i["severity"] == "CRITICAL" and i["status"] != "RESOLVED"),
        "housekeeping_pending": sum(1 for t in hk_tasks if t["status"] in ("PENDING", "IN_PROGRESS")),
        "proof_summary": proof,
        "maintenance_active": sum(1 for m in maintenance if m["status"] != "COMPLETED"),
        "reviews_summary": {
            "total": reviews["total_reviews"],
            "avg_rating": reviews["average_rating"],
            "negative_cleanliness": reviews["negative_cleanliness_reviews"],
        },
    }


@app.post("/api/simulation/sync")
async def trigger_sync() -> dict[str, Any]:
    return await automation_engine.run_cycle()


@app.post("/api/simulation/autopilot")
def toggle_autopilot(body: AutoPilotToggle) -> dict[str, Any]:
    automation_engine.auto_pilot = body.enabled
    return {"auto_pilot": automation_engine.auto_pilot}


@app.post("/api/simulation/mode")
def switch_mode(body: ModeSwitchRequest) -> dict[str, Any]:
    api_client.set_mode(body.mode)
    automation_engine.reset_for_new_day()
    return {"mode": api_client.mode}


@app.post("/api/simulation/reset-cache")
def reset_cache() -> dict[str, Any]:
    automation_engine.reset_for_new_day()
    return {"ok": True}


# --- Properties ---


@app.get("/api/properties")
def get_properties() -> list[dict[str, Any]]:
    with db.connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM properties ORDER BY property_id").fetchall()]


# --- Direct Assessment API Actions (Manual Receptionist Overrides) ---


@app.post("/api/operations/assign")
async def manual_assign(body: AssignRoomRequest) -> dict[str, Any]:
    booking = automation_engine.bookings_by_id.get(body.booking_id)
    room_obj = next((r for r in automation_engine.rooms if str(r.get("room")) == str(body.room)), None)
    if booking and room_obj:
        ok, reason = is_room_suitable(room_obj, booking, blocked_rooms=automation_engine.blocked_rooms)
        if not ok:
            raise HTTPException(status_code=400, detail=f"Unsafe or unsuitable assignment blocked: {reason}")
    try:
        res = await api_client.assign_room(body.booking_id, body.room)
        if booking:
            booking["room"] = str(body.room)
            booking["status"] = "staying"
        automation_engine._record_decision("MANUAL_ASSIGN", f"Assigned {body.booking_id} -> room {body.room} ({body.reason})")
        return res
    except HotelAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


@app.post("/api/operations/clean")
async def manual_clean(body: CleanRoomRequest) -> dict[str, Any]:
    room_obj = next((r for r in automation_engine.rooms if str(r.get("room")) == str(body.room)), None)
    if room_obj and room_obj.get("occupied_by") and not body.force:
        raise HTTPException(
            status_code=400,
            detail=f"Cannot send cleaner into occupied room {body.room} (occupied by {room_obj.get('occupied_by')}).",
        )
    try:
        res = await api_client.clean_room(body.room)
        automation_engine.inflight_clean_rooms[str(body.room)] = parse_hotel_minutes(automation_engine.hotel_time) or 360
        create_housekeeping_task(
            property_id="AZZURRO-MAIN",
            room_number=str(body.room),
            cleaner_id="cleaner-manual",
            activities=["Manual cleaning dispatch", "Sanitize surfaces & linens", "Verify room readiness"],
            dirty_since_hotel_time=automation_engine.hotel_time,
            dispatched_via_api=True,
        )
        return res
    except HotelAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


@app.post("/api/operations/repair")
async def manual_repair(body: RepairRoomRequest) -> dict[str, Any]:
    try:
        res = await api_client.repair_room(body.room)
        automation_engine.inflight_repair_rooms[str(body.room)] = parse_hotel_minutes(automation_engine.hotel_time) or 360
        enqueue_maintenance_request(
            property_id="AZZURRO-MAIN",
            room_number=str(body.room),
            issue=body.issue,
            priority="HIGH",
            requested_hotel_time=automation_engine.hotel_time,
            dispatched_via_api=True,
        )
        return res
    except HotelAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


@app.post("/api/operations/reply")
async def manual_reply(body: ReplyMessageRequest) -> dict[str, Any]:
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM replied_messages WHERE message_id = ?", (body.message_id,)).fetchone():
            raise HTTPException(status_code=409, detail="Message already replied to (API allows one reply per message)")
    try:
        res = await api_client.reply_message(body.message_id, body.text, body.topics, body.escalate)
        with db.connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO replied_messages (
                    message_id, booking_id, guest_text, reply_text, topics_json, escalate, hotel_time, replied_at
                )
                VALUES (?, '', '', ?, ?, ?, ?, ?)
                """,
                (body.message_id, body.text, json.dumps(body.topics), 1 if body.escalate else 0, automation_engine.hotel_time, utc_now()),
            )
        return res
    except HotelAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


@app.post("/api/notices/{notice_id}/resolve")
def resolve_notice(notice_id: int, body: NoticeResolveRequest) -> dict[str, Any]:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM notices WHERE id = ?", (notice_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Notice not found")
        conn.execute(
            "UPDATE notices SET status = 'RESOLVED', resolution_notes = ?, resolved_at = ? WHERE id = ?",
            (body.resolution_notes, utc_now(), notice_id),
        )
        updated = dict(conn.execute("SELECT * FROM notices WHERE id = ?", (notice_id,)).fetchone())
        updated["analysis"] = json.loads(updated.pop("analysis_json", "{}"))
        return updated


# --- Human Intervention / Decision Popups ---


@app.get("/api/decisions/pending")
def get_pending_decisions() -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM pending_decisions ORDER BY CASE status WHEN 'OPEN' THEN 0 ELSE 1 END ASC, id DESC LIMIT 30"
            ).fetchall()
        ]
    for r in rows:
        r["suggested_actions"] = json.loads(r.pop("suggested_actions_json", "[]"))
    return rows


@app.post("/api/decisions/{decision_id}/resolve")
async def api_resolve_decision(decision_id: int, body: ResolveDecisionRequest) -> dict[str, Any]:
    try:
        return await automation_engine.resolve_pending_decision(
            decision_id=decision_id,
            action_type=body.action_type,
            target_room=body.target_room,
            swap_occupant_booking_id=body.swap_occupant_booking_id,
            swap_dest_room=body.swap_dest_room,
            note=body.note,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except HotelAPIError as exc:
        raise HTTPException(status_code=exc.status_code or 502, detail=str(exc)) from exc


# --- Requirement 1: Recurring Guest Complaints & Root Cause ---


@app.get("/api/complaints")
def api_list_complaints(property_id: str | None = None, room_number: str | None = None) -> dict[str, Any]:
    return {
        "complaints": list_complaints(property_id=property_id, room_number=room_number),
        "recurring_patterns": get_recurring_patterns(),
    }


@app.post("/api/complaints")
def api_create_complaint(body: ComplaintCreate) -> dict[str, Any]:
    return register_complaint(
        property_id=body.property_id,
        room_number=body.room_number,
        complaint_type=body.complaint_type,
        description=body.description,
        booking_id=body.booking_id,
        reported_hotel_time=body.reported_hotel_time or automation_engine.hotel_time,
    )


@app.patch("/api/complaints/{complaint_id}")
def api_update_complaint(complaint_id: int, body: ComplaintUpdate) -> dict[str, Any]:
    try:
        return update_complaint(complaint_id, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# --- Requirement 2: Housekeeping & Proof-of-Work Verification ---


@app.get("/api/housekeeping")
def api_list_housekeeping(property_id: str | None = None) -> dict[str, Any]:
    return {
        "tasks": list_housekeeping_tasks(property_id=property_id),
        "photos": list_proof_photos(),
        "summary": get_verification_summary(),
        "api_limitation_note": "Assessment API /clean does not support image uploads; proof photos and duplicate hashing are stored and verified in local operational storage.",
    }


@app.post("/api/housekeeping/tasks")
def api_create_hk_task(body: HousekeepingTaskCreate) -> dict[str, Any]:
    return create_housekeeping_task(
        property_id=body.property_id,
        room_number=body.room_number,
        cleaner_id=body.cleaner_id,
        activities=body.activities,
        dirty_since_hotel_time=automation_engine.hotel_time,
        client_submission_id=body.client_submission_id,
    )


@app.post("/api/housekeeping/tasks/{task_id}/proof")
async def api_upload_proof(
    task_id: int,
    cleaner_id: str = Form("cleaner-1"),
    client_submission_id: str | None = Form(None),
    photo: UploadFile = File(...),
) -> dict[str, Any]:
    img_bytes = await photo.read()
    if not img_bytes:
        raise HTTPException(status_code=400, detail="Uploaded photo is empty")
    try:
        return submit_task_proof(
            task_id=task_id,
            cleaner_id=cleaner_id,
            image_bytes=img_bytes,
            filename=photo.filename or "proof.jpg",
            client_submission_id=client_submission_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/housekeeping/offline-sync")
def api_offline_sync(body: OfflineSyncBatch) -> dict[str, Any]:
    """Synchronize queued offline cleaner task updates and base64 proof photos with idempotency."""
    results = []
    for item in body.items:
        cid = item.get("client_submission_id")
        task = create_housekeeping_task(
            property_id=item.get("property_id", "AZZURRO-MAIN"),
            room_number=str(item.get("room_number", "")),
            cleaner_id=item.get("cleaner_id", "cleaner-1"),
            activities=item.get("activities", ["Offline synchronized cleaning"]),
            dirty_since_hotel_time=item.get("dirty_since_hotel_time"),
            client_submission_id=cid,
        )
        photo_b64 = item.get("photo_base64")
        if photo_b64:
            if "," in photo_b64:
                photo_b64 = photo_b64.split(",", 1)[1]
            raw = base64.b64decode(photo_b64)
            proof_res = submit_task_proof(
                task_id=task["id"],
                cleaner_id=item.get("cleaner_id", "cleaner-1"),
                image_bytes=raw,
                filename=item.get("filename", "offline_proof.jpg"),
                client_submission_id=cid,
            )
            results.append(proof_res)
        else:
            results.append({"task": task, "deduplicated": task.get("deduplicated", False)})
    return {"synced_count": len(results), "results": results}


@app.patch("/api/proof-photos/{photo_id}/review")
def api_review_proof_photo(photo_id: int, body: PhotoReviewRequest) -> dict[str, Any]:
    try:
        return review_proof_photo(photo_id, body.review_status, body.reviewer_notes)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# --- Requirement 3: Proactive Inventory & Smart Daily Reporting ---


@app.get("/api/inventory")
def api_get_inventory(property_id: str | None = None) -> dict[str, Any]:
    return generate_daily_inventory_report(property_id=property_id)


@app.post("/api/inventory/items")
def api_upsert_inventory_item(body: InventoryItemUpdate) -> dict[str, Any]:
    return upsert_inventory_item(**body.model_dump())


@app.post("/api/inventory/requests")
def api_create_inventory_request(body: InventoryRequestCreate) -> dict[str, Any]:
    return create_inventory_request(**body.model_dump())


@app.post("/api/inventory/requests/{request_id}/process")
def api_process_inventory_request(request_id: int, action: str = "ISSUE") -> dict[str, Any]:
    try:
        return process_inventory_request(request_id, action=action)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# --- Requirement 4: 2 AM Incident Triage & Maintenance ---


@app.get("/api/incidents")
def api_list_incidents(property_id: str | None = None) -> list[dict[str, Any]]:
    return list_incidents(property_id=property_id)


@app.post("/api/incidents")
def api_create_incident(body: IncidentCreate) -> dict[str, Any]:
    return triage_incident(
        property_id=body.property_id,
        incident_type=body.incident_type,
        description=body.description,
        room_number=body.room_number,
        booking_id=body.booking_id,
        trapped_inside=body.trapped_inside,
        water_near_electrics=body.water_near_electrics,
        structural_concern=body.structural_concern,
        safety_concern=body.safety_concern,
        reported_hotel_time=body.reported_hotel_time or automation_engine.hotel_time,
    )


@app.post("/api/incidents/{incident_id}/action")
def api_incident_action(incident_id: int, body: IncidentActionRequest) -> dict[str, Any]:
    try:
        return add_incident_action(
            incident_id=incident_id,
            action=body.action,
            actor=body.actor,
            new_status=body.new_status,
            assigned_staff=body.assigned_staff,
            safety_checks=body.safety_checks,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/maintenance")
def api_list_maintenance(property_id: str | None = None) -> list[dict[str, Any]]:
    return list_maintenance_requests(property_id=property_id)


# --- Requirement 5: Guest Reviews & Service Improvement ---


@app.get("/api/reviews")
def api_list_reviews() -> dict[str, Any]:
    return get_review_analytics()


@app.post("/api/reviews")
def api_create_review(body: ReviewCreate) -> dict[str, Any]:
    return submit_guest_review(**body.model_dump())


@app.patch("/api/reviews/{review_id}")
def api_update_review(review_id: int, body: ReviewInvestigationUpdate) -> dict[str, Any]:
    try:
        return update_review_investigation(review_id, body.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# --- Reports & System Logs ---


@app.get("/api/reports/daily")
def api_daily_report() -> dict[str, Any]:
    return generate_daily_report(automation_engine.get_snapshot())


@app.get("/api/logs")
def api_system_logs(limit: int = 150, level: str | None = None) -> dict[str, Any]:
    with db.connect() as conn:
        api_calls = [
            dict(r)
            for r in conn.execute("SELECT * FROM api_audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        ]
    return {
        "application_logs": get_recent_logs(limit=limit, level=level),
        "api_audit_logs": api_calls,
        "automation_decisions": automation_engine.decisions_log[:limit],
    }
