"""2 AM Incident Triage Engine & Guest Message Classification / Safe Reply Generator."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from .database import db, utc_now

logger = logging.getLogger("hotel.incidents")

SAFETY_PATTERNS = (
    r"\bhurt\b",
    r"\binjured\b",
    r"\binjury\b",
    r"\bbleed",
    r"\bblood\b",
    r"\bfire\b",
    r"\bsmoke\b",
    r"\bburning\b",
    r"\bgas\b",
    r"\bspark",
    r"\belectric",
    r"\bshock\b",
    r"short circuit",
    r"overheat",
    r"ceiling leak",
    r"water coming through (?:the )?ceiling",
    r"water leaking through (?:the )?ceiling",
    r"\bcollapse",
    r"\btrapped\b",
    r"locked inside",
    r"can't get out",
    r"cannot get out",
    r"stuck inside",
    r"\bmedical\b",
    r"\bambulance\b",
    r"\bunconscious\b",
    r"\bthreat",
    r"\bassault\b",
    r"break in",
    r"\bintruder\b",
    r"broken glass",
    r"\bslippery\b",
    r"\bslipped\b",
    r"\bfell\b",
    r"\bhazard\b",
    r"\bunsafe\b",
    r"\bdanger",
    r"\banaphyl",
    r"chest pain",
    r"exposed wire",
    # Multilingual safety (ES / FR / DE / IT / PT)
    r"\bfuego\b",
    r"\bhumo\b",
    r"\bquemad",
    r"\bpeligro\b",
    r"\bherid[oa]\b",
    r"\batrapad[oa]\b",
    r"\bincendie\b",
    r"\bfum[eé]e\b",
    r"\bbr[uû]l",
    r"\bfeuer\b",
    r"\brauch\b",
    r"\bgefahr\b",
    r"\bpericolo\b",
    r"\bfumo\b",
    r"\bbruciat",
)

REFUND_KEYWORDS = (
    "refund",
    "money back",
    "reimburse",
    "compensation",
    "discount",
    "free night",
    "credit back",
    "chargeback",
    "want my money",
    "pay me back",
    "reembolso",
    "devoluci",
    "mi dinero",
    "remboursement",
    "rückerstattung",
    "erstattung",
    "rimborso",
)

NOISE_KEYWORDS = (
    "noise",
    "noisy",
    "loud",
    "party",
    "music",
    "shouting",
    "barking",
    "banging",
    "disturb",
    "can't sleep",
    "cannot sleep",
    "walls are thin",
    "ruido",
    "gritos",
    "bruit",
    "lärm",
    "laut",
    "rumore",
    "barulho",
)

ROOM_PROBLEM_PATTERNS = (
    r"\bbroken\b",
    r"doesn'?t work",
    r"does not work",
    r"not working",
    r"won'?t open",
    r"cannot open",
    r"can'?t open",
    r"won'?t close",
    r"won'?t lock",
    r"locked out",
    r"\block\b",
    r"key\s?card",
    r"\bleak",
    r"\bdrip",
    r"flood",
    r"\bsmell\b",
    r"\bstink",
    r"\bodou?r\b",
    r"\bmou?ld\b",
    r"\bdirty\b",
    r"\bstain",
    r"\btoilet\b",
    r"\bshower\b",
    r"\bsink\b",
    r"\bdrain\b",
    r"\bblocked\b",
    r"\bclogged\b",
    r"\bac\b",
    r"air con",
    r"air conditioning",
    r"\bheating\b",
    r"\bheater\b",
    r"too cold",
    r"room is cold",
    r"freezing",
    r"no hot water",
    r"cold water only",
    r"\btv\b",
    r"\bwifi\b",
    r"\bwi-fi\b",
    r"no internet",
    r"\blight(?:s)? (?:is|are|not|broken|out|flicker)",
    r"\bbulb\b",
    r"\blamp\b",
    r"no power",
    r"power out",
    r"power socket",
    r"\boutlet\b",
    r"\bsocket\b",
    r"window (?:is|won't|stuck|broken|open|leaking)",
    r"curtain",
    r"no towels",
    r"missing pillow",
    r"\bbug",
    r"\binsect",
    r"\bcockroach",
    # Multilingual room defects (ES / FR / DE / IT / PT)
    r"no funciona",
    r"\broto\b",
    r"\brota\b",
    r"\bducha\b",
    r"\bgrifo\b",
    r"\bbaño\b",
    r"\bcalefacci",
    r"\baire acondicionado\b",
    r"poca agua",
    r"agua fr[ií]a",
    r"\bolor\b",
    r"\bsucio\b",
    r"\bsucia\b",
    r"\bcerradura\b",
    r"arreglar",
    r"\baver[ií]a\b",
    r"ne fonctionne pas",
    r"marche pas",
    r"\bdouche\b",
    r"\bcass[eé]\b",
    r"\bfuite\b",
    r"chauffage",
    r"funktioniert nicht",
    r"\bdusche\b",
    r"\bkaputt\b",
    r"\bheizung\b",
    r"non funziona",
    r"\bdoccia\b",
    r"\brotto\b",
    r"\brotta\b",
    r"chuveiro",
    r"não funciona",
)

REPAIR_NEEDED_PATTERNS = (
    r"\bbroken\b",
    r"doesn'?t work",
    r"does not work",
    r"not working",
    r"won'?t open",
    r"cannot open",
    r"can'?t open",
    r"won'?t lock",
    r"won'?t close",
    r"\block\b",
    r"\bleak",
    r"water coming",
    r"flood",
    r"\btoilet\b",
    r"\bshower\b",
    r"\bsink\b",
    r"\bdrain\b",
    r"\bblocked\b",
    r"\bclogged\b",
    r"\bac\b",
    r"air con",
    r"air conditioning",
    r"\bheating\b",
    r"\bheater\b",
    r"no hot water",
    r"\btv\b",
    r"\blight(?:s)? (?:is|are|not|broken|out|flicker)",
    r"\bbulb\b",
    r"no power",
    r"power out",
    r"power socket",
    r"\boutlet\b",
    r"\bsocket\b",
    r"window (?:is|won't|stuck|broken|leaking)",
    r"\bspark",
    r"\bburning\b",
    r"door (?:is|won't|stuck|broken|jammed|handle)",
    # Multilingual repair triggers
    r"no funciona",
    r"\broto\b",
    r"\brota\b",
    r"\bducha\b",
    r"\bgrifo\b",
    r"arreglar",
    r"poca agua",
    r"agua fr[ií]a",
    r"ne fonctionne pas",
    r"marche pas",
    r"\bdouche\b",
    r"\bcass[eé]\b",
    r"\bfuite\b",
    r"funktioniert nicht",
    r"\bdusche\b",
    r"\bkaputt\b",
    r"non funziona",
    r"\bdoccia\b",
    r"\brotto\b",
    r"chuveiro",
    r"não funciona",
)

LATE_ARRIVAL_PATTERNS = (
    r"late arrival",
    r"arriv(?:e|ing) late",
    r"check.?in late",
    r"delayed",
    r"flight",
    r"after \d{1,2}",
    r"midnight",
    r"running late",
    r"llegar tarde",
    r"vuelo retrasado",
    r"arriver tard",
    r"spät ankommen",
)

EARLY_CHECKIN_PATTERNS = (
    r"early check.?in",
    r"check.?in early",
    r"arriv(?:e|ing) early",
    r"already here",
    r"drop off",
    r"luggage",
    r"check in now",
    r"llegar temprano",
    r"equipaje",
    r"arriver tôt",
    r"bagages",
)

LOST_PROPERTY_KEYWORDS = (
    "left behind",
    "forgot",
    "forgotten",
    "lost my",
    "missing my",
    "left my",
    "wallet",
    "passport",
    "charger",
    "phone",
    "ring",
    "jacket",
    "bag",
    "olvid",
    "dejé",
    "chaqueta",
    "perdido",
    "oublié",
    "perdu",
    "vergessen",
    "verloren",
    "dimenticat",
)


def classify_guest_message(text: str) -> dict[str, Any]:
    """
    Classify a guest message into the exact 8 API topics and determine escalation + repair + safety urgency.
    Strict assessment rule:
      - escalate = True ONLY when 'refund' or 'safety' is present.
      - Never promise a refund in reply text.
    """
    low = text.lower()
    topics: list[str] = []

    is_safety = any(re.search(p, low) for p in SAFETY_PATTERNS)
    is_refund = any(k in low for k in REFUND_KEYWORDS)
    is_noise = any(k in low for k in NOISE_KEYWORDS)
    is_room_problem = any(re.search(p, low) for p in ROOM_PROBLEM_PATTERNS)
    is_late = any(re.search(p, low) for p in LATE_ARRIVAL_PATTERNS)
    is_early = any(re.search(p, low) for p in EARLY_CHECKIN_PATTERNS)
    is_lost = any(k in low for k in LOST_PROPERTY_KEYWORDS)
    is_question = "?" in text or any(
        k in low for k in ("what time", "where is", "do you have", "is there", "how do", "can i", "could i", "wifi password", "breakfast", "checkout", "check-out", "parking")
    )

    if is_room_problem or ("ceiling" in low and "water" in low):
        topics.append("room_problem")
    if is_noise:
        topics.append("noise")
    if is_late:
        topics.append("late_arrival")
    if is_early:
        topics.append("early_checkin")
    if is_refund:
        topics.append("refund")
    if is_lost:
        topics.append("lost_property")
    if is_safety:
        topics.append("safety")
    if is_question or not topics:
        topics.append("question")

    # Deduplicate preserving order
    topics = list(dict.fromkeys(topics))

    # Strict rule: Set escalate to true when a guest wants money back or when someone could get hurt, and to false for everything else.
    escalate = ("refund" in topics) or ("safety" in topics)
    needs_repair = any(re.search(p, low) for p in REPAIR_NEEDED_PATTERNS) and (
        "room_problem" in topics or "safety" in topics
    )
    wants_room_move = any(
        re.search(p, low)
        for p in (
            r"move (?:us|me)? ?to (?:another|a different|a new) room",
            r"(?:another|different|new) room",
            r"change room",
            r"switch room",
            r"swap room",
            r"relocat",
            r"cambiar de habitaci",
            r"otra habitaci",
            r"changer de chambre",
            r"anderes zimmer",
        )
    )

    # Compose safe, polite, clear response
    parts: list[str] = []
    if "safety" in topics:
        parts.append(
            "Thank you for alerting us immediately. Your safety is our top priority — please stay clear of any affected area or hazard right now. I have escalated this urgently to our on-call emergency team and manager."
        )
    if needs_repair:
        parts.append("We are dispatching our maintenance technician to inspect and resolve the issue in your room as quickly as possible.")
    elif "room_problem" in topics:
        parts.append("We apologise for the inconvenience in your room and are coordinating with our team to resolve this promptly.")
    if "noise" in topics:
        parts.append("We are sorry about the noise disturbance and will check the area right away and follow up with you.")
    if "refund" in topics:
        parts.append(
            "Regarding your refund/compensation request: only a hotel manager can approve refunds, so I cannot promise one right now, but I have escalated your request directly to management for review."
        )
    if "late_arrival" in topics:
        parts.append("Thank you for letting us know about your arrival time — we have noted your booking and will have your room ready.")
    if "early_checkin" in topics:
        parts.append("We have noted your early check-in request and will allocate a clean room as soon as one is available.")
    if "lost_property" in topics:
        parts.append("We have logged your lost property enquiry and our housekeeping team is checking the room and lost-and-found register.")
    if not parts:
        parts.append("Thank you for your message. Our front desk team has noted your enquiry and is happy to assist you.")

    return {
        "topics": topics,
        "escalate": escalate,
        "needs_repair": needs_repair,
        "is_safety": is_safety,
        "wants_room_move": wants_room_move,
        "reply_text": " ".join(parts),
    }


def triage_incident(
    property_id: str,
    incident_type: str,
    description: str,
    room_number: str = "",
    booking_id: str = "",
    trapped_inside: bool | None = None,
    water_near_electrics: bool | None = None,
    structural_concern: bool | None = None,
    safety_concern: bool | None = None,
    reported_hotel_time: str | None = None,
    staff_context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    2 AM Incident Triage Engine (Requirement 4).
    Classifies into CRITICAL / HIGH / MEDIUM / LOW, enforces safety checks,
    respects overnight staffing constraints (1 overnight cleaner, regular maintenance at 2 PM),
    and flags human escalation for unsafe/ambiguous/high-risk decisions.
    """
    low = f"{incident_type} {description}".lower()
    ctx = staff_context or {"overnight_cleaners_available": 1, "regular_maintenance_hours": "14:00-22:00", "is_overnight": True}

    safety_checks: dict[str, Any] = {}
    actions_taken: list[dict[str, str]] = []
    requires_human = False
    escalation_status = "NONE"
    assigned_staff = ""
    recommended_action = ""

    # Scenario C: Water leaking through ceiling
    if ("water" in low and "ceiling" in low) or "ceiling leak" in low or incident_type.lower() == "water_leak":
        severity = "CRITICAL"
        escalation_status = "ESCALATED_EMERGENCY"
        requires_human = True
        safety_checks = {
            "electrical_hazard_checked": water_near_electrics if water_near_electrics is not None else "PENDING_CHECK",
            "structural_safety_checked": structural_concern if structural_concern is not None else "PENDING_CHECK",
            "guest_advised_stay_clear": True,
        }
        assigned_staff = "On-Call Emergency Maintenance + Duty Manager"
        recommended_action = (
            "URGENT: Advise guest to stay clear of ceiling/electrics. Isolate power if safe. "
            "Do NOT wait for 2 PM maintenance shift — escalate to emergency on-call maintenance and notify manager immediately."
        )
        actions_taken.append({"time": utc_now(), "actor": "Triage Engine", "action": "Classified CRITICAL; advised guest to stay clear; escalated to on-call emergency support."})

    # Scenario D: Door-lock incident
    elif "door" in low or "lock" in low or incident_type.lower() == "door_lock":
        is_trapped = bool(trapped_inside) or any(k in low for k in ("trapped", "stuck inside", "cannot exit", "can't exit", "locked inside"))
        has_safety_risk = bool(safety_concern) or is_trapped
        safety_checks = {
            "guest_trapped_inside": is_trapped,
            "locked_outside": "outside" in low or "locked out" in low,
            "immediate_safety_concern": has_safety_risk,
            "qualified_person_required": True,
        }
        if is_trapped or has_safety_risk:
            severity = "CRITICAL"
            escalation_status = "ESCALATED_EMERGENCY"
            requires_human = True
            assigned_staff = "On-Call Emergency Locksmith / Authorised Security"
            recommended_action = (
                "Guest trapped or immediate safety concern: Escalate IMMEDIATELY to authorised emergency response. "
                "Do NOT instruct unqualified cleaner to perform unsafe forced entry."
            )
            actions_taken.append({"time": utc_now(), "actor": "Triage Engine", "action": "Guest trapped/safety concern detected -> CRITICAL immediate escalation."})
        else:
            severity = "HIGH"
            escalation_status = "HUMAN_REVIEW_NEEDED"
            requires_human = True
            assigned_staff = "Receptionist / Authorised Master-Key Holder (not unqualified repair)"
            recommended_action = (
                "Confirm guest is safe outside room. Arrange master-key/authorised staff assistance or temporary alternate clean room; "
                "do not assign unqualified staff to unsafe lock repair."
            )
            actions_taken.append({"time": utc_now(), "actor": "Triage Engine", "action": "Door lock issue without entrapment -> HIGH priority authorised access check."})

    # Scenario E: Noise complaint
    elif "noise" in low or incident_type.lower() == "noise":
        has_safety = bool(safety_concern) or any(k in low for k in ("fight", "violence", "threat", "screaming help", "danger", "break"))
        safety_checks = {"safety_concern": has_safety, "location_identified": bool(room_number)}
        if has_safety:
            severity = "CRITICAL"
            escalation_status = "ESCALATED_EMERGENCY"
            requires_human = True
            assigned_staff = "Security / Manager"
            recommended_action = "Potential safety threat in noise report — escalate to security/manager immediately."
        else:
            severity = "LOW" if ctx.get("is_overnight") else "MEDIUM"
            escalation_status = "NONE"
            assigned_staff = "Overnight Reception / Available Staff (queued behind CRITICAL/HIGH)"
            recommended_action = (
                "Ordinary noise complaint: Lower priority than safety/water/lock incidents. "
                "Verify room/source, send polite quiet reminder or check when overnight cleaner is free, and follow up with guest."
            )
        actions_taken.append({"time": utc_now(), "actor": "Triage Engine", "action": f"Noise complaint assessed (safety={has_safety}) -> {severity}."})

    # Generic safety / unknown severity
    elif any(re.search(p, low) for p in SAFETY_PATTERNS) or safety_concern:
        severity = "CRITICAL"
        escalation_status = "ESCALATED_EMERGENCY"
        requires_human = True
        assigned_staff = "On-Call Manager & Emergency Support"
        recommended_action = "Safety-related incident: Immediate human intervention & escalation required."
        actions_taken.append({"time": utc_now(), "actor": "Triage Engine", "action": "Safety keyword detected -> CRITICAL."})
    else:
        severity = "MEDIUM"
        requires_human = False
        assigned_staff = "On-duty Receptionist"
        recommended_action = "Assess availability before assigning; escalate to human manager if uncertain."
        actions_taken.append({"time": utc_now(), "actor": "Triage Engine", "action": "Standard operational triage -> MEDIUM."})

    now = utc_now()
    with db.connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO incidents (
                property_id, room_number, booking_id, incident_type, description,
                severity, status, escalation_status, requires_human_decision,
                safety_checks_json, assigned_staff, recommended_action,
                actions_taken_json, reported_hotel_time, reported_at, escalated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                property_id,
                str(room_number),
                booking_id,
                incident_type,
                description,
                severity,
                "ESCALATED" if escalation_status != "NONE" else "OPEN",
                escalation_status,
                1 if requires_human else 0,
                json.dumps(safety_checks),
                assigned_staff,
                recommended_action,
                json.dumps(actions_taken),
                reported_hotel_time,
                now,
                now if escalation_status != "NONE" else None,
            ),
        )
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (cur.lastrowid,)).fetchone()
    return _hydrate_incident(row)


