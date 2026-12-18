"""Proactive inventory management and intelligent daily 'Items Needed' reporting."""

from __future__ import annotations

import logging
from typing import Any

from .database import db, utc_now

logger = logging.getLogger("hotel.inventory")


def upsert_inventory_item(
    property_id: str,
    item_name: str,
    category: str = "consumables",
    available_qty: float | None = None,
    min_stock_level: float = 10,
    ordered_qty: float = 0,
    issued_qty: float = 0,
    stock_known: bool = True,
    conflicting_record: bool = False,
) -> dict[str, Any]:
    now = utc_now()
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO inventory_items (
                property_id, item_name, category, available_qty, min_stock_level,
                ordered_qty, issued_qty, stock_known, conflicting_record, last_updated
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(property_id, item_name) DO UPDATE SET
                category = excluded.category,
                available_qty = excluded.available_qty,
                min_stock_level = excluded.min_stock_level,
                ordered_qty = excluded.ordered_qty,
                issued_qty = excluded.issued_qty,
                stock_known = excluded.stock_known,
                conflicting_record = excluded.conflicting_record,
                last_updated = excluded.last_updated
            """,
            (
                property_id,
                item_name.strip(),
                category,
                available_qty if stock_known else None,
                min_stock_level,
                ordered_qty,
                issued_qty,
                1 if (stock_known and available_qty is not None) else 0,
                1 if conflicting_record else 0,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM inventory_items WHERE property_id = ? AND item_name = ?",
            (property_id, item_name.strip()),
        ).fetchone()
    return dict(row)


def create_inventory_request(
    property_id: str,
    item_name: str,
    requested_qty: float,
    staff_member: str,
    source: str = "staff_app",
) -> dict[str, Any]:
    """Record a staff request immediately without fixed-window drops."""
    now = utc_now()
    clean_name = item_name.strip()
    with db.connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO inventory_requests (
                property_id, item_name, requested_qty, staff_member, source, status, requested_at
            )
            VALUES (?, ?, ?, ?, ?, 'PENDING', ?)
            """,
            (property_id, clean_name, requested_qty, staff_member, source, now),
        )
        # Ensure requested item is tracked even if stock level was never entered (stock_known=0 -> UNKNOWN!)
        existing = conn.execute(
            "SELECT * FROM inventory_items WHERE property_id = ? AND LOWER(item_name) = LOWER(?)",
            (property_id, clean_name),
        ).fetchone()
        if not existing:
            conn.execute(
                """
                INSERT INTO inventory_items (
                    property_id, item_name, category, available_qty, min_stock_level,
                    stock_known, conflicting_record, last_updated
                )
                VALUES (?, ?, 'consumables', NULL, 10, 0, 0, ?)
                """,
                (property_id, clean_name, now),
            )
        row = conn.execute("SELECT * FROM inventory_requests WHERE id = ?", (cur.lastrowid,)).fetchone()
    logger.info("Inventory request recorded: %s x%s by %s (%s)", clean_name, requested_qty, staff_member, property_id)
    return dict(row)


def process_inventory_request(request_id: int, action: str = "ISSUE") -> dict[str, Any]:
    """Process a pending inventory request (ISSUE from stock or MARK_ORDERED)."""
    now = utc_now()
    with db.connect() as conn:
        req = conn.execute("SELECT * FROM inventory_requests WHERE id = ?", (request_id,)).fetchone()
        if not req:
            raise ValueError(f"Request {request_id} not found")
        item = conn.execute(
            "SELECT * FROM inventory_items WHERE property_id = ? AND LOWER(item_name) = LOWER(?)",
            (req["property_id"], req["item_name"]),
        ).fetchone()
        if action == "ISSUE" and item and item["stock_known"] and item["available_qty"] is not None:
            new_avail = max(0.0, float(item["available_qty"]) - float(req["requested_qty"]))
            new_issued = float(item["issued_qty"]) + float(req["requested_qty"])
            conn.execute(
                "UPDATE inventory_items SET available_qty = ?, issued_qty = ?, last_updated = ? WHERE id = ?",
                (new_avail, new_issued, now, item["id"]),
            )
            new_status = "ISSUED"
        else:
            if item:
                conn.execute(
                    "UPDATE inventory_items SET ordered_qty = ordered_qty + ?, last_updated = ? WHERE id = ?",
                    (req["requested_qty"], now, item["id"]),
                )
            new_status = "ORDERED"

        conn.execute(
            "UPDATE inventory_requests SET status = ?, processed_at = ? WHERE id = ?",
            (new_status, now, request_id),
        )
        updated = conn.execute("SELECT * FROM inventory_requests WHERE id = ?", (request_id,)).fetchone()
    return dict(updated)


