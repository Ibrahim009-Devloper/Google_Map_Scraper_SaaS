from bs4 import BeautifulSoup
from backend import temp_store
from agent.schemas import LeadItem, WebsiteIntelligencePlan
from agent.web_enricher import (
    is_directory_or_franchise_subpage,
    extract_emails_from_page,
    select_best_single_email,
)
from agent.website_intel.signals import extract_universal_signals
from agent.website_intel.engine import WebsiteIntelEngine


def test_f1_f2_uk_healthcare_directories_rejected():
    assert is_directory_or_franchise_subpage("https://dentistlocator.co.uk/dentists/manchester/new-cross-dental-surgery") is True
    assert is_directory_or_franchise_subpage("https://www.nhs.uk/services/dentist/the-griffin-dental-surgery/V002748") is True


def test_f2_f3_vendor_and_third_party_emails_never_returned_as_fallback():
    # F3: help@flipdish.com on a restaurant website must NOT be selected as the restaurant's email
    res1 = select_best_single_email(
        {"help@flipdish.com"},
        "https://bellcravekitchen.co.uk",
        business_name="The Bell Crave Kitchen",
    )
    assert res1 == []

    # F2: nhswebsite.servicedesk@nhs.net must NOT be selected
    res2 = select_best_single_email(
        {"nhswebsite.servicedesk@nhs.net"},
        "https://griffindental.co.uk",
        business_name="Griffin Dental Practice",
    )
    assert res2 == []

    # Real domain email or Gmail on business site still works
    res3 = select_best_single_email(
        {"help@flipdish.com", "info@bellcravekitchen.co.uk"},
        "https://bellcravekitchen.co.uk",
        business_name="The Bell Crave Kitchen",
    )
    assert res3 == ["info@bellcravekitchen.co.uk"]


def test_f11_booking_email_and_iframe_widgets_detected_as_has_booking():
    # F11: reservations@ / bookings@ email or iframe widget must set has_booking=True
    html_email = """
    <html><body>
      <h1>Andy's Greek Taverna</h1>
      <a href="mailto:reservations@andystaverna.com">reservations@andystaverna.com</a>
    </body></html>
    """
    sigs1, ev1 = extract_universal_signals(html_email, "https://andystaverna.com")
    assert sigs1["has_booking"] is True
    assert any("booking" in e.lower() for e in ev1)

    html_iframe = """
    <html><body>
      <h1>Lola Tapas</h1>
      <iframe src="https://booking.resdiary.com/widget/Standard/LolaTapas/1234"></iframe>
    </body></html>
    """
    sigs2, _ = extract_universal_signals(html_iframe, "https://lolatapas.co.uk")
    assert sigs2["has_booking"] is True


def test_f4_f7_negative_condition_evidenced_and_confidence_varies(tmp_path, monkeypatch):
    db_file = tmp_path / "f4f7.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    temp_store.init_db_sync()

    engine = WebsiteIntelEngine()
    plan = WebsiteIntelligencePlan(
        enabled=True,
        signals_required={"has_online_order": True, "has_booking": False},
        raw_condition="online food delivery without booking",
    )
    html_basic = '<html><body><a href="https://deliveroo.co.uk/menu/x">Deliveroo</a></body></html>'
    html_rich = (
        '<html><head><script type="application/ld+json">{"@type":"Restaurant"}</script></head>'
        '<body><a href="/cart">Cart</a><a href="/checkout">Checkout</a>'
        '<a href="https://ubereats.com/store/y">Order Online</a></body></html>'
    )
    l1 = LeadItem(place_id="l1", name="Basic", website_status="Has Own Website", website_url="https://basic-del.co.uk")
    l2 = LeadItem(place_id="l2", name="Rich", website_status="Has Own Website", website_url="https://rich-del.co.uk")
    engine.evaluate_lead(l1, html_basic, {}, plan)
    engine.evaluate_lead(l2, html_rich, {}, plan)

    # F4: negative condition ("no table booking") must be explicitly evidenced
    assert any("no_booking" in e.lower() for e in l1.website_intel["evidence"])
    # F7: confidence must vary with signal richness, not fixed 0.95
    assert l1.website_intel["website_type_confidence"] != l2.website_intel["website_type_confidence"]


