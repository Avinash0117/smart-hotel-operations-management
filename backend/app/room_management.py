"""Room suitability, guest comment parsing, and assignment optimization engine."""

from __future__ import annotations

import re
from typing import Any

ROOM_TYPE_RANK = {"single": 1, "double": 2, "family": 3}


def parse_hotel_minutes(hotel_time: str | None) -> int | None:
    """Parse 'HH:MM' (or ISO timestamp containing HH:MM) into minutes since 00:00."""
    if not hotel_time:
        return None
    m = re.search(r"(\d{1,2}):(\d{2})", str(hotel_time))
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def format_hotel_minutes(minutes: int) -> str:
    h = (minutes // 60) % 24
    m = minutes % 60
    return f"{h:02d}:{m:02d}"


def infer_room_meta(room: dict[str, Any]) -> tuple[str, int, str]:
    """Return (room_num_str, floor_int, room_type_str) cleanly."""
    rnum = str(room.get("room", ""))
    floor = room.get("floor")
    if floor is None and rnum.isdigit() and len(rnum) >= 3:
        floor = int(rnum[0])
    floor = int(floor or 1)

    rtype = room.get("type")
    if not rtype and rnum.isdigit():
        last = int(rnum[-1])
        rtype = "single" if last in (1, 2) else ("double" if last in (3, 4) else "family")
    return rnum, floor, str(rtype or "single").lower()


def parse_booking_requirements(booking: dict[str, Any]) -> dict[str, Any]:
    """Extract hard constraints and soft preferences from booking fields + free-text comment."""
    comment = (booking.get("comment") or "").lower()
    step_free = bool(booking.get("step_free"))

    step_free_keywords = (
        "step free",
        "step-free",
        "step_free",
        "wheelchair",
        "mobility",
        "no stairs",
        "cannot use stairs",
        "can't use stairs",
        "cant use stairs",
        "unable to use stairs",
        "avoid stairs",
        "cannot climb",
        "can't climb",
        "unable to climb",
        "ground floor",
        "floor 1 only",
        "first floor only",
        "1st floor only",
        "crutches",
        "walker",
        "zimmer",
        "broken leg",
        "broken ankle",
        "bad knee",
        "knee injury",
        "accessible",
        "disability",
        "disabled",
        "elderly",
    )
    multi_low_floor_ok = any(
        k in comment for k in ("first or second", "1st or 2nd", "floor 1 or 2", "1 or 2", "second floor", "2nd floor")
    )
    if any(k in comment for k in step_free_keywords):
        if not multi_low_floor_ok or any(
            hard in comment
            for hard in (
                "wheelchair",
                "no stairs",
                "cannot use stairs",
                "can't use stairs",
                "cant use stairs",
                "unable to use stairs",
                "step free",
                "step-free",
                "step_free",
                "crutches",
                "walker",
                "zimmer",
                "ground floor",
            )
        ):
            step_free = True

    # Check explicit floor requests
    preferred_floor: int | None = None
    if step_free:
        preferred_floor = 1
    else:
        floor_match = re.search(r"(?:floor|level)\s*([1-4])|([1-4])(?:st|nd|rd|th)\s*floor", comment)
        if floor_match:
            preferred_floor = int(floor_match.group(1) or floor_match.group(2))

    prefer_high = any(
        k in comment
        for k in (
            "high floor",
            "top floor",
            "upper floor",
            "4th floor",
            "fourth floor",
            "good view",
            "nice view",
            "street noise",
            "traffic noise",
            "away from street",
            "away from the street",
            "away from road",
            "road noise",
        )
    )
    prefer_low = any(
        k in comment
        for k in (
            "low floor",
            "lower floor",
            "ground floor",
            "1st floor",
            "first floor",
            "stroller",
            "pram",
            "buggy",
            "heavy luggage",
            "scared of heights",
            "afraid of heights",
            "fear of heights",
            "vertigo",
            "acrophobia",
            "heights",
        )
    )

    # Max/Min floor constraints from guest comments
    max_floor: int | None = 1 if step_free else None
    min_floor: int | None = 1 if step_free else None
    word_to_floor = {
        "first": 1, "1st": 1, "1": 1,
        "second": 2, "2nd": 2, "2": 2,
        "third": 3, "3rd": 3, "3": 3,
        "fourth": 4, "4th": 4, "4": 4,
    }

    if max_floor is None:
        # "nothing above the second floor", "nothing above floor 2", "no higher than floor 2", "at most floor 2"
        m_above = re.search(
            r"(?:nothing|not|no higher|max|maximum|at most)\s+(?:above|higher than|over|than)?\s*(?:the\s*)?(?:floor\s*)?(first|1st|second|2nd|third|3rd|fourth|4th|[1-4])(?:\s*floor)?",
            comment,
        )
        # "floor 2 or lower", "2nd floor or below", "1st or 2nd floor", "floor 1 or 2"
        m_or_lower = re.search(
            r"(?:the\s*)?(?:floor\s*)?(first|1st|second|2nd|third|3rd|fourth|4th|[1-4])(?:\s*floor)?\s+or\s+(?:lower|below|under)",
            comment,
        )
        m_floor_num_lower = re.search(
            r"floor\s*([1-4])\s+or\s+(?:lower|below|under)",
            comment,
        )
        m_first_or_second = re.search(
            r"(?:first|1st)\s+or\s+(second|2nd)\s+floor|floor\s*1\s+or\s*(2)",
            comment,
        )
        # Strictly below/under floor N -> max_floor = N - 1 (e.g. "below floor 3" / "below the 3rd floor" -> max_floor 2)
        m_strict_below = re.search(
            r"(?:below|under|lower than)\s+(?:the\s*)?(?:floor\s*)?(second|2nd|third|3rd|fourth|4th|[2-4])(?:\s*floor)?",
            comment,
        )
        if m_above:
            max_floor = word_to_floor.get(m_above.group(1))
        elif m_or_lower:
            max_floor = word_to_floor.get(m_or_lower.group(1))
        elif m_floor_num_lower:
            max_floor = int(m_floor_num_lower.group(1))
        elif m_first_or_second:
            max_floor = 2
        elif m_strict_below:
            bval = word_to_floor.get(m_strict_below.group(1))
            if bval:
                max_floor = max(1, bval - 1)
        elif any(k in comment for k in ("scared of heights", "afraid of heights", "fear of heights", "vertigo", "acrophobia")):
            max_floor = 2
        elif any(k in comment for k in ("not top floor", "avoid top floor", "not the top floor")):
            max_floor = 3

    if min_floor is None:
        # "floor 3 or higher", "3rd floor or above", "floor 3+", "3rd or 4th floor"
        m_floor_plus = re.search(
            r"(?:floor|level)\s*([1-4])\s*(?:or\s*(?:higher|above|up)|\+)",
            comment,
        )
        m_ord_plus = re.search(
            r"(?:the\s*)?(first|1st|second|2nd|third|3rd|fourth|4th)\s*floor\s*(?:or\s*(?:higher|above|up)|\+)",
            comment,
        )
        m_at_least = re.search(
            r"(?:at least|minimum)\s+(?:the\s*)?(?:floor\s*)?(first|1st|second|2nd|third|3rd|fourth|4th|[1-4])(?:\s*floor)?",
            comment,
        )
        m_above_strict = re.search(
            r"(?:above|higher than)\s+(?:the\s*)?(?:floor\s*)?(first|1st|second|2nd|third|3rd|[1-3])(?:\s*floor)?",
            comment,
        )
        m_three_or_four = re.search(
            r"(?:third|3rd)\s+or\s+(?:fourth|4th)\s+floor|floor\s*3\s+or\s*4",
            comment,
        )
        if m_floor_plus:
            min_floor = int(m_floor_plus.group(1))
        elif m_ord_plus:
            min_floor = word_to_floor.get(m_ord_plus.group(1))
        elif m_at_least:
            min_floor = word_to_floor.get(m_at_least.group(1))
        elif m_three_or_four:
            min_floor = 3
        elif m_above_strict and "nothing above" not in comment and "no higher" not in comment:
            fval = word_to_floor.get(m_above_strict.group(1))
            if fval:
                min_floor = min(4, fval + 1)
        elif any(k in comment for k in ("top floor only", "fourth floor only", "4th floor only")):
            min_floor = 4

    # Prevent contradictory bounds
    if max_floor is not None and min_floor is not None and min_floor > max_floor:
        if step_free:
            min_floor = 1
            max_floor = 1
        else:
            min_floor = None

    prefer_quiet = any(
        k in comment
        for k in (
            "quiet",
            "light sleeper",
            "peaceful",
            "silent",
            "street noise",
            "traffic noise",
            "road noise",
            "keeps me awake",
            "away from street",
            "away from the street",
            "away from noise",
            "early start",
            "sleeping baby",
            "migraine",
            "night shift",
        )
    )
    require_bigger = any(
        k in comment
        for k in (
            "too small",
            "cramped",
            "not enough space",
            "no space",
            "bigger bed",
            "larger bed",
            "bigger room",
            "larger room",
            "joining me",
            "partner joining",
            "sister joining",
            "sister is joining",
            "brother joining",
            "friend joining",
            "husband joining",
            "wife joining",
            "two of us",
            "2 of us",
            "both of us",
            "need a double",
            "need a family room",
            "upgrade to a double",
            "upgrade to double",
            "upgrade to family",
        )
    )
    prefer_smaller = any(
        k in comment
        for k in (
            "too big",
            "too large",
            "smaller room",
            "smaller bed",
            "cozier",
            "cosier",
            "downsize",
            "downgrade",
            "just myself",
            "only me",
        )
    )
    prefer_bigger = (not prefer_smaller) and (
        require_bigger
        or any(
            k in comment
            for k in ("cot", "crib", "baby", "toddler", "extra bed", "rollaway", "foldaway", "spacious", "upgrade")
        )
    )
    wants_adjacent = any(
        k in comment
        for k in ("together", "next to", "next door", "adjacent", "same floor", "near my", "near ", "family room nearby", "travelling with")
    )

    raw_type = booking.get("room_type")
    unknown_type = not raw_type
    unknown_step_free = "step_free" not in booking or booking.get("step_free") is None
    booked_type = str(raw_type or "single").lower()
    min_rank = 1 if booking.get("allow_smaller_on_request") else ROOM_TYPE_RANK.get(booked_type, 1)
    if booking.get("min_rank_override"):
        min_rank = max(min_rank, int(booking["min_rank_override"]))
    strict_min_rank = max(min_rank, min(3, min_rank + 1)) if (require_bigger and not unknown_type) else min_rank
    preferred_max_rank = booking.get("preferred_max_rank")
    if prefer_smaller and preferred_max_rank is None:
        preferred_max_rank = max(1, ROOM_TYPE_RANK.get(booked_type, 1))
    children = int(booking.get("children") or 0)
    prefer_family_for_kids = (children >= 2 or (children >= 1 and prefer_bigger)) and not prefer_smaller
    has_strict_preference = bool(
        step_free
        or max_floor is not None
        or min_floor is not None
        or (require_bigger and not unknown_type)
        or (prefer_smaller and preferred_max_rank is not None)
    )

    return {
        "step_free": step_free,
        "unknown_step_free": unknown_step_free,
        "preferred_floor": preferred_floor,
        "max_floor": max_floor,
        "min_floor": min_floor,
        "prefer_high": prefer_high,
        "prefer_low": prefer_low,
        "prefer_quiet": prefer_quiet,
        "require_bigger": require_bigger,
        "prefer_smaller": prefer_smaller,
        "prefer_bigger": prefer_bigger or prefer_family_for_kids or unknown_type,
        "unknown_type": unknown_type,
        "prefer_family_for_kids": prefer_family_for_kids,
        "wants_adjacent": wants_adjacent,
        "min_rank": min_rank,
        "strict_min_rank": strict_min_rank,
        "preferred_max_rank": preferred_max_rank,
        "has_strict_preference": has_strict_preference,
        "booked_type": booked_type,
        "raw_comment": booking.get("comment") or "",
    }


def is_room_suitable(
    room: dict[str, Any],
    booking: dict[str, Any],
    blocked_rooms: set[str] | None = None,
    reserved_rooms: set[str] | None = None,
    strict_comments: bool = False,
) -> tuple[bool, str]:
    """Validate hard constraints: free, clean, no cleaner inside, size >= booked, step_free -> floor 1."""
    rnum, floor, rtype = infer_room_meta(room)
    excluded = {str(x) for x in (booking.get("excluded_rooms") or ())}
    if rnum in excluded:
        return False, "Room previously rejected for this booking"
    if blocked_rooms and rnum in blocked_rooms:
        return False, "Room is blocked/out-of-service"
    if reserved_rooms and rnum in reserved_rooms:
        return False, "Room is already reserved for another booking"
    if room.get("occupied_by"):
        return False, f"Occupied by {room.get('occupied_by')}"
    if not room.get("clean", False):
        return False, "Room is dirty"
    if room.get("cleaner_inside", False):
        return False, "Cleaner currently inside"

    reqs = parse_booking_requirements(booking)
    room_rank = ROOM_TYPE_RANK.get(rtype, 1)
    needed_rank = reqs["strict_min_rank"] if strict_comments else reqs["min_rank"]
    if room_rank < needed_rank:
        return False, f"Room type {rtype} is smaller than required"

    if reqs["step_free"] and floor != 1:
        return False, "Guest requires step-free access (Floor 1 only)"

    if strict_comments:
        if reqs["max_floor"] is not None and floor > reqs["max_floor"]:
            return False, f"Floor {floor} exceeds max_floor={reqs['max_floor']}"
        if reqs["min_floor"] is not None and floor < reqs["min_floor"]:
            return False, f"Floor {floor} below min_floor={reqs['min_floor']}"
        if reqs["preferred_max_rank"] is not None and room_rank > int(reqs["preferred_max_rank"]):
            return False, f"Room type {rtype} is larger than requested smaller room"

    return True, "OK"


def select_best_room(
    booking: dict[str, Any],
    rooms: list[dict[str, Any]],
    all_bookings: list[dict[str, Any]] | None = None,
    blocked_rooms: set[str] | None = None,
    reserved_rooms: set[str] | None = None,
    problem_rooms: set[str] | None = None,
    strict_comments: bool = False,
) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """Select the highest-scoring suitable clean room for a booking."""
    reqs = parse_booking_requirements(booking)
    candidates: list[tuple[float, dict[str, Any]]] = []

    # Check if companion booking already has a room
    companion_rooms: list[tuple[int, int]] = []
    if reqs["wants_adjacent"] and all_bookings:
        guest_parts = set((booking.get("guest") or "").lower().split())
        comment_lower = reqs["raw_comment"].lower()
        for other in all_bookings:
            if str(other.get("booking_id")) == str(booking.get("booking_id")):
                continue
            other_room = str(other.get("room") or "")
            if not other_room or not other_room.isdigit():
                continue
            other_guest = (other.get("guest") or "").lower()
            other_parts = set(other_guest.split())
            if other_guest in comment_lower or (guest_parts & other_parts):
                companion_rooms.append((int(other_room[0]), int(other_room)))

    for room in rooms:
        ok, _ = is_room_suitable(
            room,
            booking,
            blocked_rooms=blocked_rooms,
            reserved_rooms=reserved_rooms,
            strict_comments=strict_comments,
        )
        if not ok:
            continue

        rnum, floor, rtype = infer_room_meta(room)
        room_rank = ROOM_TYPE_RANK.get(rtype, 1)
        score = 100.0

        # Exact size match saves larger rooms for families, unless bigger/smaller room requested or type unknown
        size_diff = room_rank - reqs["min_rank"]
        if reqs["unknown_type"] and not reqs["prefer_smaller"]:
            # Never risk "room too small" when booking metadata is missing
            score += room_rank * 45.0
        elif reqs["prefer_smaller"]:
            score -= room_rank * 45.0
        elif reqs["prefer_bigger"]:
            score += (size_diff * 55.0) if size_diff > 0 else -40.0
        else:
            score -= size_diff * 20.0

        # Avoid wasting Floor 1 step-free rooms on confirmed non-step-free guests unless needed.
        # Keep the last clean Floor 1 room in reserve for confirmed step_free=True / rejected guests
        # when upper-floor clean rooms exist; otherwise let unknown_step_free use Floor 1.
        clean_free_floor1 = sum(
            1
            for cand in rooms
            if infer_room_meta(cand)[1] == 1
            and cand.get("clean", False)
            and not cand.get("occupied_by")
            and not cand.get("cleaner_inside", False)
            and (not blocked_rooms or str(cand.get("room")) not in blocked_rooms)
            and (not reserved_rooms or str(cand.get("room")) not in reserved_rooms)
        )
        if reqs["unknown_step_free"]:
            if clean_free_floor1 <= 1:
                score += -60.0 if floor == 1 else 25.0
            else:
                score += 80.0 if floor == 1 else -40.0
        elif not reqs["step_free"] and not reqs["prefer_low"] and floor == 1:
            score -= 120.0

        # Explicit floor preference & max/min floor bounds
        if reqs["preferred_floor"] is not None:
            score += 35.0 if floor == reqs["preferred_floor"] else -15.0
        if reqs["max_floor"] is not None:
            score += 50.0 if floor <= reqs["max_floor"] else -180.0
            # Preserve scarce Floor 1 step-free rooms when max_floor >= 2 (prefer Floor 2 over Floor 1!)
            if not reqs["step_free"] and reqs["max_floor"] >= 2 and floor == 2:
                score += 40.0
        if reqs["min_floor"] is not None:
            score += 50.0 if floor >= reqs["min_floor"] else -180.0

        # Gently preserve upper-floor capacity for future constrained guests by preferring Floor 2
        # slightly over Floor 3/4 ONLY if Floor 2 isn't nearly empty (keep >= 2 clean Floor 2 rooms if possible)
        if (
            not reqs["unknown_step_free"]
            and not reqs["step_free"]
            and reqs["max_floor"] is None
            and reqs["min_floor"] is None
            and not reqs["prefer_high"]
            and not reqs["prefer_low"]
            and not reqs["prefer_quiet"]
            and floor >= 2
        ):
            clean_free_on_floor = sum(
                1
                for cand in rooms
                if infer_room_meta(cand)[1] == floor
                and cand.get("clean", False)
                and not cand.get("occupied_by")
                and not cand.get("cleaner_inside", False)
                and (not blocked_rooms or str(cand.get("room")) not in blocked_rooms)
                and (not reserved_rooms or str(cand.get("room")) not in reserved_rooms)
            )
            score += min(clean_free_on_floor, 4) * 3.0

        if reqs["prefer_high"]:
            score += floor * 12.0
        if reqs["prefer_low"]:
            score += (5 - floor) * 8.0
        if reqs["prefer_quiet"]:
            score += floor * 6.0
            if rnum.endswith(("4", "5")):
                score += 4.0

        if companion_rooms:
            for c_floor, c_num in companion_rooms:
                if floor == c_floor:
                    score += 25.0
                if rnum.isdigit() and abs(int(rnum) - c_num) == 1:
                    score += 15.0

        if problem_rooms and rnum in problem_rooms:
            score -= 40.0

        candidates.append((score, room))

    if not candidates:
        return None, reqs

    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1], reqs


