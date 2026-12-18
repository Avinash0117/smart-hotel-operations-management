"""Daily operational reporting and SLA analytics."""

from __future__ import annotations

from typing import Any

from .complaint_management import get_recurring_patterns, list_complaints
from .database import db
from .incident_management import list_incidents
from .inventory import generate_daily_inventory_report
from .maintenance import list_maintenance_requests
from .proof_verification import get_verification_summary
from .review_management import get_review_analytics


def generate_daily_report(live_snapshot: dict[str, Any]) -> dict[str, Any]:
    rooms = live_snapshot.get("rooms", [])
    bookings = live_snapshot.get("bookings", [])
    events = live_snapshot.get("recent_events", [])
    notices = live_snapshot.get("notices", [])
    replied = live_snapshot.get("replied_messages", [])

    inv_report = generate_daily_inventory_report()
    complaints = list_complaints()
    incidents = list_incidents()
    maintenance = list_maintenance_requests()
    proof_summary = get_verification_summary()
    review_analytics = get_review_analytics()

    occupied = sum(1 for r in rooms if r.get("occupied_by"))
    dirty = sum(1 for r in rooms if not r.get("clean", True))
    cleaning_now = sum(1 for r in rooms if r.get("cleaner_inside"))
    available_clean = sum(1 for r in rooms if not r.get("occupied_by") and r.get("clean", True) and not r.get("cleaner_inside"))

    return {
        "hotel_time": live_snapshot.get("hotel_time"),
        "simulation_running": live_snapshot.get("simulation_running"),
        "mode": live_snapshot.get("mode"),
        "rooms_summary": {
            "total": len(rooms),
            "occupied": occupied,
            "available_clean": available_clean,
            "dirty": dirty,
            "cleaning_in_progress": cleaning_now,
        },
        "bookings_summary": {
            "total": len(bookings),
            "arrived_unassigned": sum(
                1 for b in bookings if str(b.get("status", "")).lower() == "arrived" and not b.get("room")
            ),
            "staying": sum(1 for b in bookings if str(b.get("status", "")).lower() in ("staying", "checked_in")),
            "expected": sum(1 for b in bookings if str(b.get("status", "")).lower() in ("expected", "confirmed")),
        },
        "events_processed": len(events),
        "messages_replied": len(replied),
        "notices": notices,
        "inventory_report": inv_report,
        "complaints_summary": {
            "total": len(complaints),
            "open": sum(1 for c in complaints if c["status"] != "RESOLVED"),
            "recurring_patterns": get_recurring_patterns(),
        },
        "incidents_summary": {
            "total": len(incidents),
            "critical_active": sum(1 for i in incidents if i["severity"] == "CRITICAL" and i["status"] != "RESOLVED"),
            "active": sum(1 for i in incidents if i["status"] != "RESOLVED"),
        },
        "maintenance_summary": {
            "total": len(maintenance),
            "active": sum(1 for m in maintenance if m["status"] != "COMPLETED"),
        },
        "proof_of_work": proof_summary,
        "reviews": review_analytics,
    }
