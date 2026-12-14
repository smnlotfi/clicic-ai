import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.security import create_access_token, decode_access_token
from tests.conftest import cleanup_users, create_test_doctor, create_test_patient


@pytest.mark.asyncio
async def test_data_isolation_and_auth_controls(client):
    doc1 = await create_test_doctor(f"d1-{uuid.uuid4()}@test.local", "Dr One")
    doc2 = await create_test_doctor(f"d2-{uuid.uuid4()}@test.local", "Dr Two")
    pat1 = await create_test_patient(f"p1-{uuid.uuid4()}@test.local", "Pat One")
    pat2 = await create_test_patient(f"p2-{uuid.uuid4()}@test.local", "Pat Two")

    try:
        # Unauthenticated gets 401
        r_unauth = await client.get("/appointments")
        assert r_unauth.status_code == 401

        # Login pat1
        r_login1 = await client.post("/auth/login", json={"email": pat1["email"], "password": "StrongPass!2026"})
        assert r_login1.status_code == 200
        csrf1 = client.cookies.get("csrf_token")
        assert csrf1

        # Missing CSRF header on state-changing request is rejected (S2)
        future = (datetime.now(timezone.utc) + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
        r_no_csrf = await client.post(
            "/appointments",
            json={"doctor_id": str(doc1["doctor_id"]), "start_time": future.isoformat()},
        )
        assert r_no_csrf.status_code == 403

        # Patient cannot call /doctor/* (403)
        r_doc_only = await client.get("/doctor/appointments")
        assert r_doc_only.status_code == 403

        # Pat1 books an appointment with Doc1
        r_book = await client.post(
            "/appointments",
            headers={"X-CSRF-Token": csrf1},
            json={"doctor_id": str(doc1["doctor_id"]), "start_time": future.isoformat(), "reason": "Checkup"},
        )
        assert r_book.status_code == 201
        appt_id = r_book.json()["id"]

        # Refresh token rotation & reuse detection (S1)
        old_refresh = client.cookies.get("refresh_token")
        r_ref = await client.post("/auth/refresh", headers={"X-CSRF-Token": csrf1})
        assert r_ref.status_code == 200

        # Replay old refresh token -> revokes family (401)
        client.cookies.set("refresh_token", old_refresh)
        r_replay = await client.post("/auth/refresh", headers={"X-CSRF-Token": client.cookies.get("csrf_token")})
        assert r_replay.status_code == 401

        # Login pat2 -> cannot cancel/reschedule pat1's appointment (404)
        client.cookies.clear()
        await client.post("/auth/login", json={"email": pat2["email"], "password": "StrongPass!2026"})
        csrf2 = client.cookies.get("csrf_token")
        r_cancel_other = await client.delete(f"/appointments/{appt_id}", headers={"X-CSRF-Token": csrf2})
        assert r_cancel_other.status_code == 404

        # Login doc2 -> cannot read doc1's summary (404)
        client.cookies.clear()
        await client.post("/auth/login", json={"email": doc2["email"], "password": "StrongPass!2026"})
        r_doc2_sum = await client.get(f"/doctor/appointments/{appt_id}/summary")
        assert r_doc2_sum.status_code == 404
    finally:
        await cleanup_users(doc1["user_id"], doc2["user_id"], pat1["user_id"], pat2["user_id"])


def test_tampered_jwt_rejected():
    tok = create_access_token(uuid.uuid4(), "patient")
    with pytest.raises(Exception):
        decode_access_token(tok + "tamper")


@pytest.mark.asyncio
async def test_login_rate_limit_429(client):
    ip_hdr = {"X-Forwarded-For": f"10.0.0.{uuid.uuid4().int % 200}"}
    for _ in range(5):
        r = await client.post(
            "/auth/login",
            headers=ip_hdr,
            json={"email": "nobody@test.local", "password": "wrongpassword123"},
        )
        assert r.status_code == 401

    r6 = await client.post(
        "/auth/login",
        headers=ip_hdr,
        json={"email": "nobody@test.local", "password": "wrongpassword123"},
    )
    assert r6.status_code == 429
    assert "retry-after" in {k.lower() for k in r6.headers.keys()}
