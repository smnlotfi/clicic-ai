"""Make booking-rule triggers see all rows under RLS, and serialize them per doctor.

Without SECURITY DEFINER the time_blocks policy hides a doctor's blocks from patients,
so the "doctor unavailable" check silently passed. The advisory lock closes the race
between a booking and a time block inserted concurrently (two different tables).

Revision ID: 0004_trigger_rls_fix
Revises: 0003_phase3b_rls
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0004_trigger_rls_fix"
down_revision: Union[str, None] = "0003_phase3b_rls"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    for fn in ("enforce_appointment_rules", "enforce_time_block_rules"):
        op.execute(f"ALTER FUNCTION {fn}() SECURITY DEFINER SET search_path = public, pg_temp;")

    op.execute("""
        CREATE OR REPLACE FUNCTION lock_doctor_schedule() RETURNS TRIGGER AS $$
        BEGIN
            PERFORM pg_advisory_xact_lock(hashtext(NEW.doctor_id::text));
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    # BEFORE triggers fire in name order: "trg_0_" runs ahead of the rule checks
    for table in ("appointments", "time_blocks"):
        op.execute(
            f"CREATE TRIGGER trg_0_lock_doctor BEFORE INSERT OR UPDATE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION lock_doctor_schedule();"
        )


def downgrade() -> None:
    for table in ("appointments", "time_blocks"):
        op.execute(f"DROP TRIGGER IF EXISTS trg_0_lock_doctor ON {table};")
    op.execute("DROP FUNCTION IF EXISTS lock_doctor_schedule();")
    for fn in ("enforce_appointment_rules", "enforce_time_block_rules"):
        op.execute(f"ALTER FUNCTION {fn}() SECURITY INVOKER;")
