"""
Unit tests for the 4 targeted fixes:
1. Filter Non-Business Pins (agent/pipeline.py)
2. Fix Empty Phone NAP Bug (backend/seo_audit/analyzer.py)
3. Fix Literal "Category" Bug (backend/seo_audit/analyzer.py)
4. Fix Generic Title & Duplicate City Copy (backend/seo_audit/analyzer.py, icebreaker.py)
"""

import pytest
from bs4 import BeautifulSoup

from agent.schemas import LeadItem, ActionPlan, FilterConfig, SubLocation
from agent.pipeline import filter_lead, is_non_business_pin
from backend.seo_audit.models import AuditInput, AuditIssue
from backend.seo_audit.analyzer import (
    check_nap_status,
    check_local_keywords,
    extract_raw_title_and_status,
)
from backend.seo_audit.icebreaker import generate_icebreaker_hook


# ============================================================================
# 1. Filter Non-Business Pins (agent/pipeline.py)
# ============================================================================

def test_filter_non_business_pin_no_cat_zero_reviews_no_phone():
    """Drop Google Maps results with NO category AND reviews_count == 0 AND no phone."""
    lead = LeadItem(
        place_id="pin_neighborhood_123",
        name="Downtown Los Angeles",
        category=None,
        phone=None,
        website_status="No Website",
        website_url=None,
        reviews_count=0,
    )
    plan = ActionPlan(
        user_prompt="Businesses in LA",
        keywords=["Plumber"],
        sub_locations=[SubLocation(area_name="Downtown, Los Angeles", lat=34.0, lon=-118.0)],
        filters=FilterConfig(must_have_phone=False),
    )
    assert is_non_business_pin(lead) is True
    assert filter_lead(lead, plan) is False


def test_filter_non_business_pin_gov_and_edu_websites():
    """Drop results whose website domain ends with .gov or .edu."""
    plan = ActionPlan(
        user_prompt="Offices in LA",
        keywords=["Government Office"],
        sub_locations=[SubLocation(area_name="Downtown, Los Angeles", lat=34.0, lon=-118.0)],
        filters=FilterConfig(must_have_phone=False),
    )
    gov_lead = LeadItem(
        place_id="pin_gov_1",
        name="Manhattan Borough President",
        category="Government Office",
        phone="212-555-0100",
        website_status="Has Own Website",
        website_url="https://www.manhattanbp.nyc.gov",
        reviews_count=15,
    )
    edu_lead = LeadItem(
        place_id="pin_edu_1",
        name="UCLA Extension",
        category="University",
        phone="310-555-0100",
        website_status="Has Own Website",
        website_url="https://uclaextension.edu",
        reviews_count=45,
    )
    assert is_non_business_pin(gov_lead) is True
    assert filter_lead(gov_lead, plan) is False

    assert is_non_business_pin(edu_lead) is True
    assert filter_lead(edu_lead, plan) is False


def test_keep_valid_b2b_lead():
    """Legitimate business leads should pass the non-business filter."""
    plan = ActionPlan(
        user_prompt="Plumbers in LA",
        keywords=["Plumber"],
        sub_locations=[SubLocation(area_name="Downtown, Los Angeles", lat=34.0, lon=-118.0)],
        filters=FilterConfig(must_have_phone=False),
    )
    valid_lead = LeadItem(
        place_id="biz_plumber_1",
        name="LA Rooter Pros",
        category="Plumber",
        phone="213-555-1234",
        website_status="Has Own Website",
        website_url="https://www.larooterpros.com",
        reviews_count=25,
    )
    assert is_non_business_pin(valid_lead) is False
    assert filter_lead(valid_lead, plan) is True


# ============================================================================
# 2. Fix Empty Phone NAP Bug (backend/seo_audit/analyzer.py)
# ============================================================================

def test_nap_empty_phone_not_flagged_missing():
    """
    If GBP phone is empty/None, do NOT flag 'GBP Phone Missing in HTML'.
    Mark phone check as Not Checked (No GBP Phone) and evaluate NAP only on available fields.
    """
    html = """
    <html>
      <body>
        <h1>Elite Law Firm</h1>
        <footer>
          <p>123 Main Street, Suite 400, Los Angeles, CA 90012</p>
        </footer>
      </body>
    </html>
    """
    soup = BeautifulSoup(html, "html.parser")

    # Phone is None, address is present on page
    issue, summary = check_nap_status(
        soup=soup,
        business_name="Elite Law Firm",
        phone=None,
        address="123 Main Street, Los Angeles, CA",
    )

    assert "GBP Phone Missing in HTML" not in summary
    assert "Not Checked (No GBP Phone)" in summary or "Not Checked (No GBP Phone)" in issue.evidence
    assert issue.audit_status == "Pass"


