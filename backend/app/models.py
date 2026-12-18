"""Pydantic schemas for requests, responses, and domain entities."""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


API_TOPICS = [
    "room_problem",
    "noise",
    "late_arrival",
    "early_checkin",
    "refund",
    "lost_property",
    "safety",
    "question",
]


class AssignRoomRequest(BaseModel):
    booking_id: str
    room: str | int
    reason: str = "Manual operator assignment"


class CleanRoomRequest(BaseModel):
    room: str | int
    force: bool = False


class RepairRoomRequest(BaseModel):
    room: str | int
    issue: str = "Manual maintenance dispatch"


class ReplyMessageRequest(BaseModel):
    message_id: str
    text: str
    topics: list[str] = Field(default_factory=list)
    escalate: bool = False


class ComplaintCreate(BaseModel):
    property_id: str = "AZZURRO-MAIN"
    room_number: str
    booking_id: str | None = None
    complaint_type: str = "smell"
    description: str
    reported_hotel_time: str | None = None


class ComplaintUpdate(BaseModel):
    workflow_stage: Literal[
        "CLEANING_PENDING",
        "CLEANING_COMPLETED",
        "SOURCE_INVESTIGATED",
        "ROOT_CAUSE_IDENTIFIED",
        "CORRECTIVE_ACTION_COMPLETED",
        "ISSUE_VERIFIED_RESOLVED",
    ] | None = None
    possible_source: str | None = None
    root_cause: str | None = None
    assigned_team: str | None = None
    checklist: list[dict[str, Any]] | None = None
    action_taken: str | None = None
    verified_by: str | None = None
    close_requested: bool = False


class HousekeepingTaskCreate(BaseModel):
    property_id: str = "AZZURRO-MAIN"
    room_number: str
    cleaner_id: str = "cleaner-1"
    activities: list[str] = Field(
        default_factory=lambda: [
            "Strip & replace linens",
            "Sanitize bathroom & drains",
            "Vacuum & surface wipe-down",
            "Restock amenities",
        ]
    )
    client_submission_id: str | None = None


class OfflineSyncBatch(BaseModel):
    items: list[dict[str, Any]]


class PhotoReviewRequest(BaseModel):
    review_status: Literal["VERIFIED", "REJECTED", "NEEDS_RECLEAN"]
    reviewer_notes: str = ""


class InventoryItemUpdate(BaseModel):
    property_id: str = "AZZURRO-MAIN"
    item_name: str
    category: str = "consumables"
    available_qty: float | None = None
    min_stock_level: float = 10
    ordered_qty: float = 0
    issued_qty: float = 0
    stock_known: bool = True
    conflicting_record: bool = False


class InventoryRequestCreate(BaseModel):
    property_id: str = "AZZURRO-MAIN"
    item_name: str
    requested_qty: float = Field(gt=0)
    staff_member: str
    source: str = "staff_app"


class IncidentCreate(BaseModel):
    property_id: str = "AZZURRO-MAIN"
    room_number: str = ""
    booking_id: str = ""
    incident_type: str
    description: str
    trapped_inside: bool | None = None
    water_near_electrics: bool | None = None
    structural_concern: bool | None = None
    safety_concern: bool | None = None
    reported_hotel_time: str | None = None


class IncidentActionRequest(BaseModel):
    action: str
    actor: str = "Receptionist"
    new_status: Literal["OPEN", "ACKNOWLEDGED", "IN_PROGRESS", "ESCALATED", "RESOLVED"] | None = None
    assigned_staff: str | None = None
    safety_checks: dict[str, Any] | None = None


class NoticeResolveRequest(BaseModel):
    resolution_notes: str


class ReviewCreate(BaseModel):
    property_id: str = "AZZURRO-MAIN"
    room_number: str = ""
    booking_id: str = ""
    guest_name: str = ""
    rating: int = Field(ge=1, le=5)
    category: str = "cleanliness"
    feedback: str
    review_date: str | None = None
    phase: Literal["baseline", "post_improvement"] = "post_improvement"


class ReviewInvestigationUpdate(BaseModel):
    investigation_status: Literal["OPEN", "IN_PROGRESS", "COMPLETED"] | None = None
    outcome: Literal[
        "CLEANING_NOT_COMPLETED",
        "QUALITY_INSUFFICIENT",
        "EVIDENCE_MISSING",
        "COMMUNICATION_FAILED",
        "UNVERIFIED",
        "ADDITIONAL_INVESTIGATION_REQUIRED",
        "",
    ] | None = None
    corrective_action: str | None = None


class AutoPilotToggle(BaseModel):
    enabled: bool


class ModeSwitchRequest(BaseModel):
    mode: Literal["live", "simulator"]


class ResolveDecisionRequest(BaseModel):
    action_type: Literal["assign_room", "exchange_and_assign", "agree_upgrade_wait", "clean_room", "dismiss"]
    target_room: str | None = None
    swap_occupant_booking_id: str | None = None
    swap_dest_room: str | None = None
    note: str = ""
