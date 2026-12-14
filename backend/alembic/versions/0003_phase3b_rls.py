"""Enable Row-Level Security (Phase 3b) and SECURITY DEFINER busy-range function.

Revision ID: 0003_phase3b_rls
Revises: 0002_phase2_3_4
Create Date: 2026-12-14
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0003_phase3b_rls"
down_revision: Union[str, None] = "0002_phase2_3_4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Ensure clinic_app role exists (non-superuser, no BYPASSRLS)
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'clinic_app') THEN
                CREATE ROLE clinic_app WITH LOGIN PASSWORD 'clinic_app_dev_pass'
                    NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
            END IF;
        END
        $$;
        """
    )
    op.execute("GRANT USAGE ON SCHEMA public TO clinic_app;")
    op.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON users, doctors, patients, working_hours, "
        "appointments, time_blocks, appointment_summaries, clinic_info, conversations, "
        "messages, agent_runs, agent_steps, channel_identities, notifications, "
        "refresh_tokens, pending_actions TO clinic_app;"
    )
    op.execute("GRANT SELECT, INSERT ON audit_log TO clinic_app;")

    # SECURITY DEFINER function for availability checks without exposing patient identities
    op.execute(
        """
        CREATE OR REPLACE FUNCTION get_doctor_busy_ranges(
            p_doctor_id uuid,
            p_start timestamptz,
            p_end timestamptz
        )
        RETURNS TABLE(range_start timestamptz, range_end timestamptz)
        LANGUAGE sql
        SECURITY DEFINER
        STABLE
        AS $$
            SELECT lower(during), upper(during)
            FROM appointments
            WHERE doctor_id = p_doctor_id
              AND status = 'booked'
              AND during && tstzrange(p_start, p_end, '[)')
            UNION ALL
            SELECT lower(during), upper(during)
            FROM time_blocks
            WHERE doctor_id = p_doctor_id
              AND during && tstzrange(p_start, p_end, '[)');
        $$;
        """
    )
    op.execute("GRANT EXECUTE ON FUNCTION get_doctor_busy_ranges(uuid, timestamptz, timestamptz) TO clinic_app;")

    # Enable & Force RLS on sensitive tables
    for tbl in (
        "appointments",
        "conversations",
        "messages",
        "appointment_summaries",
        "time_blocks",
        "pending_actions",
    ):
        op.execute(f"ALTER TABLE {tbl} ENABLE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {tbl} FORCE ROW LEVEL SECURITY;")

    # Appointments policies
    op.execute(
        """
        CREATE POLICY appointments_patient_policy ON appointments
        FOR ALL
        USING (
            current_setting('app.role', true) = 'system'
            OR patient_id IN (
                SELECT id FROM patients
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        )
        WITH CHECK (
            current_setting('app.role', true) = 'system'
            OR patient_id IN (
                SELECT id FROM patients
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        );
        """
    )
    op.execute(
        """
        CREATE POLICY appointments_doctor_select ON appointments
        FOR SELECT
        USING (
            doctor_id IN (
                SELECT id FROM doctors
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        );
        """
    )

    # Conversations & Messages policies
    op.execute(
        """
        CREATE POLICY conversations_owner_policy ON conversations
        FOR ALL
        USING (
            current_setting('app.role', true) = 'system'
            OR user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('app.role', true) = 'system'
            OR user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
        );
        """
    )
    op.execute(
        """
        CREATE POLICY messages_owner_policy ON messages
        FOR ALL
        USING (
            current_setting('app.role', true) = 'system'
            OR conversation_id IN (
                SELECT id FROM conversations
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        )
        WITH CHECK (
            current_setting('app.role', true) = 'system'
            OR conversation_id IN (
                SELECT id FROM conversations
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        );
        """
    )

    # Appointment Summaries policy (doctor of appointment or system)
    op.execute(
        """
        CREATE POLICY summaries_doctor_policy ON appointment_summaries
        FOR ALL
        USING (
            current_setting('app.role', true) = 'system'
            OR appointment_id IN (
                SELECT a.id FROM appointments a
                JOIN doctors d ON d.id = a.doctor_id
                WHERE d.user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        )
        WITH CHECK (current_setting('app.role', true) = 'system');
        """
    )

    # Time blocks policy (owning doctor)
    op.execute(
        """
        CREATE POLICY time_blocks_doctor_policy ON time_blocks
        FOR ALL
        USING (
            doctor_id IN (
                SELECT id FROM doctors
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        )
        WITH CHECK (
            doctor_id IN (
                SELECT id FROM doctors
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        );
        """
    )

    # Pending actions policy (owning patient)
    op.execute(
        """
        CREATE POLICY pending_actions_patient_policy ON pending_actions
        FOR ALL
        USING (
            patient_id IN (
                SELECT id FROM patients
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        )
        WITH CHECK (
            patient_id IN (
                SELECT id FROM patients
                WHERE user_id = NULLIF(current_setting('app.user_id', true), '')::uuid
            )
        );
        """
    )


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS pending_actions_patient_policy ON pending_actions;")
    op.execute("DROP POLICY IF EXISTS time_blocks_doctor_policy ON time_blocks;")
    op.execute("DROP POLICY IF EXISTS summaries_doctor_policy ON appointment_summaries;")
    op.execute("DROP POLICY IF EXISTS messages_owner_policy ON messages;")
    op.execute("DROP POLICY IF EXISTS conversations_owner_policy ON conversations;")
    op.execute("DROP POLICY IF EXISTS appointments_doctor_select ON appointments;")
    op.execute("DROP POLICY IF EXISTS appointments_patient_policy ON appointments;")

    for tbl in (
        "appointments",
        "conversations",
        "messages",
        "appointment_summaries",
        "time_blocks",
        "pending_actions",
    ):
        op.execute(f"ALTER TABLE {tbl} NO FORCE ROW LEVEL SECURITY;")
        op.execute(f"ALTER TABLE {tbl} DISABLE ROW LEVEL SECURITY;")

    op.execute("DROP FUNCTION IF EXISTS get_doctor_busy_ranges(uuid, timestamptz, timestamptz);")
