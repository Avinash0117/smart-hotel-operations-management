# Smart Hotel Operations & Management System

[![CI](https://github.com/Avinash0117/smart-hotel-operations-management/actions/workflows/ci.yml/badge.svg)](https://github.com/Avinash0117/smart-hotel-operations-management/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688)
![React](https://img.shields.io/badge/React-18-61DAFB)
![Tailwind CSS](https://img.shields.io/badge/Tailwind_CSS-3.4-38B2AC)
![License: MIT](https://img.shields.io/badge/License-MIT-green)

A full-stack autonomous hotel operations platform built with **React + Tailwind CSS**, **Python + FastAPI**, and **SQLite (WAL)**. It integrates with the **Azzurro Hotels Assessment API** to run a 20-room, 4-floor hotel across a complete simulated day (`06:00`–`22:00`) while solving five real-world hospitality operations challenges.

---

## Core Capabilities

### 1. Autonomous Hotel Simulation Engine
- **Resilient Live API Synchronization**: Async `httpx` client throttled safely (`<= 4 req/s` under the `5 req/s` ceiling), paginating `/events?after=...` and multi-page `/bookings` (`page=1..N`), retrying idempotent `GET` calls on transient `503`/timeouts, protecting non-idempotent `POST`s, and queuing failed guest replies in SQLite (`pending_messages`) for automatic retry.
- **Constraint-Aware Room Assignment & Exchanges**: Enforces room capacity (`single < double < family`), Floor 1 `step_free` accessibility, and natural-language preferences (heights `max_floor`, street noise `min_floor`, quiet rooms, bigger/smaller room requests, companion proximity). Detects silent rejections via `/rooms`, automatically exchanges unconstrained guests to free needed rooms, supports agreed upgrade waitlists, and raises an interactive **Decision Popup Modal** when human confirmation is required.
- **Housekeeping & Maintenance Scheduling**: Coordinates 2 cleaners within the 4-hour turnaround SLA (strictly blocking entry into occupied rooms), prioritizes urgent relocations and inspection holds, and dispatches the single repair person by severity.
- **Multilingual Guest Messaging & Timed Notices**: Classifies messages across all 8 required topics (`room_problem`, `noise`, `late_arrival`, `early_checkin`, `refund`, `lost_property`, `safety`, `question`), sets `escalate=True` strictly on `refund` or `safety` (never promising refunds), and executes automated room blocking, relocation, and cleaning for mid-day notices.

### 2. Real-World Hospitality Operations Modules
| Requirement | Operational Problem Solved | Implementation |
| :--- | :--- | :--- |
| **1. Recurring Smells** | Cleaning alone does not fix drainage, dampness, leaks, mould, or HVAC faults | Separates cleaning from root-cause inspection, checklist tracking, corrective action, and verification before closure |
| **2. Proof-of-Work & Offline Sync** | Reused photos & weak basement Wi-Fi without false accusations | Computes **SHA-256** + **64-bit `dhash`** similarity warnings for human review, plus idempotent offline sync (`client_submission_id`) |
| **3. Proactive Inventory** | Fixed time windows drop requests; missing stock reads falsely as "all clear" | Captures all requests regardless of window; reports `REQUIRED`, `REQUESTED`, `AVAILABLE`, `PENDING`, `UNKNOWN`, `NEEDS_VERIFICATION` |
| **4. 2 AM Multi-Property Triage** | One night receptionist across 4 properties with limited overnight staff | Prioritizes `CRITICAL`–`LOW`, enforces ceiling-leak/door-lock safety checks, respects staff shifts, escalates safety/refunds to humans |
| **5. Fair Review Investigation** | Negative cleanliness reviews triggering blame without evidence | Cross-matches reviews against housekeeping logs, photos, and complaints to surface missing evidence & training gaps |

> **API Limitation Transparency**: Because the Azzurro Assessment API `POST /clean` endpoint accepts only a room number and does not support binary photo uploads, proof images and perceptual duplicate checks are stored and verified locally in the FastAPI backend alongside operational audit records.

---

## System Architecture

```text
React 18 + Vite + Tailwind CSS (:5173)
        │  REST / JSON (Axios -> /api/*)
        ▼
Python 3.11 + FastAPI + Pydantic (:8000)
   ├── AutomationEngine & Domain Services
   ├── SQLite (WAL mode) operational, audit & retry store
   └── Rate-limited HotelAPIClient (Bearer auth from .env)
        │
        ▼
Azzurro Hotels API (/api/hotel/v1)
```

---

## Project Structure

```text
├── .github/workflows/ci.yml        # Automated CI: pytest + Vite production build
├── .env.example                    # Environment template (secrets excluded from Git)
├── backend/
│   ├── app/
│   │   ├── api_client.py           # Rate-limited async client + isolated simulator mode
│   │   ├── automation_engine.py    # Event loop, /bookings pagination, exchanges, notices
│   │   ├── room_management.py      # Constraint parser, scoring & multi-hop exchange finder
│   │   ├── housekeeping.py         # 2-cleaner SLA scheduler & occupancy safety guard
│   │   ├── proof_verification.py   # SHA-256 + dhash duplicate detector & offline batch sync
│   │   ├── inventory.py            # 6-status proactive "Items Needed" reporting engine
│   │   ├── complaint_management.py # Recurring room complaint & root-cause tracker
│   │   ├── incident_management.py  # Multilingual message classifier & 2 AM triage engine
│   │   ├── maintenance.py          # Single-technician priority dispatch queue
│   │   ├── review_management.py    # Evidence-matched guest review accountability analytics
│   │   ├── reporting.py            # Daily SLA & operational metrics aggregator
│   │   ├── database.py             # SQLite WAL schema & audit logging
│   │   ├── models.py               # Pydantic request validation schemas
│   │   └── main.py                 # FastAPI REST API endpoints
│   ├── requirements.txt
│   └── tests/test_scenarios.py     # 13 end-to-end & unit verification tests
└── frontend/
    └── src/
        ├── App.jsx                 # 13-panel responsive operations dashboard
        ├── api/client.js           # Backend Axios API wrapper
        └── components/             # Overview, DecisionPopupModal, Operations, Proof, Inventory, etc.
```

---

## Local Setup & Verification

### 1. Environment Setup
```powershell
Copy-Item .env.example .env
# Add your HOTEL_API_KEY inside .env (kept untracked by .gitignore)
```

### 2. Run Backend (FastAPI)
```powershell
pip install -r backend/requirements.txt
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

### 3. Run Frontend (React + Vite)
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173`.

### 4. Run Automated Tests
```powershell
python -m pytest backend/tests/test_scenarios.py -v
```

---

## License

Licensed under the [MIT License](LICENSE).
