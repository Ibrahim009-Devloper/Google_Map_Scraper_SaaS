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
