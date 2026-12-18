"""Rate-limited Assessment Hotel API client with strict error handling and simulator transport."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

from .config import settings
from .database import db

logger = logging.getLogger("hotel.api_client")


class HotelAPIError(Exception):
    """Base API error."""

    def __init__(self, message: str, status_code: int | None = None, payload: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class HotelSimulationNotRunningError(HotelAPIError):
    """Raised when the assessment API returns 409 (no hotel day running or day ended)."""


class HotelAuthError(HotelAPIError):
    """Raised on 401/403 authentication errors."""


class HotelRateLimitError(HotelAPIError):
    """Raised on 429 rate-limit errors after safe retry exhaustion."""


class RateLimiter:
    """Async token-bucket / minimum-spacing rate limiter to stay safely under 5 req/sec."""

    def __init__(self, rate_per_sec: float = 4.0) -> None:
        self.min_interval = 1.0 / max(rate_per_sec, 0.5)
        self._lock = asyncio.Lock()
        self._last_request_ts = 0.0

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            wait = self.min_interval - (now - self._last_request_ts)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_request_ts = time.monotonic()


@dataclass
class SimulatorHotelState:
    """Isolated in-memory simulation state ONLY used when mode == 'simulator' (testing/offline)."""

    active: bool = True
    finished: bool = False
    minutes: int = 6 * 60 + 5  # 06:05
    rooms: list[dict[str, Any]] = field(default_factory=list)
    bookings: list[dict[str, Any]] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    replies: dict[str, dict[str, Any]] = field(default_factory=dict)
    clean_jobs: dict[str, int] = field(default_factory=dict)
    repair_jobs: dict[str, int] = field(default_factory=dict)
    next_event_id: int = 1

    def hotel_time(self) -> str:
        h = (self.minutes // 60) % 24
        m = self.minutes % 60
        return f"{h:02d}:{m:02d}"

    def reset_default(self) -> None:
        self.active = True
        self.finished = False
        self.minutes = 6 * 60 + 5
        self.rooms = []
        for floor in range(1, 5):
            for idx in range(1, 6):
                num = f"{floor}0{idx}"
                rtype = "single" if idx in (1, 2) else ("double" if idx in (3, 4) else "family")
                self.rooms.append(
                    {
                        "room": num,
                        "floor": floor,
                        "type": rtype,
                        "occupied_by": None,
                        "clean": num not in ("102", "403"),
                        "cleaner_inside": False,
                    }
                )
        self.bookings = [
            {
                "booking_id": "SIM-B101",
                "guest": "Elena Rostova",
                "room_type": "single",
                "children": 0,
                "step_free": True,
                "nights": 2,
                "status": "expected",
                "room": None,
                "comment": "Need step-free access on ground floor please",
                "arrival_time": "06:15",
            },
            {
                "booking_id": "SIM-B102",
                "guest": "Marcus Vance",
                "room_type": "double",
                "children": 0,
                "step_free": False,
                "nights": 1,
                "status": "expected",
                "room": None,
                "comment": "Quiet high floor room away from street if possible",
                "arrival_time": "06:30",
            },
        ]
        self.events = []
        self.replies = {}
        self.clean_jobs = {}
        self.repair_jobs = {}
        self.next_event_id = 1

    def push_event(self, ev_type: str, data: dict[str, Any]) -> dict[str, Any]:
        ev = {
            "event_id": f"E{self.next_event_id}",
            "type": ev_type,
            "occurred_at": self.hotel_time(),
            "data": data,
        }
        self.next_event_id += 1
        self.events.append(ev)
        return ev

    def advance_minutes(self, delta: int) -> None:
        self.minutes += delta
        for room_num, finish_min in list(self.clean_jobs.items()):
            if self.minutes >= finish_min:
                del self.clean_jobs[room_num]
                for r in self.rooms:
                    if str(r["room"]) == str(room_num):
                        r["clean"] = True
                        r["cleaner_inside"] = False
                self.push_event("cleaning.finished", {"room": room_num})
        for room_num, finish_min in list(self.repair_jobs.items()):
            if self.minutes >= finish_min:
                del self.repair_jobs[room_num]
                self.push_event("repair.finished", {"room": room_num})


class HotelAPIClient:
    """Dedicated client wrapping all interactions with the Azzurro Assessment Hotel API."""

    def __init__(self, base_url: str | None = None, api_key: str | None = None) -> None:
        self.base_url = (base_url or settings.HOTEL_API_BASE_URL).rstrip("/")
        self.api_key = api_key if api_key is not None else settings.HOTEL_API_KEY
        self.mode: str = "live"  # "live" or "simulator"
        self.rate_limiter = RateLimiter(settings.API_RATE_LIMIT_PER_SEC)
        self._client: httpx.AsyncClient | None = None
        self.sim = SimulatorHotelState()
        self.sim.reset_default()

        # Health telemetry
        self.last_hotel_time: str | None = None
        self.last_error: str | None = None
        self.api_reachable: bool | None = None
        self.simulation_running: bool | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
                timeout=httpx.Timeout(10.0, connect=5.0),
            )
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    def set_mode(self, mode: str) -> None:
        if mode not in ("live", "simulator"):
            raise ValueError("mode must be 'live' or 'simulator'")
        self.mode = mode
        logger.info("API client switched to mode=%s", mode)

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        allow_retry: bool = False,
    ) -> dict[str, Any]:
        if self.mode == "simulator":
            return self._simulator_dispatch(method, path, params=params, json_body=json_body)

        if not self.api_key:
            self.api_reachable = False
            self.last_error = "HOTEL_API_KEY is not configured"
            raise HotelAuthError("HOTEL_API_KEY is not configured", status_code=401)

        attempts = 3 if allow_retry and method.upper() == "GET" else 1
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            await self.rate_limiter.acquire()
            start = time.perf_counter()
            status_code: int | None = None
            try:
                client = await self._get_client()
                resp = await client.request(method, path, params=params, json=json_body)
                status_code = resp.status_code
                elapsed_ms = (time.perf_counter() - start) * 1000.0

                try:
                    data = resp.json() if resp.content else {}
                except ValueError:
                    data = {"raw": resp.text}

                ht = data.get("hotel_time") if isinstance(data, dict) else None
                if ht:
                    self.last_hotel_time = ht

                if resp.status_code in (409, 410):
                    msg = data.get("error", "Simulation day is not running") if isinstance(data, dict) else str(data)
                    self.api_reachable = True
                    self.simulation_running = False
                    self.last_error = msg
                    db.log_api_call(method, path, status_code, ht, elapsed_ms, msg)
                    raise HotelSimulationNotRunningError(msg, status_code=resp.status_code, payload=data)

                if resp.status_code in (401, 403):
                    msg = data.get("error", "Authentication failed") if isinstance(data, dict) else str(data)
                    self.api_reachable = True
                    self.last_error = msg
                    db.log_api_call(method, path, status_code, ht, elapsed_ms, msg)
                    raise HotelAuthError(msg, status_code=resp.status_code, payload=data)

                if resp.status_code == 429:
                    msg = "Rate limit exceeded (429)"
                    db.log_api_call(method, path, status_code, ht, elapsed_ms, msg)
                    if attempt < attempts:
                        await asyncio.sleep(0.6 * attempt)
                        continue
                    self.last_error = msg
                    raise HotelRateLimitError(msg, status_code=429, payload=data)

                if resp.status_code >= 500:
                    msg = f"Upstream server error {resp.status_code}: {data}"
                    db.log_api_call(method, path, status_code, ht, elapsed_ms, msg)
                    if attempt < attempts:
                        await asyncio.sleep(0.5 * attempt)
                        continue
                    self.last_error = msg
                    raise HotelAPIError(msg, status_code=resp.status_code, payload=data)

                if resp.status_code >= 400:
                    msg = data.get("error", f"HTTP {resp.status_code}") if isinstance(data, dict) else str(data)
                    self.api_reachable = True
                    self.last_error = msg
                    db.log_api_call(method, path, status_code, ht, elapsed_ms, msg)
                    raise HotelAPIError(msg, status_code=resp.status_code, payload=data)

                self.api_reachable = True
                self.simulation_running = True
                self.last_error = None
                db.log_api_call(method, path, status_code, ht, elapsed_ms, None)
                return data if isinstance(data, dict) else {"data": data}

            except (httpx.TimeoutException, httpx.RequestError) as exc:
                elapsed_ms = (time.perf_counter() - start) * 1000.0
                last_exc = exc
                err_msg = f"Network/timeout error calling {method} {path}: {exc}"
                db.log_api_call(method, path, status_code, self.last_hotel_time, elapsed_ms, err_msg)
                logger.warning("%s (attempt %d/%d)", err_msg, attempt, attempts)
                if attempt < attempts:
                    await asyncio.sleep(0.4 * attempt)
                    continue
                self.api_reachable = False
                self.last_error = err_msg
                raise HotelAPIError(err_msg) from exc

        raise HotelAPIError(f"Request failed: {last_exc}")

    # --- Exact Assessment API Methods ---

    async def get_status(self) -> dict[str, Any]:
        return await self._request("GET", "/status", allow_retry=True)

    async def get_rooms(self) -> dict[str, Any]:
        return await self._request("GET", "/rooms", allow_retry=True)

    async def get_bookings(self, page: int | None = None) -> dict[str, Any]:
        params = {"page": page} if page and page > 1 else None
        return await self._request("GET", "/bookings", params=params, allow_retry=True)

    async def get_events(self, after: str | int = "0") -> dict[str, Any]:
        return await self._request("GET", "/events", params={"after": str(after)}, allow_retry=True)

    async def assign_room(self, booking_id: str, room: str | int) -> dict[str, Any]:
        room_val: int | str = int(room) if str(room).isdigit() else str(room)
        return await self._request(
            "POST", "/assign", json_body={"booking_id": booking_id, "room": room_val}, allow_retry=False
        )

    async def clean_room(self, room: str | int) -> dict[str, Any]:
        room_val: int | str = int(room) if str(room).isdigit() else str(room)
        return await self._request("POST", "/clean", json_body={"room": room_val}, allow_retry=False)

    async def repair_room(self, room: str | int) -> dict[str, Any]:
        room_val: int | str = int(room) if str(room).isdigit() else str(room)
        return await self._request("POST", "/repair", json_body={"room": room_val}, allow_retry=False)

    async def reply_message(
        self, message_id: str, text: str, topics: list[str], escalate: bool
    ) -> dict[str, Any]:
        return await self._request(
            "POST",
            "/reply",
            json_body={
                "message_id": message_id,
                "text": text,
                "topics": topics,
                "escalate": bool(escalate),
            },
            allow_retry=False,
        )

    # --- Isolated Simulator Transport (only used in simulator/test mode) ---

    def _simulator_dispatch(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.sim.active:
            raise HotelSimulationNotRunningError(
                "Simulator day is not running", status_code=409, payload={"error": "No hotel day is running"}
            )
        ht = self.sim.hotel_time()
        self.api_reachable = True
        self.simulation_running = not self.sim.finished
        self.last_hotel_time = ht
        self.last_error = None

        if method == "GET" and path == "/status":
            return {"finished": self.sim.finished, "hotel_time": ht}
        if method == "GET" and path == "/rooms":
            return {"rooms": list(self.sim.rooms), "hotel_time": ht}
        if method == "GET" and path == "/bookings":
            all_b = list(self.sim.bookings)
            page_size = 8
            total_pages = max(1, (len(all_b) + page_size - 1) // page_size)
            page = int((params or {}).get("page") or 1)
            page = max(1, min(page, total_pages))
            start = (page - 1) * page_size
            return {
                "bookings": all_b[start : start + page_size],
                "page": page,
                "pages": total_pages,
                "hotel_time": ht,
            }
        if method == "GET" and path == "/events":
            after_raw = str((params or {}).get("after", "0"))
            after_num = int(after_raw[1:]) if after_raw.startswith("E") and after_raw[1:].isdigit() else (int(after_raw) if after_raw.isdigit() else 0)
            chunk = [
                e
                for e in self.sim.events
                if (int(str(e["event_id"])[1:]) if str(e["event_id"]).startswith("E") else int(e["event_id"])) > after_num
            ][:50]
            nxt = chunk[-1]["event_id"] if chunk else after_raw
            return {"events": chunk, "next": nxt, "hotel_time": ht}
        if method == "POST" and path == "/assign":
            bid = str((json_body or {}).get("booking_id"))
            room = str((json_body or {}).get("room"))
            for r in self.sim.rooms:
                if r.get("occupied_by") == bid:
                    r["occupied_by"] = None
            for r in self.sim.rooms:
                if str(r["room"]) == room:
                    r["occupied_by"] = bid
            for b in self.sim.bookings:
                if str(b["booking_id"]) == bid:
                    b["room"] = room
            return {"ok": True, "booking_id": bid, "room": room, "hotel_time": ht}
        if method == "POST" and path == "/clean":
            room = str((json_body or {}).get("room"))
            for r in self.sim.rooms:
                if str(r["room"]) == room:
                    r["cleaner_inside"] = True
            self.sim.clean_jobs[room] = self.sim.minutes + 30
            return {"ok": True, "room": room, "hotel_time": ht}
        if method == "POST" and path == "/repair":
            room = str((json_body or {}).get("room"))
            self.sim.repair_jobs[room] = self.sim.minutes + 45
            return {"ok": True, "room": room, "hotel_time": ht}
        if method == "POST" and path == "/reply":
            mid = str((json_body or {}).get("message_id"))
            if mid in self.sim.replies:
                raise HotelAPIError("Already replied to message", status_code=409)
            self.sim.replies[mid] = dict(json_body or {})
            return {"ok": True, "message_id": mid, "hotel_time": ht}
        raise HotelAPIError(f"Unknown simulator path {method} {path}", status_code=404)


api_client = HotelAPIClient()
