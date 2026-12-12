"""
Universal Website Signal Extractor (Layer 1 — Pure Code via selectolax).
Parses HTML once at C-speed and extracts 25 boolean signals, copyright_year,
schema_types, and concise evidence snippets for fast-exit qualification.
"""

import datetime
import json
import re
from typing import Any, Dict, List, Optional, Tuple

try:
    from selectolax.lexbor import LexborHTMLParser as HTMLParser
except ImportError:
    from selectolax.parser import HTMLParser

from agent.website_intel.schemas import SUPPORTED_SIGNALS

_DELIVERY_PARTNERS = (
    "deliveroo.",
    "ubereats.com",
    "doordash.com",
    "just-eat.",
    "justeat.",
    "grubhub.com",
    "foodpanda.",
    "seamless.com",
    "chownow.com",
    "toasttab.com",
    "order.online",
    "gloriafood.com",
    "menulog.",
)

_BOOKING_DOMAINS = (
    "calendly.com",
    "opentable.",
    "resy.com",
    "fresha.com",
    "mindbodyonline.com",
    "squareup.com/appointments",
    "booksy.com",
    "acuityscheduling.com",
    "simplybook.",
    "vagaro.com",
    "sevenrooms.com",
    "tock.com",
    "thefork.",
    "quandoo.",
    "setmore.com",
    "zocdoc.com",
    "resdiary.",
    "designmynight.",
    "dishcult.",
    "tableagent.",
    "libroreserve.",
    "favouritetable.",
    "simpleerb.",
    "dojo.app",
    "resos.",
    "accessmybooking.",
    "tablecheck.",
    "eatapp.",
    "getwisely.",
)

_LIVE_CHAT_TOKENS = (
    "widget.intercom.io",
    "intercomcdn.com",
    "embed.tawk.to",
    "client.crisp.chat",
    "js.driftt.com",
    "code.tidio.co",
    "static.zdassets.com",
    "livechatinc.com",
    "lc.chat",
    "olark.com",
    "hubspot.com/conversations",
    "wa.me/",
    "api.whatsapp.com/send",
)

_SOCIAL_DOMAINS = (
    "facebook.com/",
    "instagram.com/",
    "linkedin.com/",
    "twitter.com/",
    "x.com/",
    "youtube.com/",
    "tiktok.com/",
)

_REVIEWS_TOKENS = (
    "trustpilot.com",
    "elfsight.com",
    "birdeye.com",
    "podium.com",
    "reviews.io",
    "yotpo.com",
    "judge.me",
    "stamped.io",
    "feefo.com",
    "google-reviews",
)

_CART_PATH_RE = re.compile(r"(?:/cart|/basket|/bag|/my-cart|/shopping-cart|\?add-to-cart=)", re.I)
_CHECKOUT_PATH_RE = re.compile(r"(?:/checkout|/check-out)", re.I)
_ONLINE_ORDER_TEXT_RE = re.compile(
    r"\b(?:order\s+online|order\s+now|order\s+food|online\s+order(?:ing)?|food\s+delivery|order\s+takeaway|order\s+delivery|add\s+to\s+cart|add\s+to\s+bag|add\s+to\s+basket)\b",
    re.I,
)
_BOOKING_TEXT_RE = re.compile(
    r"\b(?:book\s+now|book\s+a\s+table|book\s+table|reserve\s+a\s+table|table\s+booking|book\s+appointment|book\s+online|schedule\s+(?:a\s+)?(?:call|appointment|demo|consultation)|book\s+class)\b",
    re.I,
)
_QUOTE_TEXT_RE = re.compile(r"\b(?:get\s+a\s+(?:free\s+)?quote|request\s+(?:a\s+)?quote|free\s+estimate|instant\s+quote)\b", re.I)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,10}\b")
_PHONE_RE = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{2,4}[\s.-])\d{3,4}[\s.-]\d{3,4}\b")
_COPYRIGHT_RE = re.compile(
    r"(?:copyright\s*)?(?:©|&copy;|copyright)\s*((?:19|20)\d{2})(?:\s*[-–—]\s*((?:19|20)\d{2}))?",
    re.I,
)


def _add_evidence(evidence: List[str], item: str, limit: int = 10) -> None:
    if item and item not in evidence and len(evidence) < limit:
        clean_item = item if len(item) <= 240 else item[:240].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
        evidence.append(clean_item)


def _extract_schema_types(tree: HTMLParser) -> List[str]:
    types: List[str] = []

    def _collect(obj: Any) -> None:
        if isinstance(obj, list):
            for el in obj:
                _collect(el)
        elif isinstance(obj, dict):
            t = obj.get("@type")
            if isinstance(t, str) and t.strip() and t not in types:
                types.append(t.strip())
            elif isinstance(t, list):
                for item in t:
                    if isinstance(item, str) and item.strip() and item not in types:
                        types.append(item.strip())
            if isinstance(obj.get("@graph"), list):
                _collect(obj["@graph"])

    for node in tree.css('script[type*="ld+json"]'):
        raw = node.text(strip=True)
        if not raw:
            continue
        try:
            _collect(json.loads(raw))
        except Exception:
            continue
    return types[:6]


