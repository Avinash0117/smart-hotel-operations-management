"""Proof-of-work photo verification, perceptual duplicate detection, and offline sync."""

from __future__ import annotations

import hashlib
import io
import json
import logging
from pathlib import Path
from typing import Any

from PIL import Image

from .config import settings
from .database import db, utc_now

logger = logging.getLogger("hotel.proof")


def compute_hashes(image_bytes: bytes) -> tuple[str, str]:
    """Return (sha256_hex, dhash_hex) for duplicate and near-duplicate photo detection."""
    sha256 = hashlib.sha256(image_bytes).hexdigest()
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            gray = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = list(gray.getdata())
            bits = 0
            idx = 0
            for row in range(8):
                offset = row * 9
                for col in range(8):
                    if pixels[offset + col] > pixels[offset + col + 1]:
                        bits |= 1 << idx
                    idx += 1
            dhash = f"{bits:016x}"
    except Exception:
        # Fallback if non-standard/corrupted image payload is uploaded during testing
        dhash = sha256[:16]
    return sha256, dhash


def hamming_similarity(hex_a: str, hex_b: str) -> float:
    try:
        val = int(hex_a, 16) ^ int(hex_b, 16)
        dist = val.bit_count()
        return max(0.0, 1.0 - (dist / 64.0))
    except ValueError:
        return 0.0


def submit_task_proof(
    task_id: int,
    cleaner_id: str,
    image_bytes: bytes,
    filename: str = "proof.jpg",
    client_submission_id: str | None = None,
) -> dict[str, Any]:
    """Save proof photo, detect duplicates/near-duplicates, and flag for human verification."""
    with db.connect() as conn:
        task = conn.execute("SELECT * FROM housekeeping_tasks WHERE id = ?", (task_id,)).fetchone()
        if not task:
            raise ValueError(f"Housekeeping task {task_id} not found")

        if client_submission_id and task["client_submission_id"] == client_submission_id:
            existing_photo = conn.execute(
                "SELECT * FROM proof_photos WHERE task_id = ? ORDER BY id DESC LIMIT 1", (task_id,)
            ).fetchone()
            if existing_photo:
                return {"task": dict(task), "photo": dict(existing_photo), "deduplicated": True}

        sha256_hash, phash = compute_hashes(image_bytes)
        prev_photos = conn.execute("SELECT * FROM proof_photos").fetchall()

        duplicate_warning = False
        similar_photo_id: int | None = None
        best_sim = 0.0

        for prev in prev_photos:
            if prev["sha256_hash"] == sha256_hash:
                duplicate_warning = True
                similar_photo_id = prev["id"]
                best_sim = 1.0
                break
            sim = hamming_similarity(phash, prev["perceptual_hash"])
            if sim >= 0.875 and sim > best_sim:
                duplicate_warning = True
                similar_photo_id = prev["id"]
                best_sim = sim

        safe_name = f"task_{task_id}_{int(len(prev_photos) + 1)}_{Path(filename).name}"
        dest_path = settings.UPLOAD_DIR / safe_name
        dest_path.write_bytes(image_bytes)

        review_status = "NEEDS_HUMAN_VERIFICATION" if duplicate_warning else "PENDING_REVIEW"
        verif_status = "DUPLICATE_FLAGGED" if duplicate_warning else "EVIDENCE_SUBMITTED"
        now = utc_now()

        cur = conn.execute(
            """
            INSERT INTO proof_photos (
                task_id, property_id, room_number, cleaner_id, file_path,
                sha256_hash, perceptual_hash, duplicate_warning, similar_to_photo_id,
                similarity_score, review_status, submitted_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                task["property_id"],
                task["room_number"],
                cleaner_id or task["cleaner_id"],
                str(dest_path),
                sha256_hash,
                phash,
                1 if duplicate_warning else 0,
                similar_photo_id,
                round(best_sim, 3),
                review_status,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE housekeeping_tasks
            SET status = 'COMPLETED', verification_status = ?, submitted_at = ?,
                client_submission_id = COALESCE(client_submission_id, ?)
            WHERE id = ?
            """,
            (verif_status, now, client_submission_id, task_id),
        )
        photo_row = conn.execute("SELECT * FROM proof_photos WHERE id = ?", (cur.lastrowid,)).fetchone()
        updated_task = conn.execute("SELECT * FROM housekeeping_tasks WHERE id = ?", (task_id,)).fetchone()

    if duplicate_warning:
        logger.warning(
            "Duplicate/similar proof photo flagged for task=%s room=%s (similarity=%.2f, matches photo=%s). Requires human review.",
            task_id,
            task["room_number"],
            best_sim,
            similar_photo_id,
        )

    return {
        "task": {**dict(updated_task), "activities": json.loads(updated_task["activities_json"])},
        "photo": dict(photo_row),
        "duplicate_warning": duplicate_warning,
        "deduplicated": False,
    }


def list_proof_photos() -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM proof_photos ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]


def review_proof_photo(photo_id: int, review_status: str, reviewer_notes: str = "") -> dict[str, Any]:
    with db.connect() as conn:
        photo = conn.execute("SELECT * FROM proof_photos WHERE id = ?", (photo_id,)).fetchone()
        if not photo:
            raise ValueError(f"Photo {photo_id} not found")

        conn.execute(
            "UPDATE proof_photos SET review_status = ?, reviewer_notes = ? WHERE id = ?",
            (review_status, reviewer_notes, photo_id),
        )
        conn.execute(
            "UPDATE housekeeping_tasks SET verification_status = ? WHERE id = ?",
            (review_status, photo["task_id"]),
        )
        updated = conn.execute("SELECT * FROM proof_photos WHERE id = ?", (photo_id,)).fetchone()
    return dict(updated)


def get_verification_summary() -> dict[str, Any]:
    with db.connect() as conn:
        tasks = [dict(r) for r in conn.execute("SELECT * FROM housekeeping_tasks").fetchall()]
        photos = [dict(r) for r in conn.execute("SELECT * FROM proof_photos").fetchall()]

    completed_no_photo = [
        t for t in tasks if t["status"] == "COMPLETED" and not any(p["task_id"] == t["id"] for p in photos)
    ]
    duplicate_warnings = [p for p in photos if p["duplicate_warning"]]
    awaiting_verification = [
        t for t in tasks if t["verification_status"] in ("AWAITING_EVIDENCE", "EVIDENCE_SUBMITTED", "DUPLICATE_FLAGGED")
    ]
    verified = [t for t in tasks if t["verification_status"] == "VERIFIED"]
    return {
        "total_tasks": len(tasks),
        "pending_tasks": sum(1 for t in tasks if t["status"] in ("PENDING", "IN_PROGRESS")),
        "completed_tasks": sum(1 for t in tasks if t["status"] == "COMPLETED"),
        "awaiting_verification": len(awaiting_verification),
        "verified_tasks": len(verified),
        "missing_photographs": len(completed_no_photo),
        "duplicate_photo_warnings": len(duplicate_warnings),
    }