def find_room_exchange_candidate(
    arriving_booking: dict[str, Any],
    rooms: list[dict[str, Any]],
    bookings_by_id: dict[str, dict[str, Any]],
    blocked_rooms: set[str] | None = None,
    reserved_rooms: set[str] | None = None,
    problem_rooms: set[str] | None = None,
    allow_unknown_occupant: bool = False,
    floor1_only: bool = False,
    failed_exchanges: set[tuple[str, str]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """
    Find an occupied room matching all strict requirements of `arriving_booking`
    (step_free / Floor 1, max_floor, min_floor, strict_min_rank) whose current
    occupant can be safely relocated to an available clean room that satisfies
    ALL of that occupant's own constraints and booked size.

    Returns (target_room, occupant_booking, destination_room) or None.
    """
    arriving_reqs = parse_booking_requirements(arriving_booking)
    arriving_excluded = {str(x) for x in (arriving_booking.get("excluded_rooms") or ())}
    arriving_bid = str(arriving_booking.get("booking_id") or "")

    active_by_room: dict[str, dict[str, Any]] = {}
    by_guest_name: dict[str, dict[str, Any]] = {}
    for b in bookings_by_id.values():
        st = str(b.get("status") or "").lower()
        if st in ("checked_out", "cancelled", "left"):
            continue
        if b.get("room"):
            active_by_room[str(b["room"])] = b
        if b.get("guest"):
            by_guest_name[str(b["guest"])] = b

    all_bookings = list(bookings_by_id.values())
    ranked_swaps: list[tuple[tuple[int, int, int, int], dict[str, Any], dict[str, Any], dict[str, Any]]] = []

    for cand_room in rooms:
        rnum, floor, rtype = infer_room_meta(cand_room)
        if floor1_only and floor != 1:
            continue
        if blocked_rooms and rnum in blocked_rooms:
            continue
        if rnum in arriving_excluded:
            continue
        if cand_room.get("cleaner_inside"):
            continue

        occ = cand_room.get("occupied_by")
        if not occ:
            continue

        # Target room MUST strictly satisfy arriving_booking's requirements
        cand_rank = ROOM_TYPE_RANK.get(rtype, 1)
        if cand_rank < arriving_reqs["strict_min_rank"]:
            continue
        if arriving_reqs["preferred_max_rank"] is not None and cand_rank > int(arriving_reqs["preferred_max_rank"]):
            continue
        if arriving_reqs["step_free"] and floor != 1:
            continue
        if arriving_reqs["max_floor"] is not None and floor > arriving_reqs["max_floor"]:
            continue
        if arriving_reqs["min_floor"] is not None and floor < arriving_reqs["min_floor"]:
            continue

        occ_str = str(occ)
        occupant = bookings_by_id.get(occ_str) or active_by_room.get(rnum) or by_guest_name.get(occ_str)
        if occupant is None:
            occupant = {"booking_id": occ_str, "room": rnum, "status": "staying"}
        if str(occupant.get("booking_id") or "") == arriving_bid:
            continue
        if occupant.get("relocated_for_accessibility") or occupant.get("relocated_for_constraint"):
            continue

        occ_reqs = parse_booking_requirements(occupant)
        if occ_reqs["step_free"] and floor == 1:
            continue
        # Only swap non-constrained occupants (never break another guest's heights/noise/floor preference)
        if occ_reqs["has_strict_preference"] and floor != 1:
            continue
        if occ_reqs["unknown_step_free"] and not allow_unknown_occupant:
            continue

        # Destination room search for occupant: enforce occupant's own strict constraints + booked size
        occ_for_search = dict(occupant)
        if not occ_for_search.get("room_type"):
            occ_for_search["room_type"] = rtype
        occ_excluded = set(occ_for_search.get("excluded_rooms") or ())
        occ_excluded.add(rnum)
        if failed_exchanges:
            occ_bid_key = str(occupant.get("booking_id") or "")
            for f_bid, f_dest in failed_exchanges:
                if f_bid == occ_bid_key:
                    occ_excluded.add(str(f_dest))
        occ_for_search["excluded_rooms"] = occ_excluded

        # Only consider destination rooms outside Floor 1 when vacating Floor 1, or different floor when swapping floor constraint
        candidate_dest_rooms = [
            dr
            for dr in rooms
            if str(dr.get("room")) != rnum
            and (floor != 1 or infer_room_meta(dr)[1] >= 2)
        ]

        dest_room, _ = select_best_room(
            occ_for_search,
            candidate_dest_rooms,
            all_bookings=all_bookings,
            blocked_rooms=blocked_rooms,
            reserved_rooms=reserved_rooms,
            problem_rooms=problem_rooms,
            strict_comments=True,
        )
        if not dest_room:
            continue

        dest_floor = infer_room_meta(dest_room)[1]
        confirmed_occ_rank = 0 if not occ_reqs["unknown_step_free"] else 1
        occ_unconstrained_rank = 0 if not occ_reqs["has_strict_preference"] else 1
        size_waste = cand_rank - arriving_reqs["strict_min_rank"]
        prefer_floor2_for_heights = 0 if (arriving_reqs["max_floor"] == 2 and not arriving_reqs["step_free"] and floor == 2) else 1
        ranked_swaps.append(
            ((confirmed_occ_rank, occ_unconstrained_rank, prefer_floor2_for_heights, size_waste * 10 + dest_floor), cand_room, occupant, dest_room)
        )

    if not ranked_swaps:
        return None
    ranked_swaps.sort(key=lambda item: item[0])
    _, target_room, occupant, dest_room = ranked_swaps[0]
    return target_room, occupant, dest_room


def find_floor1_relocation_candidate(
    arriving_booking: dict[str, Any],
    rooms: list[dict[str, Any]],
    bookings_by_id: dict[str, dict[str, Any]],
    blocked_rooms: set[str] | None = None,
    reserved_rooms: set[str] | None = None,
    problem_rooms: set[str] | None = None,
    allow_unknown_occupant: bool = False,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    """Compatibility wrapper targeting Floor 1 relocations."""
    return find_room_exchange_candidate(
        arriving_booking,
        rooms,
        bookings_by_id,
        blocked_rooms=blocked_rooms,
        reserved_rooms=reserved_rooms,
        problem_rooms=problem_rooms,
        allow_unknown_occupant=allow_unknown_occupant,
        floor1_only=True,
    )


def list_exchange_options(
    target_booking: dict[str, Any],
    rooms: list[dict[str, Any]],
    bookings_by_id: dict[str, dict[str, Any]],
    blocked_rooms: set[str] | None = None,
    reserved_rooms: set[str] | None = None,
    failed_exchanges: set[tuple[str, str]] | None = None,
) -> list[dict[str, Any]]:
    """
    Build human-readable action suggestions for the backend popup when automation
    needs human confirmation (free matching rooms, 1-hop exchanges, or cascading
    Family -> Double -> Single chain options).
    """
    reqs = parse_booking_requirements(target_booking)
    suggestions: list[dict[str, Any]] = []

    # 1. Free clean rooms (strict + non-strict fallback)
    for r in rooms:
        rnum, floor, rtype = infer_room_meta(r)
        if r.get("occupied_by") or not r.get("clean", False) or r.get("cleaner_inside", False):
            continue
        if blocked_rooms and rnum in blocked_rooms:
            continue
        if ROOM_TYPE_RANK.get(rtype, 1) < reqs["min_rank"]:
            continue
        if reqs["step_free"] and floor != 1:
            continue
        suggestions.append(
            {
                "action_type": "assign_room",
                "target_room": rnum,
                "label": f"Assign clean room {rnum} (Floor {floor}, {rtype})",
            }
        )

    # 2. Direct exchange candidates (occupant in desired room -> free clean destination room)
    swap = find_room_exchange_candidate(
        target_booking,
        rooms,
        bookings_by_id,
        blocked_rooms=blocked_rooms,
        reserved_rooms=reserved_rooms,
        allow_unknown_occupant=True,
        failed_exchanges=failed_exchanges,
    )
    if swap:
        t_rm, occ_b, d_rm = swap
        suggestions.append(
            {
                "action_type": "exchange_and_assign",
                "target_room": str(t_rm["room"]),
                "swap_occupant_booking_id": str(occ_b.get("booking_id")),
                "swap_dest_room": str(d_rm["room"]),
                "label": (
                    f"Exchange {occ_b.get('guest', occ_b.get('booking_id'))}: "
                    f"move {t_rm['room']} -> {d_rm['room']}, then clean & assign {t_rm['room']}"
                ),
            }
        )

    # 3. Family -> Double -> Single cascade suggestion if guest wants family/bigger room
    if reqs["strict_min_rank"] >= 3:
        free_singles = [
            str(r["room"])
            for r in rooms
            if infer_room_meta(r)[2] == "single" and not r.get("occupied_by") and r.get("clean", False)
        ]
        if free_singles:
            for r in rooms:
                rnum, _, rtype = infer_room_meta(r)
                occ = r.get("occupied_by")
                if rtype == "double" and occ:
                    occ_b = bookings_by_id.get(str(occ), {"booking_id": str(occ)})
                    if str(occ_b.get("room_type") or "single").lower() == "single":
                        suggestions.append(
                            {
                                "action_type": "exchange_and_assign",
                                "target_room": rnum,
                                "swap_occupant_booking_id": str(occ_b.get("booking_id")),
                                "swap_dest_room": free_singles[0],
                                "label": (
                                    f"Step 1 (Single chain): Move {occ_b.get('guest', occ)} from double {rnum} -> single {free_singles[0]} to open a double room"
                                ),
                            }
                        )
                        break

    return suggestions[:6]
