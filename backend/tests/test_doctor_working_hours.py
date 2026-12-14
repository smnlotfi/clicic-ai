import uuid

import pytest

from tests.conftest import cleanup_users, create_test_doctor, create_test_patient


@pytest.mark.asyncio
async def test_doctor_working_hours_crud_validation_and_rbac(client):
    doc = await create_test_doctor(f"wh-d-{uuid.uuid4()}@test.local", "Dr Schedule")
    pat = await create_test_patient(f"wh-p-{uuid.uuid4()}@test.local", "Pat Schedule")

    try:
        # Patient cannot access /doctor/working-hours
        await client.post("/auth/login", json={"email": pat["email"], "password": "StrongPass!2026"})
        pat_csrf = client.cookies.get("csrf_token")
        assert (await client.get("/doctor/working-hours")).status_code == 403
        assert (
            await client.put(
                "/doctor/working-hours",
                headers={"X-CSRF-Token": pat_csrf},
                json={"items": []},
            )
        ).status_code == 403

        # Login as doctor
        client.cookies.clear()
        r_login = await client.post(
            "/auth/login", json={"email": doc["email"], "password": "StrongPass!2026"}
        )
        assert r_login.status_code == 200
        csrf = client.cookies.get("csrf_token")
        assert csrf

        # Initial seeded working hours (7 days from create_test_doctor)
        r_list = await client.get("/doctor/working-hours")
        assert r_list.status_code == 200
        assert len(r_list.json()) == 7

        # Invalid range: end_time <= start_time -> 400
        r_bad_range = await client.put(
            "/doctor/working-hours",
            headers={"X-CSRF-Token": csrf},
            json={"items": [{"weekday": 0, "start_time": "17:00", "end_time": "09:00"}]},
        )
        assert r_bad_range.status_code == 400

        # Overlapping intervals on same weekday -> 409
        r_overlap = await client.put(
            "/doctor/working-hours",
            headers={"X-CSRF-Token": csrf},
            json={
                "items": [
                    {"weekday": 1, "start_time": "09:00", "end_time": "13:00"},
                    {"weekday": 1, "start_time": "12:00", "end_time": "16:00"},
                ]
            },
        )
        assert r_overlap.status_code == 409

        # Valid replacement (split shift on Saturday + morning on Sunday)
        r_ok = await client.put(
            "/doctor/working-hours",
            headers={"X-CSRF-Token": csrf},
            json={
                "items": [
                    {"weekday": 5, "start_time": "09:00", "end_time": "13:00"},
                    {"weekday": 5, "start_time": "15:00", "end_time": "19:00"},
                    {"weekday": 6, "start_time": "10:00", "end_time": "14:00"},
                ]
            },
        )
        assert r_ok.status_code == 200
        items = r_ok.json()
        assert len(items) == 3
        assert items[0]["weekday"] == 5
        assert items[0]["start_time"] == "09:00"
        assert items[1]["start_time"] == "15:00"
        assert items[2]["weekday"] == 6
    finally:
        await cleanup_users(doc["user_id"], pat["user_id"])
