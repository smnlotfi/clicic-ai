# Smart Clinic AI — System Architecture

## 1. High-Level Overview

Smart Clinic AI is a full-stack, bilingual (`fa` RTL / `en` LTR) medical appointment and AI triage assistant platform built with:

- **Frontend:** Next.js App Router + TypeScript + Tailwind CSS, acting as a UI layer and same-origin BFF proxy (`/api/*` -> `BACKEND_INTERNAL_URL`).
- **Backend:** FastAPI (Python 3.12, async SQLAlchemy 2.0, `asyncpg`) with strict security middleware, RBAC, and SSE streaming.
- **Database:** PostgreSQL 16 with **GiST exclusion constraints**, **trigger-level serialization**, **Row-Level Security (`FORCE ROW LEVEL SECURITY`)**, and **envelope-encrypted PII/summaries**.
- **Cache & Coordination:** Redis 7 for rate limiting, per-conversation locking, idempotency locks (`SET NX EX`), and token/cost caps.
- **AI Orchestration:** `litellm` Router with primary/fallback model deployments, 3-layer emergency guardrails, tool-calling with explicit patient confirmation (`pending_actions`), and pre-visit clinical summarization.

```mermaid
flowchart TB
    User["Patient / Doctor / Admin Browser"] -->|HTTPS / Same-Origin| NextJS["Next.js Frontend (:3000)"]
    TG["Telegram / Planned Webhooks"] -->|Webhook POST| FastAPI

    NextJS -->|"/api/* -> http://backend:8000/*"| FastAPI["FastAPI Backend (:8000)"]

    subgraph Security & Middleware
        FastAPI --> MW["TrustedHost + CORS + Security Headers + Body Limit"]
        MW --> Auth["JWT (HttpOnly Cookie) + Double-Submit CSRF + Rate Limit"]
    end

    Auth --> API["API Routers: auth, appointments, doctor, admin, chat, webhooks"]
    API --> Booking["Booking Engine"]
    API --> Agent["AI Agent Service"]
    API --> AdminSvc["Admin & Metrics"]

    Agent --> Guard["3-Layer Guardrails (Keyword + Moderation + LLM Classifier)"]
    Agent --> LLM["LiteLLM Router (Primary + Fallback)"]
    Agent --> Tools["Agent Tools (propose_booking, confirm_pending_action, availability)"]

    Booking --> PG[("PostgreSQL 16\nRLS + GiST Exclusion + Triggers")]
    Agent --> PG
    API --> Redis[("Redis 7\nRate Limit + Locks + Idempotency")]
    Worker["Reminder Background Worker"] --> PG
```

---

## 2. Database & Multi-Tenant Security Architecture

### 2.1 Role Separation & Row-Level Security (RLS)
- **Migration Role (`DATABASE_MIGRATION_URL`):** Table owner used by Alembic (`0001`–`0005`) for schema changes.
- **Runtime Role (`DATABASE_URL` -> `clinic_app`):** Non-superuser role with `NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`.
- **`FORCE ROW LEVEL SECURITY`:** Enabled on sensitive tables (`appointments`, `conversations`, `messages`, `appointment_summaries`, `time_blocks`, `pending_actions`).
- Every authenticated DB session executes `SET LOCAL app.user_id` and `SET LOCAL app.role` via `set_rls_context()`. Policies ensure:
  - Patients can only read/write their own appointments, conversations, and messages.
  - Doctors can only read appointments assigned to them, manage their own `working_hours` and `time_blocks`, and read summaries for their own appointments.
  - System/background tasks (`seed.py`, reminder worker) explicitly set `app.role = 'system'`.

### 2.2 Double-Booking Prevention & Concurrency Control
1. **GiST Exclusion Constraint:** `appointments` enforces `EXCLUDE USING gist (doctor_id WITH =, during WITH &&) WHERE (status = 'booked')`, guaranteeing at the database engine level that two booked appointments for the same doctor can never overlap.
2. **Trigger-Level Validation & Per-Doctor Serialization (`0004_trigger_rls_fix`):** Database triggers validate working hours and `time_blocks` atomically using `pg_advisory_xact_lock` per doctor, seeing all rows regardless of caller RLS scope.
3. **Slot-Grid Alignment:** `app/services/appointments.py` validates that requested start times align with `doctor.slot_minutes` and fall within the doctor's configured `working_hours`.
4. **Idempotent Booking (`Idempotency-Key`):** `POST /appointments` acquires a Redis `SET NX EX 60` lock per `(user_id, Idempotency-Key)` so concurrent duplicate clicks wait and receive the same created appointment rather than racing.