def generate_daily_inventory_report(property_id: str | None = None) -> dict[str, Any]:
    """
    Reconcile stock, minimum thresholds, and ALL unprocessed staff requests (no time-window blind spots).
    Statuses: REQUIRED, REQUESTED, AVAILABLE, PENDING, UNKNOWN, NEEDS_VERIFICATION.
    Never reports 'Nothing required' when stock data is missing or requests are unprocessed!
    """
    with db.connect() as conn:
        if property_id:
            items = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM inventory_items WHERE property_id = ? ORDER BY item_name", (property_id,)
                ).fetchall()
            ]
            requests = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM inventory_requests WHERE property_id = ? ORDER BY id DESC", (property_id,)
                ).fetchall()
            ]
        else:
            items = [dict(r) for r in conn.execute("SELECT * FROM inventory_items ORDER BY property_id, item_name").fetchall()]
            requests = [dict(r) for r in conn.execute("SELECT * FROM inventory_requests ORDER BY id DESC").fetchall()]

    reconciled: list[dict[str, Any]] = []
    alerts: list[dict[str, str]] = []

    for item in items:
        matching_reqs = [
            r
            for r in requests
            if r["property_id"] == item["property_id"]
            and r["item_name"].lower() == item["item_name"].lower()
        ]
        pending_reqs = [r for r in matching_reqs if r["status"] == "PENDING"]
        pending_qty = sum(float(r["requested_qty"]) for r in pending_reqs)

        avail = item["available_qty"]
        min_lvl = float(item["min_stock_level"])
        stock_known = bool(item["stock_known"]) and avail is not None
        conflicting = bool(item["conflicting_record"])

        if conflicting or (stock_known and float(avail) < 0):
            status = "NEEDS_VERIFICATION"
            alerts.append(
                {
                    "severity": "HIGH",
                    "item": item["item_name"],
                    "message": f"{item['item_name']} has conflicting or invalid stock records; manual verification needed.",
                }
            )
        elif not stock_known:
            status = "PENDING" if pending_qty > 0 else "UNKNOWN"
            alerts.append(
                {
                    "severity": "HIGH" if pending_qty > 0 else "MEDIUM",
                    "item": item["item_name"],
                    "message": (
                        f"Stock unavailable for {item['item_name']} with {pending_qty:g} requested — cannot assume all clear."
                        if pending_qty > 0
                        else f"Inventory information unavailable for {item['item_name']} (status: UNKNOWN)."
                    ),
                }
            )
        elif pending_qty > 0:
            # Unprocessed request exists regardless of time window
            if float(avail) - pending_qty < min_lvl:
                status = "REQUIRED"
                alerts.append(
                    {
                        "severity": "HIGH",
                        "item": item["item_name"],
                        "message": f"{item['item_name']} requested ({pending_qty:g}) and projected stock falls below minimum ({min_lvl:g}).",
                    }
                )
            else:
                status = "REQUESTED"
                alerts.append(
                    {
                        "severity": "MEDIUM",
                        "item": item["item_name"],
                        "message": f"Unprocessed staff request for {item['item_name']} ({pending_qty:g} units).",
                    }
                )
        elif float(avail) < min_lvl:
            status = "REQUIRED"
            alerts.append(
                {
                    "severity": "HIGH",
                    "item": item["item_name"],
                    "message": f"{item['item_name']} stock ({avail:g}) is below minimum ({min_lvl:g}).",
                }
            )
        else:
            status = "AVAILABLE"

        reconciled.append(
            {
                **item,
                "pending_requested_qty": pending_qty,
                "pending_request_count": len(pending_reqs),
                "computed_status": status,
                "last_requester": pending_reqs[0]["staff_member"] if pending_reqs else None,
                "last_request_at": pending_reqs[0]["requested_at"] if pending_reqs else None,
            }
        )

    # Determine overall report confidence — NEVER declare "Nothing required" if items are UNKNOWN/PENDING/NEEDS_VERIFICATION!
    statuses = {r["computed_status"] for r in reconciled}
    if not reconciled:
        overall_decision = "INSUFFICIENT_INFORMATION"
        summary_message = "No inventory records available. Cannot report 'Nothing required'."
    elif "REQUIRED" in statuses or "REQUESTED" in statuses:
        overall_decision = "ACTION_REQUIRED"
        summary_message = "Items are required or have unprocessed staff requests."
    elif "UNKNOWN" in statuses or "NEEDS_VERIFICATION" in statuses or "PENDING" in statuses:
        overall_decision = "INSUFFICIENT_INFORMATION"
        summary_message = "Insufficient or unverified inventory data exists. Cannot report 'All Clear'."
    else:
        overall_decision = "ALL_AVAILABLE"
        summary_message = "All tracked inventory items verified above minimum levels with zero pending requests."

    return {
        "overall_decision": overall_decision,
        "summary_message": summary_message,
        "items": reconciled,
        "requests": requests,
        "alerts": alerts,
    }