def test_n4_dental_directory_domains_and_emails_rejected():
    for url in (
        "https://dentistnearme.uk/london/smile-clinic",
        "https://www.dentistnearme.co.uk/manchester/dental-care",
        "https://findadentist.com/dentists/tx/houston/123",
        "https://dentalguide.co.uk/practices/leeds-dental",
    ):
        assert is_directory_or_franchise_subpage(url) is True, f"Expected directory URL rejected: {url}"

    for bad_email in (
        "info@dentistnearme.uk",
        "hello@dentistnearme.co.uk",
        "contact@findadentist.com",
        "enquiries@dentalguide.co.uk",
    ):
        res = select_best_single_email(
            {bad_email},
            "https://realsmileclinic.co.uk",
            business_name="Real Smile Clinic",
        )
        assert res == [], f"Expected directory email rejected: {bad_email}"


def test_d11_clean_business_name_brackets_and_trailing_periods():
    from agent.cleaner import clean_business_name

    # Balanced trailing parens must be preserved, not stripped
    assert clean_business_name("Cha Cha Matcha (DUMBO)") == "Cha Cha Matcha (DUMBO)"
    # Unclosed trailing parens/brackets are closed cleanly
    assert clean_business_name("Cha Cha Matcha (DUMBO") == "Cha Cha Matcha (DUMBO)"
    assert clean_business_name("Acme Roofing [Houston") == "Acme Roofing [Houston]"
    # Empty trailing opener or stray unmatched closer stripped cleanly
    assert clean_business_name("Cha Cha Matcha (") == "Cha Cha Matcha"
    assert clean_business_name("Acme Roofing)") == "Acme Roofing"
    # Matching outer parens wrapping the full name are still unwrapped
    assert clean_business_name("(Acme Roofing)") == "Acme Roofing"
    # Stray trailing periods are stripped
    assert clean_business_name("Apex Roofing.") == "Apex Roofing"
    assert clean_business_name("Apex Roofing...") == "Apex Roofing"
    # Legal suffixes keep their trailing period
    for legal in (
        "Apex Roofing Inc.",
        "Apex Roofing Ltd.",
        "Apex Roofing Co.",
        "Apex Roofing LLC.",
        "Apex Roofing Corp.",
        "Apex Roofing PLC.",
    ):
        assert clean_business_name(legal) == legal


def test_n11_csv_safe_allows_clean_intl_phones_blocks_formulas():
    from backend.main import _csv_safe as main_csv_safe
    from agent.pipeline import _csv_safe as pipe_csv_safe

    for fn in (main_csv_safe, pipe_csv_safe):
        # Clean international phone numbers must NOT be prefixed with apostrophe
        for phone in (
            "+1 (713) 555-1234",
            "+44 20 7946 0958",
            "+880 1711-123456",
            "+1.713.555.1234",
        ):
            assert fn(phone) == phone

        # Actual formula payloads must remain neutralized with leading apostrophe
        for payload in (
            "=SUM(A1:A10)",
            "@SUM(1+1)",
            "\t=1+1",
            "\r=1+1",
            "+1+1",
            "-CMD|' /C calc'!A0",
            "+CMD|' /C calc'!A0",
        ):
            assert fn(payload) == "'" + payload


