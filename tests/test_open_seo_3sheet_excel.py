import io
import openpyxl
from agent.schemas import LeadItem
from backend.excel_exporter import generate_leads_excel


def test_3sheet_excel_structure_sheet2_sorting_and_strict_na_policy():
    audited_lead = LeadItem(
        place_id="p_1",
        name="Soho Pizza Co",
        category="Restaurant",
        phone="+44 20 7946 0001",
        website_status="Has Own Website",
        website_url="https://sohopizza.co.uk",
        rating=4.6,
        reviews_count=120,
        seo_report={
            "url": "https://sohopizza.co.uk",
            "final_url": "https://sohopizza.co.uk",
            "http_status_summary": "200 OK",
            "ssl_status": "Valid HTTPS",
            "server_response_ttfb": "0.31s",
            "seo_health_score": 68,
            "opportunity_score": 32,
            "lead_pitch_priority": "High Priority",
            "pages_crawled": 6,
            "broken_links_count": 2,
            "redirect_chains_count": 1,
            "duplicate_titles_count": 1,
            "duplicate_metas_count": 0,
            "mixed_content_count": 0,
            "security_headers_score": 50,
            "icebreaker_hook": "Found 2 broken links on your menu.",
            "issues": {
                "meta_description": {
                    "check_name": "Meta Description",
                    "audit_status": "Pass",
                    "priority": "Low",
                    "severity": "Low",
                    "evidence": "Present (145 chars)",
                    "recommended_fix": "",
                },
                "h1_status": {
                    "check_name": "H1 Heading",
                    "audit_status": "Warning",
                    "priority": "Medium",
                    "severity": "Medium",
                    "evidence": "Multiple H1 tags",
                    "recommended_fix": "Use one H1 per page.",
                },
            },
            "work_queue": [
                {
                    "check_key": "missing_tracking",
                    "title": "No Analytics / Tracking Pixel",
                    "severity": "Info",
                    "status": "Info",
                    "affected_count": 1,
                    "affected_urls": ["https://sohopizza.co.uk"],
                    "evidence": "No GA4 or GTM detected",
                    "how_to_fix": "Install GA4",
                },
                {
                    "check_key": "broken_internal_links",
                    "title": "Broken Internal Links (4xx/5xx)",
                    "severity": "Critical",
                    "status": "Fail",
                    "affected_count": 2,
                    "affected_urls": ["https://sohopizza.co.uk/old-menu"],
                    "evidence": "2 broken internal links",
                    "how_to_fix": "Update or redirect broken links",
                },
                {
                    "check_key": "missing_contact_form",
                    "title": "Missing Contact / Quote Form",
                    "severity": "Warning",
                    "status": "Warning",
                    "affected_count": 1,
                    "affected_urls": ["https://sohopizza.co.uk"],
                    "evidence": "No contact form detected",
                    "how_to_fix": "Add a lead capture form",
                },
            ],
        },
    )

    unreachable_lead = LeadItem(
        place_id="p_2",
        name="Offline Cafe",
        category="Cafe",
        phone="+44 20 7946 0002",
        website_status="Has Own Website",
        website_url="https://offlinecafe.co.uk",
        seo_report={
            "url": "https://offlinecafe.co.uk",
            "final_url": "https://offlinecafe.co.uk",
            "http_status_summary": "Unreachable",
            "ssl_status": "Unreachable",
            "server_response_ttfb": "N/A",
            "seo_health_score": None,
            "opportunity_score": None,
            "lead_pitch_priority": "Not Tested",
            "pages_crawled": 0,
            "issues": {},
            "work_queue": [],
        },
    )

    xlsx_bytes = generate_leads_excel([audited_lead, unreachable_lead], include_enrichment=True)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))

    # 1. Exactly 3 sheets in executive order
    assert wb.sheetnames == ["Verified Leads", "SEO & Website Checks", "Full SEO Audit Report"]

    # 2. Sheet 2: Strictly sorted Critical -> Warning -> Info, and 0 Pass rows
    ws2 = wb["SEO & Website Checks"]
    headers2 = [cell.value for cell in ws2[1]]
    sev_idx = headers2.index("Severity")
    status_idx = headers2.index("Status")
    severities = [ws2.cell(row=r, column=sev_idx + 1).value for r in range(2, ws2.max_row + 1)]
    statuses = [ws2.cell(row=r, column=status_idx + 1).value for r in range(2, ws2.max_row + 1)]
    assert severities == ["Critical", "Warning", "Info"]
    assert all(str(s).lower() != "pass" for s in statuses)

    # 3. Sheet 3: Strict N/A policy for unreachable lead (never 70 or 0)
    ws3 = wb["Full SEO Audit Report"]
    headers3 = [cell.value for cell in ws3[1]]
    score_idx = headers3.index("SEO Health Score")
    row1_score = ws3.cell(row=2, column=score_idx + 1).value
    row2_score = ws3.cell(row=3, column=score_idx + 1).value
    assert row1_score == 68
    assert row2_score == "N/A"


def test_single_sheet_excel_when_no_seo_reports_exist():
    plain_lead = LeadItem(
        place_id="p_plain",
        name="Dallas Plumbing",
        category="Plumber",
        phone="+1 214 555 0100",
        website_status="No Website",
    )
    xlsx_bytes = generate_leads_excel([plain_lead], include_enrichment=False)
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    assert wb.sheetnames == ["Verified Leads"]
