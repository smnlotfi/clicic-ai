# API Reference, Deployment & Testing Guide

## 1. API Endpoints Overview

### Health & Observability
| Method | Path | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Liveness check |
| `GET` | `/health/ready` | Public | Readiness check (PostgreSQL + Redis) |
| `GET` | `/metrics` | Public | Prometheus-compatible application metrics |

### Authentication (`/auth`)
| Method | Path | Auth / CSRF | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/auth/register` | Public | Register a new patient account |
| `POST` | `/auth/login` | Public | Issue `access_token`, `refresh_token`, and `csrf_token` cookies |
| `POST` | `/auth/refresh` | Cookie + CSRF | Rotate refresh token (with reuse detection) |
| `POST` | `/auth/logout` | Cookie + CSRF | Revoke active session cookies |
| `GET` | `/auth/me` | Authenticated | Return current user profile and role |

### Patient & Appointments (`/appointments`)
| Method | Path | Auth / CSRF | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/appointments/doctors` | Authenticated | List doctors, specialties, and slot durations |
| `GET` | `/appointments/doctors/{doctor_id}/availability` | Authenticated | Compute free slots from `working_hours`, `time_blocks`, and `booked` appointments |
| `GET` | `/appointments` | Patient | List current patient's appointments |
| `POST` | `/appointments` | Patient + CSRF | Book appointment (supports `Idempotency-Key` header) |
| `PATCH` | `/appointments/{appointment_id}` | Patient + CSRF | Reschedule appointment |
| `DELETE` | `/appointments/{appointment_id}` | Patient + CSRF | Cancel appointment (enforces `CANCELLATION_MIN_HOURS`) |

### Doctor Portal (`/doctor`)
| Method | Path | Auth / CSRF | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/doctor/appointments` | Doctor | List appointments assigned to the doctor |
| `GET` | `/doctor/appointments/{id}/summary` | Doctor | Decrypt and return AI pre-visit summary (audit logged) |
| `GET` | `/doctor/working-hours` | Doctor | List weekly working hours |
| `PUT` | `/doctor/working-hours` | Doctor + CSRF | Replace weekly working hours (validates overlaps & ranges) |
| `GET` | `/doctor/time-blocks` | Doctor | List blocked intervals |
| `POST` | `/doctor/time-blocks` | Doctor + CSRF | Block a date/time interval |
| `DELETE` | `/doctor/time-blocks/{block_id}` | Doctor + CSRF | Remove a time block |

### Admin Portal (`/admin`)
| Method | Path | Auth / CSRF | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/admin/metrics` | Admin | AI runs, avg latency, error rate, token usage, daily/total USD cost, fallback count |
| `GET` | `/admin/channels` | Admin | Active/planned channel adapters & linked identity counts |
| `GET` | `/admin/config` | Admin | Read-only runtime settings & editable clinic info |
| `PUT` | `/admin/clinic-info` | Admin + CSRF | Update `hours`, `location`, `cancellation_policy`, `phone` |

### AI Chat & Webhooks
| Method | Path | Auth / CSRF | Description |
| :--- | :--- | :--- | :--- |
| `POST` | `/chat/messages` | Patient + CSRF | Synchronous AI agent turn |
| `POST` | `/chat/messages/stream` | Patient + CSRF | SSE streaming AI agent turn (`event: delta`, `event: done`) |
| `GET` | `/chat/history` | Patient | Retrieve conversation messages |
| `POST` | `/webhooks/{channel}` | Webhook Secret | Inbound channel webhook (e.g., `/webhooks/telegram`) |

---

## 2. Docker Compose & Server Deployment

### Required `.env` Settings for Docker Compose
When running via `docker compose`, service hostnames (`postgres` and `redis`) must be used instead of `localhost` or local bridge IPs:

```env
POSTGRES_DB=clinic_ai
POSTGRES_USER=admin
POSTGRES_PASSWORD=admin
CLINIC_APP_PASSWORD=admin

DATABASE_URL=postgresql+asyncpg://clinic_app:admin@postgres:5432/clinic_ai
DATABASE_MIGRATION_URL=postgresql+asyncpg://admin:admin@postgres:5432/clinic_ai
REDIS_URL=redis://redis:6379/0

# Add your server public IP or domain:
ALLOWED_HOSTS=localhost,127.0.0.1,backend,YOUR_SERVER_IP
ALLOWED_ORIGINS=http://localhost:3000,http://127.0.0.1:3000,http://YOUR_SERVER_IP:3000
```

### Start / Update Commands
```bash
docker compose up -d --build
docker logs -f clicic-ai-backend-1
```
The backend entrypoint automatically runs:
1. `alembic upgrade head` (using `DATABASE_MIGRATION_URL`)
2. `python -m scripts.seed` (idempotent demo users, working hours, clinic info, and sample appointments)
3. `uvicorn app.main:app --host 0.0.0.0 --port 8000`

---

## 3. Testing & Load Benchmarking

### Run Full Automated Test Suite
```bash
# Inside Docker:
make test

# Or locally in backend/.venv:
cd backend
pytest -v
```

### Key Test Suites
- `test_phase1_db_constraints.py`: GiST exclusion constraints and schema invariants.
- `test_phase2_auth_isolation.py`: JWT tampering, CSRF enforcement, refresh token reuse detection, RBAC, and login rate limiting.
- `test_phase3_booking_engine.py`: Slot availability, working hours, and cancellation policy enforcement.
- `test_phase3b_5.py`: Row-Level Security isolation under `clinic_app`, encryption, and audit logging.
- `test_phase4_agent.py`: Emergency keyword/LLM guardrails, tool confirmation flow, and pre-visit summaries.
- `test_doctor_working_hours.py`: Doctor schedule CRUD, overlap detection, and RBAC.
- `test_admin_panel.py`: Admin metrics, channels, config, and clinic info updates.
- `test_load_concurrency.py`: Parallel booking race conditions and `Idempotency-Key` concurrency.

### Run Standalone Load Benchmark
```bash
cd backend
python -m scripts.load_test --base-url http://localhost:8000 --path /health --concurrency 20 --requests 200
```