def extract_universal_signals(html: str, url: str = "") -> Tuple[Dict[str, Any], List[str]]:
    """
    Extracts 25 canonical boolean signals + copyright_year + schema_types + concise evidence list
    from a single selectolax parse of the page HTML.
    """
    signals: Dict[str, Any] = {k: False for k in SUPPORTED_SIGNALS}
    signals["copyright_year"] = None
    signals["schema_types"] = []
    evidence: List[str] = []

    if url and url.strip().lower().startswith("https://"):
        signals["has_ssl"] = True

    if not html:
        return signals, evidence

    raw_lower = html.lower()
    tree = HTMLParser(html)

    # 1. Links & Buttons scan
    for node in tree.css("a, button"):
        href = (node.attributes.get("href") or "").strip()
        href_low = href.lower()
        label = " ".join((node.text(separator=" ", strip=True) or "").split())
        label_low = label.lower()

        if href_low:
            if not signals["has_delivery_partner"]:
                for partner in _DELIVERY_PARTNERS:
                    if partner in href_low:
                        signals["has_delivery_partner"] = True
                        signals["has_online_order"] = True
                        _add_evidence(evidence, f"delivery_partner: {partner.rstrip('.')}")
                        break

            if not signals["has_cart"] and _CART_PATH_RE.search(href_low):
                signals["has_cart"] = True
                _add_evidence(evidence, f"cart: {href[:60]}")

            if not signals["has_checkout"] and _CHECKOUT_PATH_RE.search(href_low):
                signals["has_checkout"] = True
                _add_evidence(evidence, f"checkout: {href[:60]}")

            if not signals["has_booking"]:
                for dom in _BOOKING_DOMAINS:
                    if dom in href_low:
                        signals["has_booking"] = True
                        _add_evidence(evidence, f"booking: {dom.rstrip('.')}")
                        break

            if not signals["has_pricing_page"] and re.search(r"/(?:pricing|plans|packages|rates)\b", href_low):
                signals["has_pricing_page"] = True
                _add_evidence(evidence, f"pricing: {href[:50]}")

            if not signals["has_privacy_policy"] and re.search(r"privacy|gdpr|data-protection", href_low):
                signals["has_privacy_policy"] = True

            if not signals["has_blog"] and re.search(r"/(?:blog|articles|news|insights)\b", href_low):
                signals["has_blog"] = True

            if not signals["has_careers"] and re.search(r"/(?:careers|jobs|join-us|hiring)\b", href_low):
                signals["has_careers"] = True

            if not signals["has_email"] and href_low.startswith("mailto:"):
                signals["has_email"] = True
            if not signals["has_booking"] and href_low.startswith("mailto:"):
                mailto_addr = href_low.split(":", 1)[1].split("?", 1)[0].strip()
                local_part = mailto_addr.split("@", 1)[0]
                if any(tok in local_part for tok in ("booking", "bookings", "reservation", "reservations", "reserve", "table")):
                    signals["has_booking"] = True
                    _add_evidence(evidence, f"booking_email: {mailto_addr[:50]}")

            if not signals["has_phone"] and href_low.startswith("tel:"):
                signals["has_phone"] = True

            if not signals["has_social_links"]:
                for sdom in _SOCIAL_DOMAINS:
                    if sdom in href_low:
                        signals["has_social_links"] = True
                        break

            if not signals["has_live_chat"] and ("wa.me/" in href_low or "api.whatsapp.com/send" in href_low):
                signals["has_live_chat"] = True
                _add_evidence(evidence, "chat: whatsapp")

        if label_low:
            if not signals["has_online_order"] and _ONLINE_ORDER_TEXT_RE.search(label_low):
                signals["has_online_order"] = True
                _add_evidence(evidence, f"order_cta: {label if len(label) <= 45 else label[:45].rsplit(' ', 1)[0]}")

            if not signals["has_booking"] and _BOOKING_TEXT_RE.search(label_low):
                signals["has_booking"] = True
                _add_evidence(evidence, f"booking_cta: {label if len(label) <= 45 else label[:45].rsplit(' ', 1)[0]}")

            if not signals["has_quote_form"] and _QUOTE_TEXT_RE.search(label_low):
                signals["has_quote_form"] = True
                _add_evidence(evidence, f"quote_cta: {label if len(label) <= 45 else label[:45].rsplit(' ', 1)[0]}")

            if not signals["has_pricing_page"] and label_low in ("pricing", "plans", "plans & pricing"):
                signals["has_pricing_page"] = True
                _add_evidence(evidence, f"pricing_cta: {label if len(label) <= 40 else label[:40].rsplit(' ', 1)[0]}")

            if not signals["has_privacy_policy"] and "privacy policy" in label_low:
                signals["has_privacy_policy"] = True

    if signals["has_cart"] or signals["has_checkout"]:
        signals["has_online_order"] = True

    # 2. Forms scan (contact, quote, newsletter)
    for form in tree.css("form"):
        form_text = " ".join((form.text(separator=" ", strip=True) or "").split()).lower()
        form_html = (form.html or "").lower()
        has_textarea = form.css_first("textarea") is not None
        has_email_input = form.css_first('input[type="email"], input[name*="email" i]') is not None
        if has_textarea or any(k in form_text or k in form_html for k in ("contact", "message", "enquiry", "inquiry", "get in touch")):
            signals["has_contact_form"] = True
        if _QUOTE_TEXT_RE.search(form_text) or "quote" in form_html or "estimate" in form_html:
            signals["has_quote_form"] = True
            signals["has_contact_form"] = True
            _add_evidence(evidence, "form: quote/estimate")
        if has_email_input and any(k in form_text or k in form_html for k in ("newsletter", "subscribe", "updates", "mailing list")):
            signals["has_newsletter"] = True

    # 3. Scripts, iframes, pixels, live chat & reviews widgets
    if not signals["has_booking"]:
        for node in tree.css("iframe[src], script[src]"):
            src_low = (node.attributes.get("src") or "").strip().lower()
            if not src_low:
                continue
            for dom in _BOOKING_DOMAINS:
                if dom in src_low:
                    signals["has_booking"] = True
                    _add_evidence(evidence, f"booking_widget: {dom.rstrip('.')}")
                    break
            if signals["has_booking"]:
                break
    if not signals["has_live_chat"]:
        for tok in _LIVE_CHAT_TOKENS:
            if tok in raw_lower:
                signals["has_live_chat"] = True
                _add_evidence(evidence, f"chat_widget: {tok.split('/')[0]}")
                break

    if (
        "googletagmanager.com/gtag/js?id=g-" in raw_lower
        or "google-analytics.com/g/collect" in raw_lower
        or re.search(r"gtag\(\s*['\"]config['\"]\s*,\s*['\"]G-[A-Z0-9]{6,14}['\"]", html)
    ):
        signals["has_ga4"] = True
    if "googletagmanager.com/gtm.js" in raw_lower or re.search(r"\bgtm-[a-z0-9]{4,}\b", raw_lower):
        signals["has_gtm"] = True
    if "connect.facebook.net" in raw_lower or "fbq(" in raw_lower:
        signals["has_meta_pixel"] = True
    if "googleadservices.com" in raw_lower or re.search(r"\baw-\d{6,}\b", raw_lower):
        signals["has_google_ads"] = True
    if "analytics.tiktok.com" in raw_lower or "ttq.load" in raw_lower:
        signals["has_tiktok_pixel"] = True

    for rtok in _REVIEWS_TOKENS:
        if rtok in raw_lower:
            signals["has_reviews_widget"] = True
            break

    # 4. Schema.org JSON-LD
    schema_types = _extract_schema_types(tree)
    if schema_types or "schema.org" in raw_lower:
        signals["has_schema_org"] = True
        signals["schema_types"] = schema_types

    # 5. Contact fallback & copyright year from visible text
    body_node = tree.body
    visible_text = body_node.text(separator=" ", strip=True)[:40000] if body_node else html[:20000]
    if not signals["has_email"] and _EMAIL_RE.search(visible_text):
        signals["has_email"] = True
    if not signals["has_booking"]:
        for em in _EMAIL_RE.findall(visible_text):
            local_part = em.lower().split("@", 1)[0]
            if any(tok in local_part for tok in ("booking", "bookings", "reservation", "reservations", "reserve")):
                signals["has_booking"] = True
                _add_evidence(evidence, f"booking_email: {em.lower()[:50]}")
                break
    if not signals["has_phone"] and _PHONE_RE.search(visible_text):
        signals["has_phone"] = True

    years: List[int] = []
    for m in _COPYRIGHT_RE.finditer(visible_text):
        for grp in m.groups():
            if grp and grp.isdigit():
                yr = int(grp)
                if 1995 <= yr <= datetime.datetime.now(datetime.timezone.utc).year + 1:
                    years.append(yr)
    if years:
        latest_year = max(years)
        signals["copyright_year"] = latest_year
        current_year = datetime.datetime.now(datetime.timezone.utc).year
        signals["has_recent_copyright"] = latest_year >= (current_year - 2)

    return signals, evidence


def evaluate_required_signals(signals: Dict[str, Any], signals_required: Dict[str, bool]) -> bool:
    """Returns True if every required boolean signal matches the extracted signals dict."""
    if not signals_required:
        return True
    for key, expected in signals_required.items():
        actual = bool(signals.get(key, False))
        if actual != bool(expected):
            return False
    return True