### 2.3 Encryption & Audit Logging
- **Envelope/Field Encryption:** Sensitive fields (e.g., pre-visit clinical summaries, channel tokens) use versioned symmetric keys configured via `DATA_ENCRYPTION_KEYS` and `ACTIVE_ENCRYPTION_KEY_ID` (`k1:...`), enabling zero-downtime key rotation.
- **Immutable Audit Trail:** `audit_log` records state-changing actions (`login`, `appointment_booked`, `appointment_cancelled`, `summary_read`, `time_block_created`, `working_hours_updated`, `clinic_info_updated`) with `actor_user_id`, resource identifiers, and request metadata.

---

## 3. AI Agent & Guardrail Pipeline

1. **Per-Conversation Lock:** `AgentService` acquires a Redis lock per conversation to serialize concurrent messages from the same user.
2. **3-Layer Emergency & Safety Guardrails:**
   - **Layer 1 (Keyword):** Fast deterministic check for critical emergency terms (chest pain, severe bleeding, suicidal ideation, etc.) in Persian and English.
   - **Layer 2 (Moderation):** OpenAI moderation check (automatically bypassed when a custom `LLM_BASE_URL` proxy is configured).
   - **Layer 3 (LLM Guard Classifier):** Structured classification using `LLM_MODEL_GUARD` to catch subtle medical emergencies and escalate immediately with the clinic's `EMERGENCY_NUMBER` (`115`).
3. **Tool-Calling with Two-Step Confirmation:**
   - The agent never books or cancels an appointment silently.
   - Booking/cancellation tools create a `pending_actions` record (`propose_booking` / `propose_cancellation`), and execution only happens after explicit user confirmation (`confirm_pending_action`).
4. **Streaming & Observability:**
   - `POST /chat/messages/stream` streams token deltas via Server-Sent Events (`event: delta`, `event: done`, `event: error`).
   - Every run logs `AgentRun` and `AgentStep` records (latency, prompt/completion tokens, USD cost, and accurate `fallback_used` detection) surfaced in `/admin`.
5. **Pre-Visit Clinical Summary:**
   - Once an appointment is booked via chat, an asynchronous summary task uses `LLM_MODEL_SUMMARY` to distill the conversation's symptoms and context into an encrypted `appointment_summaries` entry visible to the assigned doctor.

---

## 4. Multi-Channel Adapter Registry

- Channel adapters live under `app/channels/` and register in `app/channels/registry.py`.
- **Active Channels:** `web` (SSE streaming chat) and `telegram` (`/webhooks/telegram` with webhook secret verification and per-channel + per-user rate limits).
- **Planned / Ready-to-Wire Channels:** `whatsapp` and `instagram` webhooks are surfaced in `/admin/channels` with status `adapter_ready_pending`.

---

## 5. Frontend Architecture

- **Next.js App Router (`frontend/src/app/`):**
  - `/` — Login & Registration (with bilingual `fa`/`en` toggle).
  - `/patient` — Patient Portal (AI Chat with SSE streaming, Doctor & Slot picker, My Appointments).
  - `/doctor` — Doctor Portal (Upcoming Appointments, Encrypted Pre-Visit Summaries, Daily Working Hours editor, Time-Block manager).
  - `/admin` — Admin Portal (Token & Cost Metrics, Channel Status, Runtime Config & Editable Clinic Info).
- **Same-Origin API Proxy (`frontend/src/app/api/[...path]/route.ts`):** Forwards `/api/*` to `BACKEND_INTERNAL_URL` (`http://backend:8000` in Docker), preserving `Set-Cookie`, `X-CSRF-Token`, and SSE streams without exposing CORS complexity to the browser.
- **Token Refresh Deduplication (`frontend/src/lib/api.ts`):** Intercepts `401` responses, deduplicates concurrent `/auth/refresh` calls with a shared promise, and retries the original request seamlessly.
