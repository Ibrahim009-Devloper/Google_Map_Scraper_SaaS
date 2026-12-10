"""
Executive Excel (.xlsx) Exporter with Professional Table Styling.
Generates publication-ready spreadsheets featuring:
- Alexandria / LeadPulse Royal Navy Header (#094CB2) with bold white text
- Alternating zebra row striping (#FFFFFF / #F8FAFC)
- Subtle borders (#CBD5E1)
- Clickable hyperlinks for websites and Google Maps
- Auto-adjusted column widths and frozen top header row with auto-filters
"""

import io
import re
from typing import List, Optional, Dict
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

from agent.schemas import LeadItem
from agent.web_enricher import classify_email_type, verify_email_mx


def _xlsx_safe(value):
    """Neutralizes Excel formula injection (=, @, tab, CR, or formula-like +/-) without mangling phone numbers."""
    if not isinstance(value, str) or not value:
        return value
    first = value[0]
    if first in ("=", "@", "\t", "\r"):
        return "'" + value
    if first in ("+", "-") and len(value) > 1 and not (value[1].isdigit() or value[1] == " "):
        return "'" + value
    return value


def generate_leads_excel(
    leads: List[LeadItem],
    title: str = "LeadPulse Verified Leads",
    include_enrichment: Optional[bool] = None,
) -> bytes:
    """
    Exports a list of LeadItem objects into a beautifully formatted,
    executive-grade Microsoft Excel (.xlsx) spreadsheet.

    When include_enrichment is False (or when auto-detected that no website
    enrichment was performed), empty enrichment columns (Emails, Facebook,
    Instagram, LinkedIn, WhatsApp, CMS / Tech) are excluded to ensure a clean,
    uncluttered Google Maps spreadsheet without empty columns.
    """
    if include_enrichment is None:
        include_enrichment = (
            any(bool(l.emails) for l in leads) or
            any(bool(l.social_links and (
                l.social_links.facebook or
                l.social_links.instagram or
                l.social_links.linkedin or
                l.social_links.whatsapp
            )) for l in leads) or
            any(bool(l.cms_tech) for l in leads)
        )

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Verified Leads"
    ws.views.sheetView[0].showGridLines = True

    # Track shared contacts across the lead batch (GEMINI2.md Section 5.1 Item 5)
    phone_counts: Dict[str, int] = {}
    email_counts: Dict[str, int] = {}
    for l in leads:
        clean_p = re.sub(r"\D", "", l.phone or "")
        if len(clean_p) >= 7:
            phone_counts[clean_p] = phone_counts.get(clean_p, 0) + 1
        for e in l.emails:
            clean_e = e.strip().lower()
            if clean_e:
                email_counts[clean_e] = email_counts.get(clean_e, 0) + 1

    def get_shared_contact_flag(l: LeadItem) -> str:
        if getattr(l, "shared_contact_flag", "") in ("Yes — Shared Email/Phone", "Yes"):
            return "Yes — Shared Email/Phone"
        clean_p = re.sub(r"\D", "", l.phone or "")
        if len(clean_p) >= 7 and phone_counts.get(clean_p, 0) > 1:
            return "Yes — Shared Email/Phone"
        for e in l.emails:
            clean_e = e.strip().lower()
            if clean_e and email_counts.get(clean_e, 0) > 1:
                return "Yes — Shared Email/Phone"
        return "No"

    def get_email_type(l: LeadItem) -> str:
        existing = getattr(l, "email_type", None)
        if existing:
            return existing
        if l.emails:
            return classify_email_type(l.emails[0], l.website_url)
        return ""

    def get_email_status(l: LeadItem) -> str:
        existing = getattr(l, "email_verification_status", None)
        if existing:
            return existing
        if l.emails:
            return verify_email_mx(l.emails[0])
        return ""

    # Base Google Maps Columns (always present)
    columns = [
        ("Business Name", lambda l: l.name, 28, "left"),
        ("Category", lambda l: l.category or "", 22, "left"),
        ("Phone Number", lambda l: l.phone or "", 18, "center"),
    ]

    # Only include Emails & honest email verification if website enrichment was performed
    if include_enrichment:
        columns.extend([
            ("Emails", lambda l: "; ".join(l.emails) if l.emails else "", 28, "left"),
            ("Email Type", get_email_type, 18, "center"),
            ("Email Verification Status", get_email_status, 24, "center"),
        ])

    columns.extend([
        ("Website Status", lambda l: l.website_status, 16, "center"),
        ("Website URL", lambda l: l.website_url or "", 26, "left"),
        ("Rating", lambda l: l.rating if l.rating is not None else "", 10, "center"),
        ("Reviews Count", lambda l: l.reviews_count, 14, "center"),
        ("Unclaimed Business", lambda l: "Yes" if l.is_unclaimed_business else "No", 18, "center"),
        ("Shared Contact Flag", get_shared_contact_flag, 24, "center"),
        ("Neighborhood", lambda l: l.neighborhood or "", 18, "left"),
        ("Full Address", lambda l: l.address or "", 36, "left"),
    ])

    # Only include Social Links & CMS Tech if website enrichment was performed
    if include_enrichment:
        columns.extend([
            ("Facebook", lambda l: (l.social_links.facebook or "") if l.social_links else "", 22, "left"),
            ("Instagram", lambda l: (l.social_links.instagram or "") if l.social_links else "", 22, "left"),
            ("LinkedIn", lambda l: (l.social_links.linkedin or "") if l.social_links else "", 22, "left"),
            ("WhatsApp", lambda l: (l.social_links.whatsapp or "") if l.social_links else "", 18, "center"),
            ("CMS / Tech", lambda l: l.cms_tech or "", 14, "center"),
        ])

    include_intel = any(bool(getattr(l, "website_intel", None)) for l in leads)
    if include_intel:
        def _wi_sort_key(l: LeadItem):
            wi = l.website_intel if isinstance(getattr(l, "website_intel", None), dict) else {}
            st = str(wi.get("status") or "").lower()
            rank = 0 if st == "matched" else (1 if st == "uncertain" else 2)
            conf = float(wi.get("website_type_confidence") or 0.0)
            return (rank, -conf)
        leads = sorted(leads, key=_wi_sort_key)
    if include_intel:
        def _wi(l: LeadItem) -> dict:
            return l.website_intel if isinstance(getattr(l, "website_intel", None), dict) else {}

        def _wi_signals(l: LeadItem) -> str:
            sigs = _wi(l).get("signals") or {}
            if not isinstance(sigs, dict):
                return ""
            return "; ".join(k for k, v in sigs.items() if v is True)[:250]

        def _wi_evidence(l: LeadItem) -> str:
            ev = _wi(l).get("evidence") or []
            return "; ".join(str(x) for x in ev[:5]) if isinstance(ev, list) else str(ev)

        columns.extend([
            ("Intel Status", lambda l: str(_wi(l).get("status") or "").upper(), 14, "center"),
            ("Website Type", lambda l: str(_wi(l).get("website_type") or ""), 24, "left"),
            ("Confidence", lambda l: _wi(l).get("website_type_confidence") if _wi(l).get("website_type_confidence") is not None else "", 12, "center"),
            ("Platform", lambda l: str(_wi(l).get("platform") or ""), 16, "center"),
            ("Key Signals", _wi_signals, 28, "left"),
            ("Evidence", _wi_evidence, 32, "left"),
            ("Intel Checked At", lambda l: str(_wi(l).get("website_intel_checked_at") or ""), 22, "center"),
        ])

    columns.extend([
        ("Latitude", lambda l: l.lat if l.lat is not None else "", 12, "center"),
        ("Longitude", lambda l: l.lon if l.lon is not None else "", 12, "center"),
        ("Google Maps Link", lambda l: l.google_maps_url or "", 24, "left"),
        ("Place ID", lambda l: l.place_id, 28, "left"),
    ])

    # Professional Style Tokens
    header_fill = PatternFill(start_color="094CB2", end_color="094CB2", fill_type="solid")
    header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    
    even_row_fill = PatternFill(start_color="FFFFFF", end_color="FFFFFF", fill_type="solid")
    odd_row_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    
    body_font = Font(name="Calibri", size=10, color="1E293B")
    link_font = Font(name="Calibri", size=10, color="094CB2", underline="single")
    badge_unclaimed_font = Font(name="Calibri", size=10, color="B45309", bold=True)
    
    thin_border_side = Side(border_style="thin", color="E2E8F0")
    cell_border = Border(
        left=thin_border_side,
        right=thin_border_side,
        top=thin_border_side,
        bottom=thin_border_side
    )

    # 1. Write Header Row
    ws.row_dimensions[1].height = 28
    for col_idx, (col_name, _, _, align) in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=col_name)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=False)
        cell.border = cell_border

    # 2. Write Data Rows
    for row_idx, lead in enumerate(leads, start=2):
        ws.row_dimensions[row_idx].height = 20
        row_fill = even_row_fill if row_idx % 2 == 0 else odd_row_fill

        for col_idx, (col_name, getter, _, default_align) in enumerate(columns, start=1):
            val = getter(lead)
            cell = ws.cell(row=row_idx, column=col_idx, value=_xlsx_safe(val))
            cell.fill = row_fill
            cell.font = body_font
            cell.border = cell_border

            # Alignments
            cell.alignment = Alignment(horizontal=default_align, vertical="center", wrap_text=False)

            # Highlight Unclaimed
            if col_name == "Unclaimed Business" and val == "Yes":
                cell.font = badge_unclaimed_font

            # Clickable Links
            if col_name in ("Website URL", "Google Maps Link") and val and str(val).startswith("http"):
                cell.hyperlink = str(val)
                cell.font = link_font

    # 3. Auto-fit column widths with padding
    for col_idx, (col_name, _, min_w, _) in enumerate(columns, start=1):
        col_letter = get_column_letter(col_idx)
        max_len = len(col_name)
        for row in range(2, min(len(leads) + 2, 50)):  # check first 50 rows for speed
            val_str = str(ws.cell(row=row, column=col_idx).value or "")
            if len(val_str) > max_len:
                max_len = len(val_str)
        ws.column_dimensions[col_letter].width = max(min_w, min(max_len + 4, 45))

    # 4. Enable Auto-Filter & Freeze Panes
    ws.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{len(leads) + 1}"
    ws.freeze_panes = "A2"

    # =========================================================================
    # 5. SHEET 2 ("SEO & Website Checks") & SHEET 3 ("Full SEO Audit Report")
    # =========================================================================
    include_seo = any(isinstance(getattr(l, "seo_report", None), dict) and bool(l.seo_report) for l in leads)
    if include_seo:
        sev_order = {"critical": 0, "high": 0, "fail": 0, "warning": 1, "medium": 1, "info": 2, "low": 2}
        crit_fill = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
        crit_font = Font(name="Calibri", size=10, bold=True, color="DC2626")
        warn_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
        warn_font = Font(name="Calibri", size=10, bold=True, color="B45309")
        info_fill = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
        info_font = Font(name="Calibri", size=10, bold=True, color="1D4ED8")

        def _norm_severity(raw_sev: str, raw_status: str) -> str:
            s = (raw_sev or "").strip().lower()
            st = (raw_status or "").strip().lower()
            if s in ("critical", "high") or st == "fail":
                return "Critical"
            if s in ("warning", "medium") or st == "warning":
                return "Warning"
            return "Info"

        # --- Sheet 2: SEO & Website Checks (Critical -> Warning -> Info, excluding Pass) ---
        ws2 = wb.create_sheet(title="SEO & Website Checks")
        ws2.views.sheetView[0].showGridLines = True
        s2_headers = [
            ("Business Name", 26, "left"),
            ("Website URL", 26, "left"),
            ("Severity", 12, "center"),
            ("Check Name", 28, "left"),
            ("Status", 12, "center"),
            ("Affected Count", 14, "center"),
            ("Affected URLs", 34, "left"),
            ("Evidence", 34, "left"),
            ("Recommended Fix", 38, "left"),
        ]
        ws2.row_dimensions[1].height = 28
        for col_idx, (col_name, _, _) in enumerate(s2_headers, start=1):
            c = ws2.cell(row=1, column=col_idx, value=col_name)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = cell_border

        check_rows = []
        for lead in leads:
            sr = lead.seo_report if isinstance(getattr(lead, "seo_report", None), dict) else None
            if not sr:
                continue
            wq = sr.get("work_queue") or []
            if isinstance(wq, list) and wq:
                for item in wq:
                    if not isinstance(item, dict):
                        continue
                    status_val = str(item.get("status") or item.get("severity") or "Info")
                    if status_val.strip().lower() == "pass":
                        continue
                    sev_label = _norm_severity(str(item.get("severity") or ""), status_val)
                    urls = item.get("affected_urls") or []
                    urls_str = "; ".join(str(u) for u in urls[:5]) if isinstance(urls, list) else str(urls)
                    check_rows.append((
                        sev_order.get(sev_label.lower(), 2),
                        lead.name or "",
                        [
                            lead.name or "",
                            lead.website_url or sr.get("final_url") or "",
                            sev_label,
                            str(item.get("title") or item.get("check_key") or ""),
                            status_val,
                            int(item.get("affected_count") or 1),
                            urls_str,
                            str(item.get("evidence") or ""),
                            str(item.get("how_to_fix") or ""),
                        ],
                    ))
            else:
                issues = sr.get("issues") or {}
                if isinstance(issues, dict):
                    for key, iss in issues.items():
                        if not isinstance(iss, dict):
                            continue
                        status_val = str(iss.get("audit_status") or "")
                        if status_val.strip().lower() == "pass":
                            continue
                        sev_label = _norm_severity(str(iss.get("severity") or iss.get("priority") or ""), status_val)
                        check_rows.append((
                            sev_order.get(sev_label.lower(), 2),
                            lead.name or "",
                            [
                                lead.name or "",
                                lead.website_url or sr.get("final_url") or "",
                                sev_label,
                                str(iss.get("check_name") or key),
                                status_val or sev_label,
                                1,
                                lead.website_url or sr.get("final_url") or "",
                                str(iss.get("evidence") or ""),
                                str(iss.get("recommended_fix") or ""),
                            ],
                        ))

        check_rows.sort(key=lambda x: (x[0], x[1].lower()))
        for r_idx, (_, _, row_vals) in enumerate(check_rows, start=2):
            ws2.row_dimensions[r_idx].height = 20
            row_fill = even_row_fill if r_idx % 2 == 0 else odd_row_fill
            for c_idx, val in enumerate(row_vals, start=1):
                c = ws2.cell(row=r_idx, column=c_idx, value=_xlsx_safe(val))
                c.fill = row_fill
                c.font = body_font
                c.border = cell_border
                c.alignment = Alignment(horizontal=s2_headers[c_idx - 1][2], vertical="center")
                if c_idx == 3:  # Severity
                    if val == "Critical":
                        c.fill = crit_fill
                        c.font = crit_font
                    elif val == "Warning":
                        c.fill = warn_fill
                        c.font = warn_font
                    else:
                        c.fill = info_fill
                        c.font = info_font
                elif c_idx == 2 and val and str(val).startswith("http"):
                    c.hyperlink = str(val)
                    c.font = link_font

        for c_idx, (_, min_w, _) in enumerate(s2_headers, start=1):
            ws2.column_dimensions[get_column_letter(c_idx)].width = min_w
        ws2.auto_filter.ref = f"A1:{get_column_letter(len(s2_headers))}{max(len(check_rows) + 1, 2)}"
        ws2.freeze_panes = "A2"

        # --- Sheet 3: Full SEO Audit Report (Strict N/A Policy) ---
        ws3 = wb.create_sheet(title="Full SEO Audit Report")
        ws3.views.sheetView[0].showGridLines = True
        s3_headers = [
            ("Business Name", 26, "left"),
            ("Website URL", 26, "left"),
            ("Final URL", 26, "left"),
            ("SEO Health Score", 18, "center"),
            ("Opportunity Score", 18, "center"),
            ("Pitch Priority", 24, "center"),
            ("JS-Rendered", 14, "center"),
            ("Pages Crawled", 14, "center"),
            ("Broken Links", 14, "center"),
            ("Redirect Chains", 16, "center"),
            ("Duplicate Titles", 16, "center"),
            ("Duplicate Metas", 16, "center"),
            ("Mixed Content", 14, "center"),
            ("Security Headers %", 18, "center"),
            ("SSL Status", 20, "center"),
            ("Server TTFB", 16, "center"),
            ("PageSpeed Mobile", 18, "center"),
            ("PageSpeed Desktop", 18, "center"),
            ("Open PageRank", 16, "center"),
            ("AI / Icebreaker Hook", 42, "left"),
        ]
        ws3.row_dimensions[1].height = 28
        for col_idx, (col_name, _, _) in enumerate(s3_headers, start=1):
            c = ws3.cell(row=1, column=col_idx, value=col_name)
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = cell_border

        for r_idx, lead in enumerate(leads, start=2):
            ws3.row_dimensions[r_idx].height = 20
            row_fill = even_row_fill if r_idx % 2 == 0 else odd_row_fill
            sr = lead.seo_report if isinstance(getattr(lead, "seo_report", None), dict) else {}
            score_val = sr.get("seo_health_score")
            opp_val = sr.get("opportunity_score")
            sec_val = sr.get("security_headers_score")
            ps = sr.get("pagespeed_data") if isinstance(sr.get("pagespeed_data"), dict) else {}
            opr = sr.get("open_pagerank_data") if isinstance(sr.get("open_pagerank_data"), dict) else {}

            has_sr = bool(sr)
            row_vals = [
                lead.name or "",
                lead.website_url or "",
                sr.get("final_url") or lead.website_url or "N/A",
                score_val if score_val is not None else "N/A",
                opp_val if opp_val is not None else "N/A",
                sr.get("lead_pitch_priority") or "N/A",
                ("Yes (Partial)" if sr.get("is_js_rendered") else "No") if has_sr else "N/A",
                sr.get("pages_crawled") if has_sr else "N/A",
                sr.get("broken_links_count", 0) if has_sr else "N/A",
                sr.get("redirect_chains_count", 0) if has_sr else "N/A",
                sr.get("duplicate_titles_count", 0) if has_sr else "N/A",
                sr.get("duplicate_metas_count", 0) if has_sr else "N/A",
                sr.get("mixed_content_count", 0) if has_sr else "N/A",
                f"{sec_val}%" if sec_val is not None else "N/A",
                sr.get("ssl_status") or "N/A",
                sr.get("server_response_ttfb") or "N/A",
                ps.get("mobile_score") if ps.get("mobile_score") is not None else "N/A",
                ps.get("desktop_score") if ps.get("desktop_score") is not None else "N/A",
                opr.get("page_rank_decimal") if opr.get("page_rank_decimal") is not None else "N/A",
                sr.get("icebreaker_hook") or "",
            ]
            for c_idx, val in enumerate(row_vals, start=1):
                c = ws3.cell(row=r_idx, column=c_idx, value=_xlsx_safe(val))
                c.fill = row_fill
                c.font = body_font
                c.border = cell_border
                c.alignment = Alignment(horizontal=s3_headers[c_idx - 1][2], vertical="center")
                if c_idx in (2, 3) and val and str(val).startswith("http"):
                    c.hyperlink = str(val)
                    c.font = link_font

        for c_idx, (_, min_w, _) in enumerate(s3_headers, start=1):
            ws3.column_dimensions[get_column_letter(c_idx)].width = min_w
        ws3.auto_filter.ref = f"A1:{get_column_letter(len(s3_headers))}{len(leads) + 1}"
        ws3.freeze_panes = "A2"

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return output.getvalue()
