# Smart Hotel Operations & Management System

A full-stack autonomous hotel operations platform built with **React + Tailwind CSS**, **Python + FastAPI**, and **SQLite (WAL)**, integrating directly with the **Azzurro Hotels API** to operate a 20-room, 4-floor hotel for a full simulated day (`06:00`–`22:00`) while solving core real-world hospitality workflows.

---

## Key Capabilities

### 1. Autonomous Hotel Day Simulation Engine
- **Continuous API Synchronization**: Rate-limited (`<= 4 req/s`) async `httpx` client draining cursor-paginated `/events`, hourly multi-page `/bookings`, `/rooms`, and `/status` with transient `503` backoff, `POST` duplicate protection, and a SQLite `pending_messages` retry queue.
- **Constraint-Aware Room Assignment & Automated Exchanges**: Enforces room size hierarchy (`single < double < family`), `step_free` accessibility (Floor 1 preservation), natural-language guest preferences (heights `max_floor`, street noise `min_floor`, quiet rooms, extra/bigger/smaller bed requests, companion proximity), silent-rejection detection via `/rooms`, automatic room exchanges, agreed upgrade waitlists, and an interactive **Operator Decision Modal** when human intervention is required.
- **Housekeeping & Maintenance Dispatch**: Respects the 2-cleaner concurrency limit and 4-hour turnaround SLA (never entering occupied rooms), prioritizes notice-blocked and relocation rooms, and dispatches the single repair technician by incident severity.
- **Safe Guest Messaging & Notice Handling**: Multilingual topic classification (`room_problem`, `noise`, `late_arrival`, `early_checkin`, `refund`, `lost_property`, `safety`, `question`), strict escalation (`escalate=True` only for `refund` or `safety`, never promising refunds), and automated parsing/relocation/cleaning for mid-day timed inspection notices.

### 2. Five Real-World Hospitality Operations Modules
1. **Recurring Guest Complaints & Root-Cause Investigation**: Distinguishes *Cleaning Completed* from *Source Investigated*, *Root Cause Identified*, *Corrective Action Completed*, and *Verified Resolved*—requiring root-cause checklists (drains, dampness, hidden leaks, mould, AC) before closing recurring room issues.
2. **Proof-of-Work Verification & Offline Sync**: Computes **SHA-256** and **64-bit `dhash` perceptual image hashes** (via Pillow) to flag duplicate/near-duplicate cleaner photos for **human review** rather than automatic blame, plus an idempotent offline sync queue (`/api/housekeeping/offline-sync` via `client_submission_id`). *(API Limitation explicitly handled: Azzurro `POST /clean` has no image field, so proof storage runs in the backend.)*
3. **Proactive Daily Inventory ("Items Needed")**: Evaluates all staff requests outside fixed time windows and reports explicit states (`REQUIRED`, `REQUESTED`, `AVAILABLE`, `PENDING`, `UNKNOWN`, `NEEDS_VERIFICATION`)—never reporting *"Nothing required"* when stock data is missing or unverified.
4. **2 AM Multi-Property Incident Triage**: Centralizes incidents across 4 properties with severity scoring (`CRITICAL`–`LOW`), ceiling-leak electrical/structural safety prompts, trapped-guest door checks, shift-aware staff allocation (overnight cleaner vs. 14:00 day maintenance vs. on-call emergency), and human escalation.
5. **Fair Guest Review Investigation & Analytics**: Matches negative reviews against housekeeping tasks, proof photos, and reception complaints to pinpoint missing evidence or training improvements without unfair staff blame.

---

## Architecture & Tech Stack

```text
React 18 + Vite + Tailwind CSS (Frontend :5173)
        │  REST / JSON (Axios -> /api/*)
        ▼
Python 3.11 + FastAPI + Pydantic (Backend :8000)
   ├── AutomationEngine + Modular Domain Services
   ├── SQLite (WAL mode) operational & audit store
   └── Async HotelAPIClient (rate-limited, env credentials)
        │
        ▼
Azzurro Hotels API (/api/hotel/v1)
```

| Component | Location | Responsibility |
| :--- | :--- | :--- |
| API Client & Local Simulator | `backend/app/api_client.py` | Rate-limited `httpx` wrapper, `.env` Bearer auth, isolated `simulator` mode |
| Automation Loop | `backend/app/automation_engine.py` | Event draining, `/bookings` pagination, room exchanges, waitlists, timed notices |
| Room Optimization | `backend/app/room_management.py` | Natural-language constraint parser, scoring, multi-room exchange finder |
| Housekeeping & Proof | `backend/app/housekeeping.py`, `proof_verification.py` | 2-cleaner SLA scheduler, SHA-256 + `dhash` duplicate check, offline sync |
| Inventory & Complaints | `backend/app/inventory.py`, `complaint_management.py` | 6-status proactive inventory & root-cause complaint workflow |
| Triage, Maintenance & Reviews | `backend/app/incident_management.py`, `maintenance.py`, `review_management.py` | Message classifier, 2 AM multi-property triage, review evidence matcher |
| Dashboard Frontend | `frontend/src/` | 13 responsive views + live Decision Popup Modal + System Logs |

---

## Getting Started

### Prerequisites
- Python `3.11+`
- Node.js `18+` & `npm`

### 1. Environment Configuration
Copy `.env.example` to `.env` and add your API key (`.env` is gitignored and never exposed to the frontend):
```powershell
Copy-Item .env.example .env
```

### 2. Run the FastAPI Backend
```powershell
pip install -r backend/requirements.txt
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

### 3. Run the React Frontend
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser.

---

## Automated Verification

Run the backend test suite (uses the isolated in-memory `simulator` mode without touching the live API):
```powershell
python -m pytest backend/tests/test_scenarios.py -v
```
All 13 test scenarios verify recurring smell workflows, duplicate `dhash` photo warnings, offline sync idempotency, unknown/unprocessed inventory alerts, 2 AM emergency triage, API outage handling, Floor 1 wheelchair swaps, room rejection recovery, floor/size exchange rules, and operator decision popups.