def test_nap_empty_phone_and_address_missing_in_html():
    """If GBP phone is None and address is not found in HTML, warn on address only."""
    html = "<html><body><h1>Elite Law Firm</h1></body></html>"
    soup = BeautifulSoup(html, "html.parser")

    issue, summary = check_nap_status(
        soup=soup,
        business_name="Elite Law Firm",
        phone="",
        address="123 Main Street, Los Angeles, CA",
    )

    assert "GBP Phone Missing" not in summary
    assert "Not Checked (No GBP Phone)" in summary or "Not Checked (No GBP Phone)" in issue.evidence
    assert issue.audit_status == "Warning"


# ============================================================================
# 3. Fix Literal "Category" Bug (backend/seo_audit/analyzer.py)
# ============================================================================

def test_local_keywords_empty_category_not_checked():
    """
    If GBP category is empty/None, do NOT fall back to the literal word 'Category'.
    Mark it 'Not Checked (No GBP Category)'.
    """
    html = "<html><head><title>Downtown Experts in Dallas</title></head><body><h1>Top Services</h1></body></html>"
    soup = BeautifulSoup(html, "html.parser")

    issue, summary = check_local_keywords(
        soup=soup,
        city="Dallas",
        category=None,
        candidate_cities=["Dallas"],
        primary_city="Dallas",
        address="123 Main St, Dallas, TX",
    )

    assert summary == "Not Checked (No GBP Category)"
    assert '("Category")' not in summary
    assert issue.audit_status == "Unverified"


# ============================================================================
# 4. Fix Generic Title & Duplicate City Copy
# ============================================================================

def test_generic_title_does_not_flag_descriptive_welcome_to():
    """Do NOT flag descriptive titles just because they start with 'Welcome to'."""
    html = """
    <html>
      <head>
        <title>Welcome to Apex Plumbing Services | Emergency Plumbers in Chicago</title>
      </head>
      <body><h1>Apex Plumbing</h1></body>
    </html>
    """
    soup = BeautifulSoup(html, "html.parser")
    issue, raw_title, summary = extract_raw_title_and_status(
        soup=soup,
        city="Chicago",
        category="Plumber",
        audited_page_type="homepage",
    )

    assert "Generic Title" not in summary
    assert issue.audit_status != "Fail"
    assert "Apex Plumbing" in raw_title


def test_generic_title_flags_true_generic_titles():
    """Only flag generic titles if the ENTIRE title (after stripping separators/brand) is generic."""
    # 1. Plain "Home"
    soup1 = BeautifulSoup("<html><head><title>Home</title></head></html>", "html.parser")
    issue1, _, summary1 = extract_raw_title_and_status(soup1, "Dallas", "Plumber")
    assert "Generic Title" in summary1 or "Too Short" in summary1
    assert issue1.audit_status == "Fail"

    # 2. "Home | Acme Inc"
    soup2 = BeautifulSoup("<html><head><title>Home | Acme Inc</title></head></html>", "html.parser")
    issue2, _, summary2 = extract_raw_title_and_status(soup2, "Dallas", "Plumber", business_name="Acme Inc")
    assert "Generic Title" in summary2 or "Too Short" in summary2
    assert issue2.audit_status == "Fail"

    # 3. Raw URL
    soup3 = BeautifulSoup("<html><head><title>https://acmeplumbing.com</title></head></html>", "html.parser")
    issue3, _, summary3 = extract_raw_title_and_status(soup3, "Dallas", "Plumber")
    assert "Raw URL in Title" in summary3 or "Generic Title" in summary3
    assert issue3.audit_status == "Fail"


def test_icebreaker_no_duplicate_city_when_business_name_contains_city():
    """In icebreaker.py, if cleaned business name already contains city, do NOT append 'in {city}'."""
    biz = AuditInput(
        business_name="Dallas Dental Arts",
        url="https://dallasdentalarts.com",
        city="Dallas",
        category="Dentist",
        rating=4.9,
        reviews_count=120,
        address="100 Elm St, Dallas, TX 75201",
    )

    # Site with no website
    hook_no_site = generate_icebreaker_hook(
        business=biz,
        issues={},
        has_website=False,
    )
    assert "Dallas Dental Arts in Dallas" not in hook_no_site
    assert "Dallas Dental Arts" in hook_no_site

    # Site with website and missing H1
    h1_issue = AuditIssue(
        check_name="h1_status",
        audit_status="Fail",
        priority="High",
        evidence="No H1 found",
        xlsx_summary="Missing H1",
    )
    hook_with_site = generate_icebreaker_hook(
        business=biz,
        issues={"h1_status": h1_issue},
        has_website=True,
    )
    assert "Dallas Dental Arts in Dallas" not in hook_with_site
    assert "Dallas Dental Arts" in hook_with_site
