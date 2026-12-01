"""QA tests for parallel sub-location workers, fingerprint rotation, and smart proxy load-balancing."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from agent import gmaps_client, pipeline
from agent.schemas import ActionPlan, EnrichmentConfig, FilterConfig, LeadItem, SubLocation
from proxy_manager import ProxyManager


class _NeverStop:
    def is_set(self):
        return False

    def wait(self, timeout=None):
        return False


def _make_lead(place_id: str, name: str = "Test Biz", lat: float = 23.75, lon: float = 90.38) -> LeadItem:
    return LeadItem(
        place_id=place_id,
        name=name,
        category="Cafe",
        phone=f"+88017{abs(hash(place_id)) % 100000000:08d}",
        website_status="No Website",
        rating=4.5,
        reviews_count=25,
        lat=lat,
        lon=lon,
    )


# ---------------------------------------------------------------------------
# 1. Fingerprint rotation across worker_id values
# ---------------------------------------------------------------------------

def test_fingerprint_rotation_across_workers_and_attempts(monkeypatch):
    profiles = [gmaps_client.get_fingerprint_profile(worker_id=w, attempt=1) for w in range(5)]
    impersonates = [p["impersonate"] for p in profiles]
    user_agents = [p["user_agent"] for p in profiles]

    assert len(set(impersonates)) == 5
    assert len(set(user_agents)) == 5

    # Retrying with attempt=2 rotates to a different profile for the same worker
    p_attempt1 = gmaps_client.get_fingerprint_profile(worker_id=0, attempt=1)
    p_attempt2 = gmaps_client.get_fingerprint_profile(worker_id=0, attempt=2)
    assert p_attempt1["impersonate"] != p_attempt2["impersonate"]

    # Verify fetch_single_page passes distinct impersonate + User-Agent per worker_id
    manager = ProxyManager(source="10.0.0.1:80:u:p,10.0.0.2:80:u:p", cooldown_seconds=60)
    captured = []

    def fake_get(url, **kwargs):
        captured.append((kwargs.get("impersonate"), kwargs.get("headers", {}).get("User-Agent")))
        return SimpleNamespace(status_code=200, text="ok")

    monkeypatch.setattr(gmaps_client, "get_proxy_manager", lambda: manager)
    monkeypatch.setattr(gmaps_client.requests, "get", fake_get)

    for wid in range(3):
        res = gmaps_client.fetch_single_page(
            keyword="cafe",
            area_name="Dhanmondi",
            lat=23.7465,
            lon=90.3760,
            stop_event=_NeverStop(),
            worker_id=wid,
        )
        assert res == "ok"

    assert len({c[0] for c in captured}) == 3
    assert len({c[1] for c in captured}) == 3


# ---------------------------------------------------------------------------
# 2. Smart proxy acquire() / release() load-balancing & event tracking
# ---------------------------------------------------------------------------

def test_proxy_acquire_release_load_balancing():
    proxies = ",".join(f"10.0.1.{i}:8000:u:p" for i in range(1, 5))
    manager = ProxyManager(source=proxies, cooldown_seconds=60)

    acquired = [manager.acquire() for _ in range(4)]
    assert all(ep is not None for ep in acquired)
    # Every proxy should have been picked once (in_use_count == 1) before any is reused
    assert len({ep.id for ep in acquired}) == 4
    assert all(ep.in_use_count == 1 for ep in acquired)

    # Release one proxy and ensure next acquire prefers the freed proxy (lowest in_use_count == 0)
    freed = acquired[2]
    manager.release(freed)
    assert freed.in_use_count == 0

    next_ep = manager.acquire()
    assert next_ep is not None
    assert next_ep.id == freed.id
    assert next_ep.in_use_count == 1

    # Release all
    for ep in acquired:
        if ep.id != freed.id:
            manager.release(ep)
    manager.release(next_ep)
    assert all(ep.in_use_count == 0 for ep in manager._endpoints)


def test_gmaps_client_releases_proxy_and_records_job_events(monkeypatch):
    manager = ProxyManager(
        source="10.0.2.1:80:u:p,10.0.2.2:80:u:p",
        cooldown_seconds=60,
    )
    events = []

    def fake_record(job_id, proxy_id, label, mode="proxy", ok=True, blocked=False, reason=None):
        events.append({
            "job_id": job_id,
            "proxy_id": proxy_id,
            "label": label,
            "mode": mode,
            "ok": ok,
            "blocked": blocked,
            "reason": reason,
        })

    call_count = {"n": 0}

    def fake_get(url, **kwargs):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return SimpleNamespace(status_code=429, text="")
        return SimpleNamespace(status_code=200, text="success-payload")

    monkeypatch.setattr(gmaps_client, "get_proxy_manager", lambda: manager)
    monkeypatch.setattr(gmaps_client, "record_job_proxy_event", fake_record)
    monkeypatch.setattr(gmaps_client.requests, "get", fake_get)

    res = gmaps_client.fetch_single_page(
        keyword="plumber",
        area_name="Austin",
        lat=30.2672,
        lon=-97.7431,
        retries=3,
        stop_event=_NeverStop(),
        job_id="job_qa_123",
        worker_id=2,
    )

    assert res == "success-payload"
    # Both proxies must be released after completion/failure
    assert all(ep.in_use_count == 0 for ep in manager._endpoints)

    # Two events: first blocked 429, second ok=True
    assert len(events) == 2
    assert events[0]["job_id"] == "job_qa_123"
    assert events[0]["ok"] is False
    assert events[0]["blocked"] is True
    assert events[0]["proxy_id"] != events[1]["proxy_id"]
    assert events[1]["ok"] is True
    assert events[1]["blocked"] is False


# ---------------------------------------------------------------------------
# 3. Dynamic worker scaling (10 / 4 / 3 direct fallback)
# ---------------------------------------------------------------------------

def test_dynamic_worker_scaling_execution_plan():
    # >=10 proxies -> 10 workers
    src_12 = ",".join(f"10.0.3.{i}:8000:u:p" for i in range(1, 13))
    mgr_12 = ProxyManager(source=src_12, cooldown_seconds=60)
    plan_12 = mgr_12.get_execution_plan(desired_workers=10)
    assert plan_12["mode"] == "proxy"
    assert plan_12["active_workers"] == 10
    assert plan_12["healthy_proxies"] == 12

    # 4 proxies -> 4 workers
    src_4 = ",".join(f"10.0.4.{i}:8000:u:p" for i in range(1, 5))
    mgr_4 = ProxyManager(source=src_4, cooldown_seconds=60)
    plan_4 = mgr_4.get_execution_plan(desired_workers=10)
    assert plan_4["mode"] == "proxy"
    assert plan_4["active_workers"] == 4
    assert plan_4["healthy_proxies"] == 4

    # 0 usable proxies -> direct fallback with 3 workers
    mgr_0 = ProxyManager(source="", cooldown_seconds=60)
    mgr_0._endpoints = []
    plan_0 = mgr_0.get_execution_plan(desired_workers=10)
    assert plan_0["mode"] == "direct"
    assert plan_0["active_workers"] == 3
    assert plan_0["healthy_proxies"] == 0


@pytest.mark.parametrize("proxy_count,expected_workers", [(12, 10), (4, 4), (0, 3)])
def test_pipeline_uses_dynamic_worker_pool_size(monkeypatch, proxy_count, expected_workers):
    src = ",".join(f"10.0.5.{i}:8000:u:p" for i in range(1, proxy_count + 1))
    mgr = ProxyManager(source=src, cooldown_seconds=60)
    if proxy_count == 0:
        mgr._endpoints = []

    observed_max_workers = []

    class SpyExecutor(ThreadPoolExecutor):
        def __init__(self, max_workers=None, *args, **kwargs):
            observed_max_workers.append(max_workers)
            super().__init__(max_workers=max_workers, *args, **kwargs)

    monkeypatch.setattr(pipeline, "get_proxy_manager", lambda: mgr)
    monkeypatch.setattr(pipeline, "ThreadPoolExecutor", SpyExecutor)
    monkeypatch.setattr(pipeline, "init_db_sync", lambda: None)
    monkeypatch.setattr(pipeline, "search_gmaps_sublocation", lambda **kwargs: [])

    plan = ActionPlan(
        user_prompt="cafes in Dhaka",
        keywords=["cafe"],
        country_code="bd",
        sub_locations=[SubLocation(area_name="Dhanmondi", lat=23.7465, lon=90.3760)],
        target_leads=None,
        filters=FilterConfig(),
        enrichment=EnrichmentConfig(enabled=False),
    )

    pipeline.run_pipeline(plan=plan, is_authenticated=True, export_files=False)
    assert observed_max_workers == [expected_workers]


# ---------------------------------------------------------------------------
# 4. Zero Duplicate Location Guarantee
# ---------------------------------------------------------------------------

def test_zero_duplicate_location_guarantee(monkeypatch):
    mgr = ProxyManager(
        source=",".join(f"10.0.6.{i}:8000:u:p" for i in range(1, 5)),
        cooldown_seconds=60,
    )
    scraped_calls = []
    calls_lock = threading.Lock()

    def fake_search(**kwargs):
        key = (
            kwargs["area_name"].strip().lower(),
            round(float(kwargs["lat"]), 4),
            round(float(kwargs["lon"]), 4),
            kwargs["keyword"].strip().lower(),
        )
        with calls_lock:
            scraped_calls.append(key)
        return []

    monkeypatch.setattr(pipeline, "get_proxy_manager", lambda: mgr)
    monkeypatch.setattr(pipeline, "init_db_sync", lambda: None)
    monkeypatch.setattr(pipeline, "search_gmaps_sublocation", fake_search)

    # Deliberately pass duplicate SubLocations (exact + whitespace/case variants) and duplicate keywords
    plan = ActionPlan(
        user_prompt="dentists in Dhaka",
        keywords=["dentist", "  DENTIST  ", "clinic"],
        country_code="bd",
        sub_locations=[
            SubLocation(area_name="Dhanmondi", lat=23.74651, lon=90.37601),
            SubLocation(area_name="  dhanmondi ", lat=23.74652, lon=90.37602),
            SubLocation(area_name="Dhanmondi", lat=23.74651, lon=90.37601),
            SubLocation(area_name="Gulshan", lat=23.7925, lon=90.4078),
            SubLocation(area_name="gulshan", lat=23.7925, lon=90.4078),
        ],
        target_leads=None,
        filters=FilterConfig(),
        enrichment=EnrichmentConfig(enabled=False),
    )

    pipeline.run_pipeline(plan=plan, is_authenticated=True, export_files=False)

    # 2 unique areas ("dhanmondi", "gulshan") x 2 unique keywords ("dentist", "clinic") = 4 unique tasks
    assert len(scraped_calls) == 4
    assert len(set(scraped_calls)) == 4


# ---------------------------------------------------------------------------
# 5. Thread-safe concurrent lead harvesting, deduplication, and target_leads cap
# ---------------------------------------------------------------------------

def test_parallel_lead_harvesting_dedup_and_target_cap(monkeypatch):
    src_10 = ",".join(f"10.0.7.{i}:8000:u:p" for i in range(1, 11))
    mgr = ProxyManager(source=src_10, cooldown_seconds=60)

    worker_ids_seen = set()
    lock = threading.Lock()

    def fake_search(**kwargs):
        with lock:
            worker_ids_seen.add(kwargs.get("worker_id"))
        area = kwargs["area_name"]
        lat = kwargs["lat"]
        lon = kwargs["lon"]
        on_page_leads = kwargs.get("on_page_leads")

        # Simulate slight concurrency overlap across workers
        time.sleep(0.01)

        # Include both unique leads per sublocation AND overlapping shared place_ids across workers
        batch = [
            _make_lead("shared_place_1", name="Shared Cafe 1", lat=lat, lon=lon),
            _make_lead("shared_place_2", name="Shared Cafe 2", lat=lat, lon=lon),
            _make_lead(f"{area}_unique_1", name=f"{area} Biz 1", lat=lat, lon=lon),
            _make_lead(f"{area}_unique_2", name=f"{area} Biz 2", lat=lat, lon=lon),
            _make_lead(f"{area}_unique_3", name=f"{area} Biz 3", lat=lat, lon=lon),
        ]
        if on_page_leads:
            on_page_leads(batch)
        return batch

    monkeypatch.setattr(pipeline, "get_proxy_manager", lambda: mgr)
    monkeypatch.setattr(pipeline, "init_db_sync", lambda: None)
    monkeypatch.setattr(pipeline, "search_gmaps_sublocation", fake_search)

    sub_locs = [
        SubLocation(area_name=f"Zone_{i}", lat=23.70 + i * 0.01, lon=90.35 + i * 0.01)
        for i in range(10)
    ]
    # 10 zones * 3 unique leads + 2 shared = 32 unique leads available, cap at 15
    plan = ActionPlan(
        user_prompt="cafes in Dhaka",
        keywords=["cafe"],
        country_code="bd",
        sub_locations=sub_locs,
        target_leads=15,
        filters=FilterConfig(),
        enrichment=EnrichmentConfig(enabled=False),
    )

    result = pipeline.run_pipeline(plan=plan, is_authenticated=True, export_files=False)
    leads = result["leads"]

    place_ids = [lead["place_id"] if isinstance(lead, dict) else lead.place_id for lead in leads]
    assert len(leads) == 15
    assert len(place_ids) == len(set(place_ids))
    assert len(worker_ids_seen) > 1