def add_incident_action(
    incident_id: int,
    action: str,
    actor: str = "Receptionist",
    new_status: str | None = None,
    assigned_staff: str | None = None,
    safety_checks: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = utc_now()
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
        if not row:
            raise ValueError(f"Incident {incident_id} not found")
        cur_data = dict(row)
        actions = json.loads(cur_data["actions_taken_json"])
        actions.append({"time": now, "actor": actor, "action": action})
        checks = json.loads(cur_data["safety_checks_json"])
        if safety_checks:
            checks.update(safety_checks)

        status = new_status or cur_data["status"]
        ack_at = cur_data["acknowledged_at"] or (now if status in ("ACKNOWLEDGED", "IN_PROGRESS", "ESCALATED", "RESOLVED") else None)
        esc_at = cur_data["escalated_at"] or (now if status == "ESCALATED" else None)
        res_at = now if status == "RESOLVED" else cur_data["resolved_at"]
        esc_status = "ESCALATED_HUMAN" if status == "ESCALATED" else cur_data["escalation_status"]

        conn.execute(
            """
            UPDATE incidents
            SET status = ?, escalation_status = ?, assigned_staff = ?,
                safety_checks_json = ?, actions_taken_json = ?,
                acknowledged_at = ?, escalated_at = ?, resolved_at = ?
            WHERE id = ?
            """,
            (
                status,
                esc_status,
                assigned_staff if assigned_staff is not None else cur_data["assigned_staff"],
                json.dumps(checks),
                json.dumps(actions),
                ack_at,
                esc_at,
                res_at,
                incident_id,
            ),
        )
        updated = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    return _hydrate_incident(updated)


def list_incidents(property_id: str | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM incidents"
    params: list[Any] = []
    if property_id:
        query += " WHERE property_id = ?"
        params.append(property_id)
    # Sort CRITICAL first, then HIGH, MEDIUM, LOW
    query += """
        ORDER BY
            CASE status WHEN 'RESOLVED' THEN 1 ELSE 0 END ASC,
            CASE severity WHEN 'CRITICAL' THEN 1 WHEN 'HIGH' THEN 2 WHEN 'MEDIUM' THEN 3 ELSE 4 END ASC,
            id DESC
    """
    with db.connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [_hydrate_incident(r) for r in rows]


def _hydrate_incident(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["requires_human_decision"] = bool(d["requires_human_decision"])
    d["safety_checks"] = json.loads(d.pop("safety_checks_json", "{}"))
    d["actions_taken"] = json.loads(d.pop("actions_taken_json", "[]"))
    return d
