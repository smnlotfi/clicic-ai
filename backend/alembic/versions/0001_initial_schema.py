"""Initial schema with DB-level scheduling constraints and indexes.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-13
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist;")

    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("full_name", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role IN ('patient', 'doctor')", name="ck_users_role"),
    )

    op.create_table(
        "doctors",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("specialty", sa.String(150), nullable=False),
        sa.Column("slot_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("bio", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("slot_minutes >= 5 AND slot_minutes <= 180", name="ck_doctors_slot_minutes"),
    )

    op.create_table(
        "patients",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("phone", sa.String(32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "working_hours",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("doctor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("doctors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("weekday", sa.SmallInteger(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("end_time", sa.Time(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("weekday >= 0 AND weekday <= 6", name="ck_working_hours_weekday"),
        sa.CheckConstraint("start_time < end_time", name="ck_working_hours_order"),
    )

    op.create_table(
        "appointments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("doctor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("doctors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("patient_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("patients.id", ondelete="CASCADE"), nullable=False),
        sa.Column("during", postgresql.TSTZRANGE(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="booked"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("reason_key_id", sa.String(64), nullable=True),
        sa.Column("created_via", sa.String(32), nullable=False, server_default="web"),
        sa.Column("reminder_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('booked', 'cancelled', 'completed')", name="ck_appointments_status"),
        sa.CheckConstraint("NOT isempty(during)", name="ck_appointments_during_not_empty"),
        sa.CheckConstraint("lower(during) < upper(during)", name="ck_appointments_during_valid"),
    )

    op.create_table(
        "time_blocks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("doctor_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("doctors.id", ondelete="CASCADE"), nullable=False),
        sa.Column("during", postgresql.TSTZRANGE(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("NOT isempty(during)", name="ck_time_blocks_during_not_empty"),
        sa.CheckConstraint("lower(during) < upper(during)", name="ck_time_blocks_during_valid"),
    )

    op.create_table(
        "appointment_summaries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("appointment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("appointments.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("summary_text", sa.Text(), nullable=False),
        sa.Column("summary_key_id", sa.String(64), nullable=True),
        sa.Column("model", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "clinic_info",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("key", sa.String(64), nullable=False, unique=True),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False, server_default="web"),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('active', 'emergency_flagged')", name="ck_conversations_status"),
    )

    op.create_table(
        "messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_key_id", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role IN ('user', 'assistant', 'tool')", name="ck_messages_role"),
    )

    op.create_table(
        "agent_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_message_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("messages.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('ok', 'error', 'emergency_blocked')", name="ck_agent_runs_status"),
    )

    op.create_table(
        "agent_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("run_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("agent_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("step_index", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("input_json", postgresql.JSONB(), nullable=True),
        sa.Column("output_json", postgresql.JSONB(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_usd", sa.Numeric(12, 6), nullable=False, server_default="0"),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("kind IN ('guardrail', 'llm_call', 'tool_call')", name="ck_agent_steps_kind"),
    )

    op.create_table(
        "channel_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("channel", "external_id", name="uq_channel_external_id"),
    )

    op.create_table(
        "notifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("appointment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("appointments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("channel", sa.String(32), nullable=False),
        sa.Column("kind", sa.String(64), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )

    op.execute("""
        ALTER TABLE appointments ADD CONSTRAINT no_doctor_overlap
        EXCLUDE USING gist (doctor_id WITH =, during WITH &&)
        WHERE (status = 'booked');
    """)
    op.execute("""
        ALTER TABLE time_blocks ADD CONSTRAINT no_doctor_time_block_overlap
        EXCLUDE USING gist (doctor_id WITH =, during WITH &&);
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION enforce_appointment_rules()
        RETURNS TRIGGER AS $$
        BEGIN
            IF NEW.status = 'booked' THEN
                IF (TG_OP = 'INSERT' OR NEW.during IS DISTINCT FROM OLD.during)
                   AND lower(NEW.during) < now() THEN
                    RAISE EXCEPTION 'cannot book in the past' USING ERRCODE = 'P0001';
                END IF;

                IF EXISTS (
                    SELECT 1 FROM time_blocks tb
                    WHERE tb.doctor_id = NEW.doctor_id
                      AND tb.during && NEW.during
                ) THEN
                    RAISE EXCEPTION 'doctor unavailable during requested time' USING ERRCODE = 'P0002';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

    """)
    op.execute("""
        CREATE TRIGGER trg_enforce_appointment_rules
        BEFORE INSERT OR UPDATE OF during, status ON appointments
        FOR EACH ROW
        EXECUTE FUNCTION enforce_appointment_rules();
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION enforce_time_block_rules()
        RETURNS TRIGGER AS $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM appointments a
                WHERE a.doctor_id = NEW.doctor_id
                  AND a.status = 'booked'
                  AND a.during && NEW.during
            ) THEN
                RAISE EXCEPTION 'time block overlaps an existing booked appointment' USING ERRCODE = 'P0003';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;

    """)
    op.execute("""
        CREATE TRIGGER trg_enforce_time_block_rules
        BEFORE INSERT OR UPDATE OF during, doctor_id ON time_blocks
        FOR EACH ROW
        EXECUTE FUNCTION enforce_time_block_rules();
    """)

    op.execute("CREATE INDEX ix_appointments_patient_status_start ON appointments (patient_id, status, lower(during));")
    op.execute("CREATE INDEX ix_appointments_doctor_status_start ON appointments (doctor_id, status, lower(during));")
    op.execute("CREATE INDEX ix_messages_conversation_created ON messages (conversation_id, created_at);")
    op.execute("CREATE INDEX ix_agent_steps_run_id ON agent_steps (run_id);")
    op.execute(
        "CREATE INDEX ix_appointments_reminder_pending ON appointments (lower(during)) "
        "WHERE status = 'booked' AND reminder_sent_at IS NULL;"
    )

    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'clinic_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO clinic_app;
                GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO clinic_app;
            END IF;
        END
        $$;
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_enforce_time_block_rules ON time_blocks;")
    op.execute("DROP FUNCTION IF EXISTS enforce_time_block_rules();")
    op.execute("DROP TRIGGER IF EXISTS trg_enforce_appointment_rules ON appointments;")
    op.execute("DROP FUNCTION IF EXISTS enforce_appointment_rules();")

    op.drop_table("notifications")
    op.drop_table("channel_identities")
    op.drop_table("agent_steps")
    op.drop_table("agent_runs")
    op.drop_table("messages")
    op.drop_table("conversations")
    op.drop_table("clinic_info")
    op.drop_table("appointment_summaries")
    op.drop_table("time_blocks")
    op.drop_table("appointments")
    op.drop_table("working_hours")
    op.drop_table("patients")
    op.drop_table("doctors")
    op.drop_table("users")
