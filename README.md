# Smart Clinic AI

An AI-powered, bilingual (`fa` RTL / `en` LTR) smart clinic appointment & triage platform built with **FastAPI**, **PostgreSQL 16 (RLS + GiST)**, **Redis 7**, **LiteLLM**, and **Next.js**.

---

## Key Features

- **Patient Portal (`/patient`)**
  - Streaming AI medical receptionist (`SSE`) with 3-layer emergency guardrails (`115` escalation).
  - Two-step appointment booking/cancellation via AI (`propose_booking` -> explicit confirmation).
  - Direct slot picker respecting doctor working hours, `slot_minutes` alignment, and blocked intervals.
- **Doctor Portal (`/doctor`)**
  - Appointment list with decrypted AI-generated pre-visit clinical summaries.
  - Interactive weekly working-hours editor (`GET/PUT /doctor/working-hours`) and time-block manager.
- **Admin Portal (`/admin`)**
  - Real-time AI observability: total runs, average latency, error rate, prompt/completion tokens, fallback calls, and daily/total USD cost caps.
  - Multi-channel adapter status (`Web`, `Telegram`, plus planned `WhatsApp` & `Instagram`).
  - Runtime configuration view and editable clinic info (`hours`, `location`, `cancellation_policy`, `phone`).
- **Production-Grade Security & Concurrency**
  - HttpOnly JWT cookies + refresh token rotation with reuse detection + double-submit CSRF.
  - PostgreSQL `FORCE ROW LEVEL SECURITY` under restricted `clinic_app` role (`NOBYPASSRLS`).
  - Double-booking prevention via GiST exclusion constraints + per-doctor advisory locks + Redis `Idempotency-Key` locks.

---

## Architecture

```mermaid
flowchart LR
    Browser["Browser (fa RTL / en LTR)"] -->|"Same-Origin /api/*"| Next["Next.js Frontend (:3000)"]
    Next -->|"Internal Proxy"| API["FastAPI Backend (:8000)"]
    TG["Telegram Webhook"] -->|"/webhooks/telegram"| API

    API --> Guard["3-Layer Emergency Guardrails"]
    API --> Agent["LiteLLM Router + Tool Loop"]
    API --> Booking["Booking & Schedule Engine"]

    Booking --> PG[("PostgreSQL 16\nRLS + GiST + Triggers")]
    Agent --> PG
    API --> Redis[("Redis 7\nRate Limit + Locks")]
```

For full architectural details (RLS policies, concurrency model, encryption, and AI pipeline), see [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).  
For full endpoint specs, server deployment, and load testing, see [`docs/API_AND_DEPLOYMENT.md`](docs/API_AND_DEPLOYMENT.md).

---

## Quick Start (Docker Compose)

1. **Configure `.env`** (copy from `.env.example` and set your LLM key, e.g. `LLM_API_KEY`, `LLM_BASE_URL` if using a custom OpenAI-compatible endpoint, and `ALLOWED_HOSTS` / `ALLOWED_ORIGINS`):

```bash
cp .env.example .env
```

2. **Start all services** (PostgreSQL, Redis, FastAPI Backend, Next.js Frontend):

```bash
docker compose up -d --build
```

3. **Open the app:**
   - Frontend: `http://localhost:3000`
   - Backend Health: `http://localhost:8000/health`

---

## Demo Credentials

The backend entrypoint automatically runs `alembic upgrade head` and `python -m scripts.seed` on startup.

| Role | Email | Password | Portal |
| :--- | :--- | :--- | :--- |
| **Patient** | `ali@patient.local` | `ClinicDemo!2026` | `/patient` |
| **Patient** | `sara@patient.local` | `ClinicDemo!2026` | `/patient` |
| **Doctor** | `dr.sadeghi@clinic.local` | `ClinicDemo!2026` | `/doctor` |
| **Doctor** | `dr.ahmadi@clinic.local` | `ClinicDemo!2026` | `/doctor` |
| **Doctor** | `dr.karimi@clinic.local` | `ClinicDemo!2026` | `/doctor` |
| **Admin** | `admin@clinic.local` | `ClinicDemo!2026` | `/admin` |

---

## Testing & Linting

```bash
# Run full pytest suite (DB constraints, auth/RLS, agent, working hours, admin, concurrency)
make test

# Run Ruff linter
make lint

# Run standalone async load benchmark
docker compose exec backend python -m scripts.load_test --base-url http://localhost:8000 --path /health --concurrency 20 --requests 200
```

---

## Project Structure

```text
clinic/
├── README.md
├── docker-compose.yml
├── Makefile
├── .env.example
├── docs/
│   ├── ARCHITECTURE.md
│   └── API_AND_DEPLOYMENT.md
├── backend/
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── alembic/versions/        # 0001_initial_schema -> 0005_admin_role
│   ├── app/
│   │   ├── agent/               # Guardrails, LiteLLM router, tools, loop, service
│   │   ├── api/                 # auth, appointments, doctor, admin_metrics, chat, webhooks, health
│   │   ├── channels/            # web & telegram adapters + registry
│   │   ├── core/                # config, db (RLS), security, ratelimit, audit, metrics
│   │   ├── models/              # SQLAlchemy ORM models
│   │   ├── schemas/             # Pydantic schemas
│   │   └── services/            # appointments, availability, working_hours, time_blocks, summaries
│   ├── scripts/
│   │   ├── seed.py              # Idempotent demo data seeder
│   │   └── load_test.py         # Async HTTP load benchmark
│   └── tests/                   # Pytest integration, security, and concurrency suites
└── frontend/
    ├── Dockerfile
    └── src/
        ├── app/                 # /, /patient, /doctor, /admin, /api/[...path] proxy
        ├── components/          # PortalShell, LanguageToggle, Toast
        └── lib/                 # api.ts, i18n.ts
```
