"""Guest review evidence matching, fair accountability investigation, and improvement metrics (Requirement 5)."""

from __future__ import annotations

import json
import logging
from typing import Any

from .database import db, utc_now

logger = logging.getLogger("hotel.reviews")


def submit_guest_review(
    property_id: str,
    rating: int,
    feedback: str,
    room_number: str = "",
    booking_id: str = "",
    guest_name: str = "",
    category: str = "cleanliness",
    review_date: str | None = None,
    phase: str = "post_improvement",
) -> dict[str, Any]:
    """
    Record guest review and automatically cross-match against housekeeping tasks,
    submitted proof photos, complaint logs, and prior incidents without blaming staff blindly.
    """
    now = utc_now()
    rdate = review_date or now[:10]
    rnum = str(room_number or "")

    with db.connect() as conn:
        tasks = (
            [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM housekeeping_tasks WHERE property_id = ? AND room_number = ? ORDER BY id DESC LIMIT 5",
                    (property_id, rnum),
                ).fetchall()
            ]
            if rnum
            else []
        )
        photos = (
            [
                dict(r)
                for r in conn.execute(
                    "SELECT id, task_id, cleaner_id, duplicate_warning, review_status, submitted_at FROM proof_photos WHERE property_id = ? AND room_number = ? ORDER BY id DESC LIMIT 5",
                    (property_id, rnum),
                ).fetchall()
            ]
            if rnum
            else []
        )
        prior_complaints = (
            [
                dict(r)
                for r in conn.execute(
                    "SELECT id, complaint_type, status, reported_at FROM complaints WHERE property_id = ? AND room_number = ? ORDER BY id DESC LIMIT 5",
                    (property_id, rnum),
                ).fetchall()
            ]
            if rnum
            else []
        )

        # Fair, evidence-based diagnostic summary (never auto-blames!)
        is_negative = rating <= 3
        missing_info: list[str] = []
        if not rnum:
            missing_info.append("Room number not specified on review")
        if not tasks:
            missing_info.append("No matching housekeeping task record found for room")
        if not photos:
            missing_info.append("No photographic proof-of-work submitted")
        if not prior_complaints:
            missing_info.append("No prior reception complaint logged during stay")

        if is_negative:
            if not tasks:
                suggested_outcome = "CLEANING_NOT_COMPLETED"
            elif not photos:
                suggested_outcome = "EVIDENCE_MISSING"
            elif any(p.get("duplicate_warning") for p in photos):
                suggested_outcome = "ADDITIONAL_INVESTIGATION_REQUIRED"
            else:
                suggested_outcome = "QUALITY_INSUFFICIENT"
            inv_status = "OPEN"
        else:
            suggested_outcome = ""
            inv_status = "COMPLETED"

        evidence_summary = {
            "matched_housekeeping_tasks": tasks,
            "matched_proof_photos": photos,
            "prior_reception_complaints": prior_complaints,
            "missing_information": missing_info,
            "recommended_fair_outcome": suggested_outcome,
            "auto_blamed_staff": False,
        }

        cur = conn.execute(
            """
            INSERT INTO guest_reviews (
                property_id, room_number, booking_id, guest_name, rating, category,
                feedback, review_date, investigation_status, outcome,
                evidence_summary_json, corrective_action, phase, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?)
            """,
            (
                property_id,
                rnum,
                booking_id,
                guest_name,
                rating,
                category,
                feedback,
                rdate,
                inv_status,
                suggested_outcome,
                json.dumps(evidence_summary),
                phase,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM guest_reviews WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _hydrate_review(row)


def update_review_investigation(review_id: int, updates: dict[str, Any]) -> dict[str, Any]:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM guest_reviews WHERE id = ?", (review_id,)).fetchone()
        if not row:
            raise ValueError(f"Review {review_id} not found")
        cur_data = dict(row)
        conn.execute(
            """
            UPDATE guest_reviews
            SET investigation_status = ?, outcome = ?, corrective_action = ?
            WHERE id = ?
            """,
            (
                updates.get("investigation_status") or cur_data["investigation_status"],
                updates.get("outcome") if updates.get("outcome") is not None else cur_data["outcome"],
                updates.get("corrective_action")
                if updates.get("corrective_action") is not None
                else cur_data["corrective_action"],
                review_id,
            ),
        )
        updated = conn.execute("SELECT * FROM guest_reviews WHERE id = ?", (review_id,)).fetchone()
    return _hydrate_review(updated)


def get_review_analytics() -> dict[str, Any]:
    with db.connect() as conn:
        reviews = [_hydrate_review(r) for r in conn.execute("SELECT * FROM guest_reviews ORDER BY id DESC").fetchall()]
        tasks = [dict(r) for r in conn.execute("SELECT * FROM housekeeping_tasks").fetchall()]
        photos = [dict(r) for r in conn.execute("SELECT * FROM proof_photos").fetchall()]

    neg_cleanliness = [r for r in reviews if r["rating"] <= 3 and r["category"] == "cleanliness"]
    avg_rating = round(sum(r["rating"] for r in reviews) / len(reviews), 2) if reviews else 0.0

    # Flag repeated cleanliness complaints per room
    room_counts: dict[str, int] = {}
    for r in neg_cleanliness:
        if r["room_number"]:
            room_counts[r["room_number"]] = room_counts.get(r["room_number"], 0) + 1
    flagged_rooms = [
        {"room_number": rm, "negative_cleanliness_reviews": cnt, "recommendation": "Schedule deep-clean audit & checklist update"}
        for rm, cnt in room_counts.items()
        if cnt >= 2
    ]

    verified_count = sum(1 for t in tasks if t["verification_status"] == "VERIFIED")
    verif_rate = round((verified_count / len(tasks)) * 100, 1) if tasks else 0.0
    tasks_with_photos = {p["task_id"] for p in photos}
    missing_ev = sum(1 for t in tasks if t["id"] not in tasks_with_photos)
    missing_ev_rate = round((missing_ev / len(tasks)) * 100, 1) if tasks else 0.0

    baseline = [r for r in reviews if r["phase"] == "baseline"]
    post = [r for r in reviews if r["phase"] == "post_improvement"]

    return {
        "total_reviews": len(reviews),
        "negative_cleanliness_reviews": len(neg_cleanliness),
        "average_rating": avg_rating,
        "housekeeping_verification_rate_pct": verif_rate,
        "missing_evidence_rate_pct": missing_ev_rate,
        "flagged_rooms_for_review": flagged_rooms,
        "before_after": {
            "baseline_count": len(baseline),
            "baseline_avg_rating": round(sum(r["rating"] for r in baseline) / len(baseline), 2) if baseline else None,
            "post_count": len(post),
            "post_avg_rating": round(sum(r["rating"] for r in post) / len(post), 2) if post else None,
        },
        "reviews": reviews,
    }


def _hydrate_review(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["evidence_summary"] = json.loads(d.pop("evidence_summary_json", "{}"))
    return d