def test_n14_pipeline_never_exceeds_target_leads_and_sse_sends_final_leads(tmp_path, monkeypatch):
    import asyncio
    import json
    from agent import pipeline
    from agent.schemas import ActionPlan, SubLocation, FilterConfig, EnrichmentConfig, WebsiteIntelligencePlan
    from backend.main import stream_scraping_events

    db_file = tmp_path / "n14.db"
    monkeypatch.setattr(temp_store, "TEMP_DB_PATH", db_file)
    monkeypatch.setattr(temp_store, "_cloud_client", lambda: None)
    temp_store.init_db_sync()

    # Part A: Pipeline with website_intelligence OFF must never store > target_leads in temp_leads,
    # even when a duplicate-phone upgrade replaces an earlier lead and extra candidates arrive.
    fake_leads = [
        LeadItem(place_id="p1", name="Roofer One", category="Roofing contractor", phone="+1 (713) 555-0001", website_status="No Website", reviews_count=5, lat=29.76, lon=-95.36),
        LeadItem(place_id="p2", name="Roofer Two", category="Roofing contractor", phone="+1 (713) 555-0002", website_status="No Website", reviews_count=10, lat=29.76, lon=-95.36),
        # Duplicate phone as p1 with higher review count -> should upgrade p1 in place, NOT add a 4th stored row
        LeadItem(place_id="p1_upgraded", name="Roofer One HQ", category="Roofing contractor", phone="+1 (713) 555-0001", website_status="No Website", reviews_count=40, lat=29.76, lon=-95.36),
        LeadItem(place_id="p3", name="Roofer Three", category="Roofing contractor", phone="+1 (713) 555-0003", website_status="No Website", reviews_count=12, lat=29.76, lon=-95.36),
        LeadItem(place_id="p4", name="Roofer Four", category="Roofing contractor", phone="+1 (713) 555-0004", website_status="No Website", reviews_count=15, lat=29.76, lon=-95.36),
    ]

    def fake_search_gmaps_sublocation(**kwargs):
        on_page_leads = kwargs.get("on_page_leads")
        if on_page_leads:
            on_page_leads(fake_leads)
        return fake_leads

    monkeypatch.setattr(pipeline, "search_gmaps_sublocation", fake_search_gmaps_sublocation)

    plan = ActionPlan(
        user_prompt="3 roofers in Houston, TX",
        keywords=["roofers"],
        country_code="us",
        target_leads=3,
        sub_locations=[SubLocation(area_name="Houston, TX", lat=29.7604, lon=-95.3698, radius=5000)],
        filters=FilterConfig(website_requirement="any", must_have_phone=False, must_have_email=False),
        enrichment=EnrichmentConfig(enabled=False),
        website_intelligence=WebsiteIntelligencePlan(enabled=False),
    )

    job_id = "job_n14_cap_test"
    result = pipeline.run_pipeline(
        plan=plan,
        job_id=job_id,
        session_owner="anon_n14",
        is_authenticated=True,
        export_files=False,
    )
    stored = temp_store.get_temp_leads_sync(job_id)
    assert len(result["leads"]) == 3
    assert len(stored) == 3
    stored_ids = {l.place_id for l in stored}
    assert "p1_upgraded" in stored_ids
    assert "p1" not in stored_ids

    # Part B: SSE terminal event must ALWAYS include authoritative final_leads (even when > 300 leads)
    sse_job_id = "job_n14_sse_test"
    temp_store.create_job_sync(
        job_id=sse_job_id,
        session_owner="anon_n14_sse",
        is_authenticated=True,
        prompt="305 roofers in Houston",
        target_leads=305,
    )
    many_leads = [
        LeadItem(place_id=f"sse_p_{i}", name=f"Roofer {i}", phone=f"+1 (713) 555-{i:04d}", website_status="No Website")
        for i in range(305)
    ]
    temp_store.save_temp_leads_batch_sync(sse_job_id, many_leads)
    temp_store.update_job_sync(sse_job_id, status="completed", leads_count=305, current_area="Done")

    class _DummyClient:
        host = "127.0.0.1"

    class _DummyRequest:
        headers = {}
        client = _DummyClient()

    async def _collect_terminal_event():
        resp = await stream_scraping_events(
            job_id=sse_job_id,
            request=_DummyRequest(),
            fp="n14_sse",
            token=None,
            authorization=None,
        )
        events = []
        async for chunk in resp.body_iterator:
            text = chunk.decode("utf-8") if isinstance(chunk, bytes) else chunk
            if text.startswith("data: "):
                events.append(json.loads(text[6:].strip()))
        return events[-1]

    terminal_event = asyncio.run(_collect_terminal_event())
    assert terminal_event["done"] is True
    assert "final_leads" in terminal_event
    assert len(terminal_event["final_leads"]) == 305
    assert terminal_event["leads_count"] == 305
