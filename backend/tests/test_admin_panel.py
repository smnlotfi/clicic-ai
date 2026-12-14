import uuid

import pytest

from app.core.db import AsyncSessionLocal
from app.core.security import hash_password
from app.models.clinic import User
from tests.conftest import cleanup_users, create_test_doctor, create_test_patient


async def _create_test_admin(email: str, full_name: str = "Admin Test") -> dict:
    async with AsyncSessionLocal() as db:
        uid = uuid.uuid4()
        db.add(
            User(
                id=uid,
                email=email,
                password_hash=hash_password("StrongPass!2026"),
                role="admin",
                full_name=full_name,
            )
        )
        await db.commit()
        return {"user_id": uid, "email": email}


@pytest.mark.asyncio
async def test_admin_endpoints_rbac_and_clinic_info_update(client):
    admin = await _create_test_admin(f"adm-{uuid.uuid4()}@test.local")
    doc = await create_test_doctor(f"adm-d-{uuid.uuid4()}@test.local")
    pat = await create_test_patient(f"adm-p-{uuid.uuid4()}@test.local")

    try:
        # Patient and Doctor are forbidden on /admin/*
        for user in (pat, doc):
            client.cookies.clear()
            await client.post(
                "/auth/login", json={"email": user["email"], "password": "StrongPass!2026"}
            )
            csrf = client.cookies.get("csrf_token")
            assert (await client.get("/admin/metrics")).status_code == 403
            assert (await client.get("/admin/channels")).status_code == 403
            assert (await client.get("/admin/config")).status_code == 403
            assert (
                await client.put(
                    "/admin/clinic-info",
                    headers={"X-CSRF-Token": csrf},
                    json={"items": {"phone": "+98-21-0000"}},
                )
            ).status_code == 403

        # Login as admin
        client.cookies.clear()
        r_login = await client.post(
            "/auth/login", json={"email": admin["email"], "password": "StrongPass!2026"}
        )
        assert r_login.status_code == 200
        admin_csrf = client.cookies.get("csrf_token")
        assert admin_csrf

        # Metrics
        r_metrics = await client.get("/admin/metrics")
        assert r_metrics.status_code == 200
        m = r_metrics.json()
        for key in (
            "total_runs",
            "avg_latency_ms",
            "error_rate",
            "total_prompt_tokens",
            "total_completion_tokens",
            "total_cost_usd",
            "fallback_calls",
            "today_cost_usd",
            "daily_cost_cap_usd_global",
            "daily_cost_cap_usd_per_user",
        ):
            assert key in m

        # Channels
        r_channels = await client.get("/admin/channels")
        assert r_channels.status_code == 200
        ch_map = {c["channel"]: c for c in r_channels.json()["channels"]}
        assert ch_map["web"]["active"] is True
        assert ch_map["telegram"]["active"] is True
        assert "whatsapp" in ch_map
        assert "instagram" in ch_map

        # Config
        r_cfg = await client.get("/admin/config")
        assert r_cfg.status_code == 200
        cfg = r_cfg.json()
        assert "runtime" in cfg and "clinic_info" in cfg
        assert "llm_model_agent" in cfg["runtime"]

        # Update clinic info (only allowed keys persisted)
        r_upd = await client.put(
            "/admin/clinic-info",
            headers={"X-CSRF-Token": admin_csrf},
            json={"items": {"phone": "+98-21-99887766", "unknown_key": "ignored"}},
        )
        assert r_upd.status_code == 200
        info = r_upd.json()["clinic_info"]
        assert info.get("phone") == "+98-21-99887766"
        assert "unknown_key" not in info
    finally:
        await cleanup_users(admin["user_id"], doc["user_id"], pat["user_id"])
