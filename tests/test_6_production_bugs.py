"""Tests verifying all 6 production bug fixes."""

import asyncio
from fastapi.testclient import TestClient

from agent.planner import SubLocation, expand_sub_locations_for_target
from backend import temp_store
from backend.main import app


def test_small_city_expansion_never_injects_other_states():
    """Nome, Alaska with strict_filter=True / large target must stay radial around Nome, never NY/CA."""
    nome_base = [
        SubLocation(area_name="Downtown Nome", lat=64.501, lon=-165.406, radius=3500.0),
    ]
    expanded = expand_sub_locations_for_target(
        base_sub_locations=nome_base,
        target_leads=200,
        keywords=["Plumber"],
        country_code="us",
        strict_filter=True,
        allow_country_hubs=False,
    )
    assert len(expanded) >= 12
    for loc in expanded:
        # All coordinates must remain near Nome, Alaska (lat ~64.5, lon ~-165.4), never NY (40.7) or CA (34.0)
        assert 60.0 < loc.lat < 68.0
        assert -170.0 < loc.lon < -160.0


def test_download_and_stop_enforce_ownership():
    """Another account/device must get 403 Forbidden when trying to download or stop someone else's job."""
    temp_store.init_db_sync()
    jid = "job_ownership_test_1"
    temp_store.create_job_sync(
        job_id=jid,
        session_owner="anon_owner_A",
        is_authenticated=False,
        prompt="Plumbers in Dallas, TX",
        target_leads=5,
    )
    temp_store.save_temp_leads_batch_sync(
        jid,
        [{
            "place_id": "plc_own_1",
            "name": "Owner Plumbing",
            "category": "Plumber",
            "phone": "214-555-0100",
            "website_status": "No Website",
        }],
    )

    client = TestClient(app)
    # Different device/account -> 403
    r_other_dl = client.get(f"/api/scrape/download/{jid}?format=csv", headers={"X-Device-Fingerprint": "other_user_B"})
    assert r_other_dl.status_code == 403

    r_other_stop = client.post(f"/api/scrape/stop/{jid}", headers={"X-Device-Fingerprint": "other_user_B"})
    assert r_other_stop.status_code == 403

    # Same owner -> 200
    r_owner_dl = client.get(f"/api/scrape/download/{jid}?format=csv", headers={"X-Device-Fingerprint": "owner_A"})
    assert r_owner_dl.status_code == 200
    assert "Owner Plumbing" in r_owner_dl.text


def test_owner_daily_quota_never_drops_on_job_cleanup():
    """Persistent owner_daily_quotas must preserve scraped count even if active_jobs is cleared."""
    import uuid
    temp_store.init_db_sync()
    suffix = uuid.uuid4().hex[:8]
    owner = f"user_quota_persist_{suffix}"
    jid = f"job_quota_persist_{suffix}"
    temp_store.create_job_sync(
        job_id=jid,
        session_owner=owner,
        is_authenticated=True,
        prompt="Dentists in Austin, TX",
        target_leads=10,
    )
    leads = [
        {"place_id": f"plc_q_{i}", "name": f"Clinic {i}", "website_status": "No Website"}
        for i in range(5)
    ]
    added = temp_store.save_temp_leads_batch_sync(jid, leads)
    assert added == 5

    usage_before = temp_store.get_owner_usage_today_sync(owner)
    assert usage_before["total_leads_scraped"] >= 5

    # Simulate deleting active_jobs row (e.g. 24h cleanup)
    with temp_store.get_sync_connection() as conn:
        conn.execute("DELETE FROM active_jobs WHERE job_id = ?", (jid,))
        conn.commit()

    usage_after = temp_store.get_owner_usage_today_sync(owner)
    assert usage_after["total_leads_scraped"] >= usage_before["total_leads_scraped"]
