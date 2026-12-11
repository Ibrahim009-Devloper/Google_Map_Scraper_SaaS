"""
High-Speed Website Deep Scraping & Contact Intelligence Enricher.
Extracts verified business emails, social media profiles (Facebook, Instagram, LinkedIn, WhatsApp),
phone numbers, and detects CMS platforms (WordPress, Shopify, Wix, Squarespace, Webflow).

Key Features:
- Advanced Anti-Obfuscation & Regex Engine: Cloudflare XOR decoder, mailto unquoter, HTML unescape,
  and anti-bot text de-obfuscation ('info [at] domain [dot] com').
- Strict Junk Filter: Eliminates template placeholders ('you@company.com', 'user@example.com'),
  dummy domains ('company.com', 'domain.com'), image retina assets ('@2x.png'), and server alert daemons.
- Single Best Email Ranker: Picks strictly ONE authentic, highest-scoring business contact email
  (prioritizing company domain match and 'info@', 'contact@', 'enquiries@' prefixes).
- Lightning Speed with Early Stopping:
  - 6-second timeout prevents slow/dead sites from hanging worker threads.
  - If a verified domain email is found on the homepage, subpage crawling is skipped immediately.
  - Subpages (/contact, /about) are crawled concurrently in parallel only when necessary.
"""

import html
import ipaddress
import json
import logging
import re
import threading
import time
import ssl
import urllib.request
import urllib.error
from urllib.parse import urljoin, urlparse, unquote
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED
from typing import List, Optional, Set, Tuple, Dict, Any, Callable

logger = logging.getLogger(__name__)

from bs4 import BeautifulSoup
from curl_cffi import requests

from config import DEFAULT_IMPERSONATE, WEB_TIMEOUT, MAX_CONCURRENT_ENRICHMENT, MAX_ENRICHMENT_WORKERS
from proxy_manager import get_proxy_manager, redact_proxy_text
from agent.schemas import LeadItem, SocialLinks
from agent.cleaner import clean_phone_number, clean_website_url, clean_social_url, clean_social_links

# Advanced Email Regex (handles international characters, subdomains, and clean boundaries)
EMAIL_REGEX = re.compile(
    r"\b[A-Za-z0-9](?:[A-Za-z0-9._%+-]*[A-Za-z0-9])?@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,12}\b",
    re.IGNORECASE
)

# Linear O(N) Deobfuscation regexes (No catastrophic backtracking)
RE_OBFUSCATED_AT = re.compile(r"\[\s*(?:at|@)\s*\]|\(\s*(?:at|@)\s*\)|\s+at\s+", re.IGNORECASE)
RE_OBFUSCATED_DOT = re.compile(r"\[\s*dot\s*\]|\(\s*dot\s*\)|\s+dot\s+", re.IGNORECASE)
RE_SPACED_AT = re.compile(r"\s*@\s*")
RE_SPACED_DOT = re.compile(r"\s*\.\s*")

# Common non-email media & file extensions that produce false positives
JUNK_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".bmp", ".ico",
    ".js", ".css", ".woff", ".woff2", ".ttf", ".eot",
    ".mp4", ".avi", ".mov", ".zip", ".pdf", ".map", ".tar", ".gz",
    ".m3u8", ".ts", ".xml", ".json", ".vue", ".jsx", ".tsx"
)

# Blacklist of template, dummy, CDN, tech, and placeholder domains
JUNK_DOMAINS = {
    # Generic placeholder domains commonly left in web templates & themes
    "company.com", "yourcompany.com", "mycompany.com", "ourcompany.com",
    "domain.com", "yourdomain.com", "mydomain.com", "sample.com",
    "example.com", "example.org", "example.net", "test.com", "testing.com",
    "website.com", "yourwebsite.com", "mywebsite.com", "site.com", "yoursite.com",
    "email.com", "youremail.com", "temp.com", "temporary.com",
    "themeforest.net", "envato.com", "wix.com", "wixpress.com",
    "wordpress.org", "wordpress.com", "wp.com", "woocommerce.com",
    "shopify.com", "myshopify.com", "squarespace.com", "webflow.io",
    "bootstrap.com", "getbootstrap.com", "placeholder.com", "dummy.com",
    # Service, error reporting, tracking, CDN & tech vendor domains
    "sentry.io", "sentry-cdn.com", "bugsnag.com", "rollbar.com",
    "cloudflare.com", "gravatar.com", "schema.org", "w3.org",
    "googleapis.com", "gstatic.com", "google.com", "google-analytics.com",
    "facebook.com", "instagram.com", "twitter.com", "linkedin.com",
    "apple.com", "microsoft.com", "github.com", "gitlab.com",
    "bootstrapcdn.com", "jquery.com", "unpkg.com", "jsdelivr.net",
    "sendgrid.net", "mailchimp.com", "hubspot.com",
}

# Blacklist of dummy placeholder usernames and automated server daemon accounts
JUNK_USERNAMES = {
    "you", "your", "user", "username", "name", "yourname", "myname",
    "someone", "sample", "example", "test", "testing", "demo", "dummy",
    "admin_email", "email", "mail", "first.last", "firstname.lastname",
    "john.doe", "jane.doe", "user.name",
    # Automated server alerts, daemons, postmasters
    "noreply", "no-reply", "donotreply", "do-not-reply",
    "mailer-daemon", "postmaster", "hostmaster", "webmaster",
    "abuse", "security", "security-alert", "security.alerts", "alerts", "alert",
    "infosecurity", "infosecurity.alerts", "spam", "daemon", "root",
    # Non-outreach corporate compliance, press, investor, and privacy inboxes
    "esg", "pr", "press", "media", "privacy", "dpo", "legal", "gdpr",
    "compliance", "investor", "investors", "ir", "accessibility",
    "ethics", "whistleblower", "dataprivacy", "dataprotection",
    "officer", "grievance", "nodal",
}

# Strict blacklist for social handles/URLs (builder, agency, and share dialogs)
BLACKLISTED_SOCIAL_PATTERNS = (
    "wix", "wixstudio", "squarespace", "wordpress", "godaddy", "webflow", "hibu", "shopify",
    "facebook.com/sharer", "facebook.com/share.php", "instagram.com/p/"
)

# Strict email domain/prefix blacklist (builders, agencies, template defaults, platform vendors)
BLACKLISTED_EMAIL_DOMAINS = {
    "wix.com", "ndiscovered.com", "hibu.com", "godaddy.com", "squarespace.com",
    "sentry.io", "example.com", "domain.com", "email.com", "yoursite.com",
    "tidakada.com", "gnu.org", "fsf.org", "wordpress.org", "woocommerce.com",
    "elementor.com", "yoast.com", "w3.org", "schema.org",
    "nhs.net", "flipdish.com", "deliveroo.co.uk", "deliveroo.com", "ubereats.com",
    "just-eat.co.uk", "doordash.com", "toasttab.com", "opentable.com", "opentable.co.uk",
    "resdiary.com", "designmynight.com", "sevenrooms.com", "calendly.com", "fresha.com",
    "mindbodyonline.com", "dentistlocator.co.uk", "mapquest.com", "hotfitness.net",
    "foursquare.com", "tripadvisor.com", "zomato.com", "grubhub.com", "seamless.com",
    "dentistnearme.uk", "dentistnearme.co.uk", "findadentist.com", "dentalguide.co.uk",
}

TECHNICAL_LOCAL_KEYWORDS = re.compile(
    r"(?:^|[-_.])(?:sentry|ingest|dsn|bugsnag|rollbar|datadog|telemetry|tracking|tracker|pixel|beacon|"
    r"webhook|mailer[-_.]?daemon|no[-_.]?reply|donotreply)(?:$|[-_.])",
    re.I,
)

TECHNICAL_SUBDOMAIN_KEYWORDS = re.compile(
    r"(?:^|-)(?:sentry|ingest|elb|alb|nlb|cdn|static|assets|media|img|images|cache|logs|logging|"
    r"telemetry|metrics|analytics|tracking|track|pixel|beacon|monitor|monitoring|errors?|crash|debug|"
    r"staging|stage|dev|test|qa|sandbox|internal|intranet|vpn|proxy|api|graphql|webhooks?|smtp|imap|"
    r"pop3?|mx\d*|bounce[s]?|mailer|o\d{4,})(?:$|-)",
    re.I,
)

SKIP_SUBPAGE_PATTERNS = re.compile(
    r"\.(?:pdf|jpe?g|png|gif|svg|webp|zip|rar|mp4|mp3|doc|docx|xls|xlsx|css|js)$",
    re.I,
)

SKIP_SUBPAGE_PATHS = re.compile(
    r"/(?:wp-admin|wp-login|wp-content|wp-includes|cart|checkout|my-account|login|register|"
    r"signup|signin|search|feed|tag|category|product|shop|blog/\d|cdn-cgi)\b",
    re.I,
)

SUBPAGE_PRIORITIES = [
    (re.compile(r"\b(?:contact(?:-us|_us|us)?|get-in-touch|reach-us|enquiry|inquiry|book-now|appointment)\b", re.I), 100),
    (re.compile(r"\b(?:about(?:-us|_us|us)?|who-we-are|our-story|company|profile|overview)\b", re.I), 85),
    (re.compile(r"\b(?:leadership|team|our-team|people|staff|management|founders?|executives?|board|partners?|doctors?|attorneys?|dentists?)\b", re.I), 75),
    (re.compile(r"\b(?:locations?|branches?|offices?|find-us|store-locator|visit-us)\b", re.I), 60),
    (re.compile(r"\b(?:support|help|customer-care|customer-service|info|faq)\b", re.I), 45),
    (re.compile(r"\b(?:impressum|legal|privacy|terms)\b", re.I), 30),
]


def is_safe_public_url(url_str: str) -> bool:
    """
    SSRF Guard: Ensures outbound website enrichment only connects to public HTTP(S) hosts
    and never loopback, link-local metadata (169.254.x.x), private RFC1918, or IPv6 ULA/link-local networks.
    """
    if not url_str:
        return False
    try:
        parsed = urlparse(url_str.strip())
        if parsed.scheme.lower() not in ("http", "https"):
            return False
        host = (parsed.hostname or "").lower().strip("[]")
        if not host:
            return False
        if (
            host == "localhost"
            or host.endswith(".local")
            or host.endswith(".internal")
            or host in ("0.0.0.0", "::1")
        ):
            return False

        try:
            ip = ipaddress.ip_address(host)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_unspecified
                or ip.is_reserved
                or ip.is_multicast
            ):
                return False
            if ip.version == 6:
                if host.startswith(("fc", "fd", "fe80")):
                    return False
        except ValueError:
            # Hostname (not a raw IP literal)
            pass

        return True
    except Exception:
        return False


def is_machine_hash_token(value: str) -> bool:
    """Detects hex hashes, UUIDs, pure long digit IDs, and machine-generated tokens."""
    s = (value or "").lower()
    if not s:
        return False
    if re.match(r"^[0-9a-f]{12,}$", s):
        return True
    if re.match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", s):
        return True
    for run in re.findall(r"[0-9a-f]{10,}", s):
        if re.search(r"\d", run) and re.search(r"[a-f]", run):
            return True
    if re.match(r"^\d{8,}$", s):
        return True
    if len(s) >= 20 and not re.search(r"[._-]", s):
        digits = len(re.findall(r"\d", s))
        if digits >= 4:
            return True
    return False

# Known national brands, directory, healthcare-portal, and aggregator domains
DIRECTORY_DOMAINS = {
    "rheem.com", "1800dentist.com", "yelp.com", "angi.com",
    "homeadvisor.com", "thumbtack.com", "yellowpages.com",
    "nhs.uk", "dentistlocator.co.uk", "whatclinic.com", "doctify.com",
    "healthgrades.com", "zocdoc.com", "vitals.com", "webmd.com",
    "yell.com", "thomsonlocal.com", "192.com", "bark.com",
    "checkatrade.com", "trustatrader.com", "mybuilder.com", "ratedpeople.com",
    "mapquest.com", "hotfitness.net", "foursquare.com", "tripadvisor.com",
    "zomato.com", "grubhub.com", "seamless.com", "doordash.com", "just-eat.co.uk",
    "dentistnearme.uk", "dentistnearme.co.uk", "findadentist.com", "dentalguide.co.uk",
    "wanderlog.com", "usmapiz.org", "unilocal.co.uk", "bizseek.co.uk", "bizzr.uk",
    "sbruk.com", "tradehand.com", "provenexpert.com", "locaji.co.uk", "eatwithnia.com",
    "sydney.com", "restaurantguru.com", "sluurpy.co.uk",
    "indiecoffee.london", "bestcoffee.guide", "europeancoffeetrip.com",
    "timeout.com", "eater.com", "theinfatuation.com", "designmynight.com",
    "squaremeal.co.uk", "goodfoodguide.co.uk", "culturetrip.com", "happycow.net",
    "thefork.co.uk", "opentable.co.uk", "opentable.com", "resy.com", "bookatable.co.uk",
}

# Subpage directory listing path patterns on corporate / manufacturer / city-guide domains
DIRECTORY_PATH_PATTERNS = (
    "/find-a-plumber", "/best-plumbers-in-", "/find-a-", "/find-an-",
    "/contractors/", "/directory/", "/locator/", "/dealers/",
    "/services/dentist/", "/dentists/", "/place/details/", "/listing/",
    "/listings/", "/business-directory/", "/services/provider/",
)

# Pattern-based directory/guide domain detector (catches unseen directory domains beyond the blocklist)
_DIRECTORY_DOMAIN_RE = re.compile(
    r"(?:^|[.\-])(?:directory|locator|finder|nearme|near-me|bestof|top10|listings?|businesslist|"
    r"yellowpages|whitepages|localguide|cityguide|foodguide|coffeeguide|pubguide|restaurantguide|"
    r"indiecoffee|indiefood|finda[a-z]+|uk[a-z]+spot)(?:[.\-]|$)",
    re.I,
)
_GUIDE_SUBPAGE_PATH_RE = re.compile(
    r"^/(?:venue|venues|place|places|cafe|cafes|coffee-shop|coffee-shops|restaurant|restaurants|"
    r"shop|shops|business|businesses|profile|profiles|provider|providers)/[a-z0-9\-]{3,}",
    re.I,
)


def is_directory_or_franchise_subpage(url: Optional[str], business_name: Optional[str] = None) -> bool:
    """Checks if a URL belongs to a directory, city guide, manufacturer aggregator, or franchise listing."""
    if not url:
        return False
    try:
        parsed = urlparse(url)
        netloc = parsed.netloc.replace("www.", "").lower()
        if ":" in netloc:
            netloc = netloc.split(":")[0]
        path = parsed.path.lower()

        # 1. Known directory / guide domain check
        if any(netloc == d or netloc.endswith("." + d) for d in DIRECTORY_DOMAINS):
            return True
        # 2. Pattern-based directory / guide domain check (catches unseen directory sites)
        if _DIRECTORY_DOMAIN_RE.search(netloc):
            return True
        # 3. Unambiguous directory path check
        if any(pat in path for pat in DIRECTORY_PATH_PATTERNS):
            return True
        # 4. City-guide / multi-listing path pattern when domain doesn't match the business name
        if _GUIDE_SUBPAGE_PATH_RE.search(path):
            if business_name:
                biz_tokens = [t for t in re.findall(r"[a-z0-9]{4,}", business_name.lower()) if t not in {"cafe", "coffee", "shop", "london", "restaurant", "dental", "plumbing", "limited"}]
                dom_root = netloc.split(".")[0]
                if biz_tokens and not any(tok in dom_root for tok in biz_tokens):
                    return True
            else:
                # Without business_name, flag clearly multi-venue guide paths on city TLDs (.london, .nyc, .guide)
                if netloc.endswith((".london", ".guide", ".directory", ".nyc")):
                    return True
    except Exception:
        pass
    return False


def is_valid_social_url(url: Optional[str]) -> bool:
    """Validates social URL, filtering out website builder templates and share links."""
    if not url:
        return False
    url_lower = url.lower()
    return not any(pat in url_lower for pat in BLACKLISTED_SOCIAL_PATTERNS)

# Canonical subpages prioritized when looking for contact information
CANONICAL_TARGETS = ["/contact", "/contact-us", "/about", "/about-us", "/reach-us", "/get-in-touch"]

SUBPAGE_PATTERNS = [
    # Top Priority (Score 10): Direct Contact & Get in Touch pages
    (re.compile(r"contact(?:-us|_us|us)?|reach(?:-us|_us)?|get-in-touch|contactpage", re.I), 10),
    # High Priority (Score 8): About, Story, Profile pages
    (re.compile(r"about(?:-us|_us|us)?|who-we-are|our-story|company|profile", re.I), 8),
    # Medium-High Priority (Score 6): Team, Branches, Location pages
    (re.compile(r"team|management|locations?|branches?|find-us|our-offices?", re.I), 6),
    # Medium Priority (Score 4): Support, Help, Info, Customer Care
    (re.compile(r"support|help|info|feedback|customer-care|helpdesk", re.I), 4),
    # Lower Priority (Score 2): Legal / Terms / Privacy
    (re.compile(r"privacy|terms|impressum|legal|disclaimer|corporate", re.I), 2),
]


def decode_cloudflare_email(cf_hex: str) -> Optional[str]:
    """
    Decodes emails protected by Cloudflare's email protection XOR cipher.
    Found in data-cfemail="..." and /cdn-cgi/l/email-protection#...
    """
    try:
        cf_hex = cf_hex.strip()
        if len(cf_hex) < 4:
            return None
        k = int(cf_hex[:2], 16)
        email = "".join([chr(int(cf_hex[i:i+2], 16) ^ k) for i in range(2, len(cf_hex), 2)])
        return email.strip().lower()
    except Exception:
        return None


def deobfuscate_text(text: str) -> str:
    """
    Deobfuscates text containing HTML entities, URL encodings,
    and anti-bot patterns like 'info [at] domain [dot] com' with linear O(N) regex.
    """
    if not text:
        return ""
    text = html.unescape(text)
    text = unquote(text)
    text = RE_OBFUSCATED_AT.sub("@", text)
    text = RE_OBFUSCATED_DOT.sub(".", text)
    text = RE_SPACED_AT.sub("@", text)
    text = RE_SPACED_DOT.sub(".", text)
    return text


def extract_domain(url: str) -> str:
    """Extracts root domain without subdomains or www (e.g. 'thecorporatedge.com')."""
    if not url:
        return ""
    try:
        netloc = urlparse(url if url.startswith(("http://", "https://")) else "https://" + url).netloc.lower()
        if ":" in netloc:
            netloc = netloc.split(":")[0]
        if netloc.startswith("www."):
            netloc = netloc[4:]
        return netloc
    except Exception:
        return ""


# Common English prose words falsely captured as TLDs from unspaced prose (e.g., and@ease.the)
REJECTED_TLD_WORDS = {
    "they", "the", "our", "their", "them", "these", "those",
    "book", "read", "view", "more", "home", "ease", "page",
    "site", "post", "blog", "time", "year", "days", "week",
    "month", "hour", "call", "help", "text", "form", "send",
    "look", "find", "good", "best", "next", "back", "here",
    "from", "with", "into", "that", "this", "what", "when",
    "where", "will", "have", "been", "were", "said", "make",
    "like", "just", "know", "take", "come", "could", "than",
    "reach", "about", "contact", "phone", "email", "mail",
    "open", "close", "start", "stop", "true", "false", "null",
    "and", "you", "your", "are", "not", "for", "but", "all",
}

# Approved / Standard IANA and real-world TLD whitelist
APPROVED_TLDS = {
    # Classic gTLDs & Infrastructure
    "com", "net", "org", "edu", "gov", "mil", "int", "info", "biz", "name", "pro",
    "coop", "aero", "museum", "mobi", "jobs", "tel", "asia", "cat", "post", "xxx",
    # Modern & Industry gTLDs
    "io", "ai", "co", "app", "dev", "tech", "online", "store", "site", "space",
    "website", "club", "vip", "live", "life", "world", "today", "guru", "expert",
    "solutions", "services", "agency", "media", "digital", "global", "center",
    "zone", "studio", "design", "house", "care", "clinic", "dental", "doctor",
    "health", "hospital", "legal", "law", "attorney", "finance", "accounting",
    "capital", "trade", "market", "business", "company", "enterprise", "group",
    "holdings", "ventures", "plumbing", "roofing", "construction", "build",
    "contractors", "repair", "electric", "solar", "clean", "green", "security",
    "systems", "cloud", "data", "software", "link", "click", "xyz", "top",
    "me", "tv", "cc", "ws", "fm", "am", "so", "to", "gg",
    # Primary Country Code ccTLDs
    "us", "uk", "ca", "au", "de", "fr", "bd", "in", "pk", "za", "nz", "nl",
    "ch", "se", "no", "fi", "dk", "es", "it", "pt", "ru", "cn", "jp", "kr",
    "sg", "my", "th", "ph", "vn", "id", "mx", "br", "ar", "cl", "ae", "sa",
    "eg", "tr", "gr", "pl", "cz", "ro", "hu", "ua", "at", "be", "ie", "hk",
    "tw", "ng", "ke", "gh", "ug", "tz", "kw", "qa", "om", "bh", "lk", "np",
}


def is_valid_email(email: str) -> bool:
    """
    Strictly validates extracted email addresses (Section 2.1):
    1. Filters out prose false-positives (me@ease.they, and@ease.the, etc.).
    2. Validates against approved TLD whitelist and rejects prose words.
    3. Rejects phone numbers in domain (reached@708-633-9614.reach).
    4. Filters out retina asset filenames (image@2x.png, logo@3x.webp).
    5. Strips trailing punctuation and rejects dummy placeholder domains/usernames.
    """
    if not email:
        return False
    # Strip whitespace, quotes, parentheses, brackets, and trailing punctuation
    clean = email.strip().strip(".,;:\"'()[]<>{} \t\r\n").lower()
    if len(clean) < 6 or len(clean) > 80:
        return False
    if clean.count("@") != 1:
        return False

    parts = clean.split("@")
    if len(parts) != 2:
        return False
    user_part, domain_part = parts

    if not user_part or not domain_part:
        return False
    if "." not in domain_part:
        return False
    if (
        user_part.startswith((".", "-", "_"))
        or user_part.endswith((".", "-", "_"))
        or ".." in user_part
        or ".." in domain_part
    ):
        return False

    # Check for phone numbers or dashes/dots in domain (e.g. 302.221.4200 or 708-633-9614)
    if re.search(r"\d{3}[\.\-_]\d{3}", domain_part) or re.search(r"\d{3,}[-_]\d{3,}", domain_part):
        return False

    # Reject non-email suffixes and dummy extensions
    if any(domain_part.endswith(bad_ext) for bad_ext in (
        ".name", ".local", ".test", ".invalid", ".png", ".jpg", ".jpeg",
        ".webp", ".svg", ".js", ".css", ".gif", ".pdf", ".zip"
    )):
        return False

    tld = domain_part.split(".")[-1].strip().lower()
    if len(tld) < 2 or len(tld) > 18 or not tld.isalpha():
        return False

    # Strict TLD Validation against English prose words
    if tld in REJECTED_TLD_WORDS:
        return False

    # Strict TLD Whitelist Check
    if tld not in APPROVED_TLDS:
        return False

    # Check junk extensions
    if clean.endswith(JUNK_EXTENSIONS) or tld in ("png", "jpg", "jpeg", "gif", "svg", "webp", "js", "css", "woff", "ttf", "pdf", "mp4", "zip", "xml", "json"):
        return False

    # Filter out retina image assets like logo@2x.png or icon@3x.jpg
    if re.search(r"@\d+x\.", clean, re.I):
        return False

    # Check junk and blacklisted builder/agency domains
    for junk_d in JUNK_DOMAINS.union(BLACKLISTED_EMAIL_DOMAINS):
        if domain_part == junk_d or domain_part.endswith("." + junk_d):
            return False

    # Check junk usernames (full match or prefix match for alerts/daemons)
    if user_part in JUNK_USERNAMES:
        return False
    if TECHNICAL_LOCAL_KEYWORDS.search(user_part):
        return False
    if is_machine_hash_token(user_part):
        return False
    if any(user_part.startswith(u) for u in ("noreply", "no-reply", "donotreply", "mailer-daemon", "infosecurity")):
        return False
    if any(user_part.endswith(u) for u in (".alerts", "_alerts", "-alerts")):
        return False

    # Reject technical / load-balancer / tracker / hash-bearing / 3+ nested subdomains
    labels = domain_part.split(".")
    if len(labels) < 2:
        return False
    if any(not lbl or lbl.startswith("-") or lbl.endswith("-") for lbl in labels):
        return False
    last_two = f"{labels[-2]}.{labels[-1]}"
    is_two_part_tld = bool(re.match(r"^(?:co|com|org|net|ac|gov|edu)\.[a-z]{2}$", last_two))
    root_label_count = 3 if (is_two_part_tld and len(labels) >= 3) else 2
    sub_labels = labels[: max(0, len(labels) - root_label_count)]

    if len(sub_labels) >= 3:
        return False
    for sub in sub_labels:
        if len(sub) > 24:
            return False
        if TECHNICAL_SUBDOMAIN_KEYWORDS.search(sub):
            return False
        if is_machine_hash_token(sub):
            return False

    root_main = labels[-root_label_count] if len(labels) >= root_label_count else ""
    if re.search(r"(?:^|-)(?:sentry|elb|wixpress)(?:$|-)", root_main, re.I):
        return False

    return True


def score_email(email: str, website_url: str) -> int:
    """
    Ranks extracted email addresses to select the single most authentic,
    valuable business contact email.
    """
    clean = email.strip().lower()
    parts = clean.split("@")
    if len(parts) != 2:
        return 0
    user_part, email_domain = parts
    site_domain = extract_domain(website_url)

    score = 0

    # 1. Highest priority: Email domain matches the business website domain (+100)
    if site_domain:
        if email_domain == site_domain or email_domain.endswith("." + site_domain):
            score += 100
        elif site_domain.endswith("." + email_domain):
            score += 80

    # 2. General primary business contact prefixes (+40 to +60)
    primary_prefixes = (
        "info", "contact", "hello", "enquiry", "enquiries",
        "office", "support", "help", "sales", "inquiry", "inquiries",
        "service", "care", "frontdesk", "reception"
    )
    if user_part in primary_prefixes:
        score += 60
    elif any(user_part.startswith(p) for p in primary_prefixes):
        score += 50
    elif any(p in user_part for p in ("contact", "info", "hello", "sales", "support", "enquiry")):
        score += 40
    elif user_part in ("admin", "marketing", "media", "press", "biz", "business"):
        score += 30
    elif user_part in ("hr", "careers", "jobs"):
        score += 20
    else:
        # Named individual email at company domain (e.g. john@thecorporatedge.com)
        score += 25

    # 3. Branch/brand-specific local part bonus (+25) when email belongs to a parent-chain domain
    # e.g., reception.sydneycbd@nationaldentalcare.com.au for cbddental.com.au beats generic reception@
    if site_domain and email_domain != site_domain:
        site_root = site_domain.split(".")[0]
        # Extract meaningful 3+ char brand/branch chunks (strip common generic industry suffixes)
        stripped = re.sub(r"(?:dental|clinic|group|plumbing|cafe|coffee|restaurant|hotel|shop|store|london|sydney|uk|au)$", "", site_root)
        if len(stripped) >= 3 and stripped in user_part:
            score += 25

    # 4. Known valid public mail services (if small business uses Gmail/Yahoo)
    public_domains = ("gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com")
    if email_domain in public_domains:
        score += 15

    return score


CONSUMER_ISP_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "outlook.com", "hotmail.com", "aol.com",
    "icloud.com", "msn.com", "comcast.net", "verizon.net", "att.net",
    "live.com", "protonmail.com", "proton.me", "me.com", "ymail.com", "sbcglobal.net",
    "cox.net", "charter.net", "bellsouth.net", "earthlink.net"
}

FREE_PROVIDER_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "ymail.com", "rocketmail.com", "myyahoo.com",
    "outlook.com", "hotmail.com", "live.com", "msn.com", "passport.com",
    "icloud.com", "me.com", "mac.com", "aol.com", "aim.com",
    "protonmail.com", "proton.me", "zoho.com", "gmx.com", "gmx.net", "mail.com",
    "yandex.com", "yandex.ru", "mail.ru", "comcast.net", "verizon.net", "att.net",
    "sbcglobal.net", "bellsouth.net", "cox.net", "charter.net", "earthlink.net",
    "optonline.net", "shaw.ca", "btinternet.com", "virginmedia.com", "orange.fr",
    "wanadoo.fr", "free.fr", "t-online.de", "web.de", "fastmail.com", "tutanota.com", "tuta.io",
}

_MX_CACHE: Dict[str, str] = {}


def classify_email_type(email: Optional[str], website_url: Optional[str] = None) -> str:
    """
    Classifies an email as 'Business Domain' vs 'Free Provider' (GEMINI2.md Section 5.1 Item 7).
    """
    if not email or "@" not in email:
        return ""
    clean = email.strip().lower()
    _, domain = clean.split("@", 1)
    domain = domain.strip().lower()

    if domain in FREE_PROVIDER_DOMAINS:
        return "Free Provider"

    for free_prefix in ("yahoo.", "hotmail.", "outlook.", "live.", "aol.", "gmail.", "proton."):
        if free_prefix in domain:
            return "Free Provider"

    return "Business Domain"


def verify_email_mx(email: Optional[str], timeout: float = 2.0) -> str:
    """
    Validates an email address via syntax and DNS MX record validation (GEMINI2.md Section 5.1 Item 7).
    Returns: 'Valid (Syntax + MX)', 'Risky', or 'Invalid'.
    """
    if not email:
        return "Invalid"
    clean = email.strip().lower()
    if not is_valid_email(clean):
        return "Invalid"
    if "@" not in clean:
        return "Invalid"

    _, domain = clean.split("@", 1)
    domain = domain.strip().lower()
    if not domain or "." not in domain:
        return "Invalid"

    if domain in _MX_CACHE:
        return _MX_CACHE[domain]

    if domain in FREE_PROVIDER_DOMAINS:
        _MX_CACHE[domain] = "Valid (Syntax + MX)"
        return "Valid (Syntax + MX)"

    # 1. DNS MX Lookup via dnspython using resilient public resolvers
    try:
        import dns.resolver
        res = dns.resolver.Resolver(configure=False)
        res.nameservers = ['8.8.8.8', '1.1.1.1', '8.8.4.4']
        res.timeout = timeout
        res.lifetime = timeout
        answers = res.resolve(domain, 'MX')
        if answers and len(answers) > 0:
            _MX_CACHE[domain] = "Valid (Syntax + MX)"
            return "Valid (Syntax + MX)"
    except Exception as e:
        e_str = str(e).lower()
        if "nxdomain" in e_str or "does not exist" in e_str:
            _MX_CACHE[domain] = "Invalid"
            return "Invalid"

    # 2. Resilient Fallback: DNS-over-HTTPS (Google Public DNS)
    try:
        import urllib.request
        import json
        req_url = f"https://dns.google/resolve?name={domain}&type=MX"
        req = urllib.request.Request(req_url, headers={"User-Agent": "LeadPulse-Audit/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as response:
            data = json.loads(response.read().decode("utf-8"))
            status = data.get("Status", 0)
            if status == 3:  # NXDOMAIN
                _MX_CACHE[domain] = "Invalid"
                return "Invalid"
            answers = data.get("Answer", [])
            if any(a.get("type") in (15, 1) for a in answers):
                _MX_CACHE[domain] = "Valid (Syntax + MX)"
                return "Valid (Syntax + MX)"
    except Exception:
        pass

    # If DNS lookup is inconclusive due to timeout or network, flag as Risky rather than falsely claiming Invalid
    _MX_CACHE[domain] = "Risky"
    return "Risky"


def is_third_party_agency_email(email: str, website_url: str, business_name: Optional[str] = None) -> bool:
    """
    Checks if an email belongs to an unrelated third-party web design agency / developer
    (e.g., contact@sansoxygen.com on pinnacleplumbingde.com) rather than the business itself.
    """
    clean = email.strip().lower()
    if "@" not in clean:
        return True
    _, email_domain = clean.split("@", 1)

    # 1. Allow consumer/ISP providers
    if email_domain in CONSUMER_ISP_DOMAINS:
        return False

    site_domain = extract_domain(website_url).lower()
    if not site_domain:
        return False

    # 2. Allow if email root domain matches website root domain
    if email_domain == site_domain or email_domain.endswith("." + site_domain) or site_domain.endswith("." + email_domain):
        return False

    # 3. Allow if sharing >= 5-char brand substring with website domain or business name
    site_tokens = set(re.findall(r"[a-z0-9]{4,}", site_domain))
    biz_tokens = set(re.findall(r"[a-z0-9]{4,}", (business_name or "").lower()))
    all_brand_tokens = site_tokens.union(biz_tokens)

    for tok in all_brand_tokens:
        if len(tok) >= 5 and tok in email_domain:
            return False

    # 4. If email domain shares zero words with Business Name or Website URL, reject as third-party agency
    email_domain_tokens = set(re.findall(r"[a-z0-9]{4,}", email_domain))
    if not email_domain_tokens.intersection(all_brand_tokens):
        return True

    return False


def select_best_single_email(emails: Set[str], website_url: str, business_name: Optional[str] = None) -> List[str]:
    """
    Selects exactly ONE best, most authentic business contact email.
    Eliminates duplicates, junk, agency footers, and secondary emails so that the export
    contains a single high-quality lead email.
    """
    if not emails:
        return []

    valid = [e for e in emails if is_valid_email(e)]
    if not valid:
        return []

    # Filter out unrelated third-party web agency / platform vendor emails (never fall back to third-party domains)
    biz_emails = [e for e in valid if not is_third_party_agency_email(e, website_url, business_name)]
    if not biz_emails:
        return []
    candidates = biz_emails

    # Sort by score descending, then by shorter username prefix (info@ preferred over very long words)
    sorted_emails = sorted(
        candidates,
        key=lambda e: (score_email(e, website_url), -len(e.split("@")[0])),
        reverse=True
    )

    return [sorted_emails[0]]


def extract_emails_from_page(soup: BeautifulSoup, raw_html: str) -> Set[str]:
    """
    Extracts all valid emails from a single webpage using a multi-stage detection strategy:
    1. Cloudflare data-cfemail XOR decoder
    2. Cloudflare email-protection href decoder
    3. mailto: links (with URL unquoting & multi-recipient support)
    4. Custom email attributes (itemprop="email", data-email, data-mail)
    5. Elements with class/id containing 'email' or 'contact'
    6. JSON-LD structured data (<script type="application/ld+json">)
    7. Meta tags (og:email, etc.)
    8. Deobfuscated raw HTML regex
    9. Visible soup text regex
    """
    found: Set[str] = set()

    # 1. Cloudflare data-cfemail
    for el in soup.find_all(attrs={"data-cfemail": True}):
        decoded = decode_cloudflare_email(el["data-cfemail"])
        if decoded and is_valid_email(decoded):
            found.add(decoded)

    # 2. Cloudflare href protection links
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if "/cdn-cgi/l/email-protection#" in href:
            cf_hex = href.split("#")[-1]
            decoded = decode_cloudflare_email(cf_hex)
            if decoded and is_valid_email(decoded):
                found.add(decoded)

    # 3. mailto: links
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("mailto:"):
            target = href.split(":", 1)[1].split("?")[0].strip()
            for em in re.split(r"[,;]", target):
                cleaned = unquote(em).strip().strip(".,;:\"'()[]<>{} \t\r\n").lower()
                if is_valid_email(cleaned):
                    found.add(cleaned)

    # 4. Attributes that frequently store emails
    for attr in ("data-email", "data-mail", "data-contact", "itemprop"):
        for el in soup.find_all(attrs={attr: True}):
            val = el[attr]
            if val and "@" in val:
                for em in EMAIL_REGEX.findall(val):
                    cleaned = em.strip().strip(".,;:\"'()[]<>{} \t\r\n").lower()
                    if is_valid_email(cleaned):
                        found.add(cleaned)

    # 5. Elements with email in class or id
    for el in soup.find_all(class_=re.compile(r"email|contact-mail", re.I)):
        text = el.get_text(separator=" ")
        for em in EMAIL_REGEX.findall(text):
            cleaned = em.strip().strip(".,;:\"'()[]<>{} \t\r\n").lower()
            if is_valid_email(cleaned):
                found.add(cleaned)

    # 6. JSON-LD structured data
    for script in soup.find_all("script", type=lambda t: t and "ld+json" in t):
        if script.string:
            for match in EMAIL_REGEX.findall(script.string):
                cleaned = match.strip().strip(".,;:\"'()[]<>{} \t\r\n").lower()
                if is_valid_email(cleaned):
                    found.add(cleaned)

    # 7. Meta tags
    for meta in soup.find_all("meta"):
        content = meta.get("content", "")
        if content and "@" in content:
            for match in EMAIL_REGEX.findall(content):
                cleaned = match.strip().strip(".,;:\"'()[]<>{} \t\r\n").lower()
                if is_valid_email(cleaned):
                    found.add(cleaned)

    # 8. Raw HTML text (strip URL-embedded credentials, Sentry DSNs, and base64 data URIs before regex scan)
    if raw_html:
        sanitized_html = raw_html[:150000]
        sanitized_html = re.sub(
            r"\b(?:https?|wss?|ftp|postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://[^\s\"'<>`\\@]+@[^\s\"'<>`\\]+",
            " ",
            sanitized_html,
            flags=re.I,
        )
        sanitized_html = re.sub(r"data:[a-z0-9/+.-]+;base64,[a-z0-9+/=]+", " ", sanitized_html, flags=re.I)
        sanitized_html = re.sub(r"<!--[\s\S]*?-->", " ", sanitized_html)
        sanitized_html = re.sub(r"/\*[\s\S]*?\*/", " ", sanitized_html)
        # Prevent literal JSON/JS escape sequences like "\nhello@domain.com" from gluing "n" onto the email
        sanitized_html = re.sub(r"\\[nrt]", " ", sanitized_html)
        for match in EMAIL_REGEX.findall(sanitized_html):
            cleaned = match.strip().strip(".,;:\"'()[]<>{} \t\r\n").lower()
            if is_valid_email(cleaned):
                found.add(cleaned)

    # 9. Visible soup text (clean scripts/styles/HTML comments, fast deobfuscate, then regex)
    from bs4 import Comment
    soup_text = " ".join([
        t.strip() for t in soup.find_all(string=True)
        if not isinstance(t, Comment) and t.parent.name not in ("script", "style", "svg", "noscript") and t.strip()
    ])
    if soup_text:
        deob_text = deobfuscate_text(soup_text[:50000])
        for match in EMAIL_REGEX.findall(deob_text):
            cleaned = match.strip().strip(".,;:\"'()[]<>{} \t\r\n").lower()
            if is_valid_email(cleaned):
                found.add(cleaned)

    return found


def extract_socials(soup: BeautifulSoup, current_socials: SocialLinks) -> SocialLinks:
    """Extracts Facebook, Instagram, LinkedIn, and WhatsApp links and sanitizes tracking parameters."""
    socials = SocialLinks(
        facebook=current_socials.facebook,
        instagram=current_socials.instagram,
        linkedin=current_socials.linkedin,
        whatsapp=current_socials.whatsapp,
    )

    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        href_lower = href.lower()

        if not socials.facebook and ("facebook.com/" in href_lower or "fb.com/" in href_lower):
            if is_valid_social_url(href) and "sharer" not in href_lower and "share.php" not in href_lower:
                socials.facebook = clean_social_url(href)

        elif not socials.instagram and "instagram.com/" in href_lower:
            if is_valid_social_url(href):
                socials.instagram = clean_social_url(href)

        elif not socials.linkedin and "linkedin.com/" in href_lower:
            if is_valid_social_url(href) and "sharearticle" not in href_lower and "sharing" not in href_lower:
                socials.linkedin = clean_social_url(href)

        elif not socials.whatsapp and ("wa.me/" in href_lower or "api.whatsapp.com/send" in href_lower):
            if is_valid_social_url(href):
                socials.whatsapp = clean_social_url(href)

    return socials


def extract_jsonld_objects(soup: BeautifulSoup) -> List[Dict[str, Any]]:
    """Extracts and flattens JSON-LD objects (including @graph arrays) from a page."""
    objects: List[Dict[str, Any]] = []

    def _push_node(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                _push_node(item)
            return
        if isinstance(node, dict):
            objects.append(node)
            graph = node.get("@graph")
            if isinstance(graph, list):
                for item in graph:
                    _push_node(item)

    for script in soup.find_all("script", type=lambda t: t and "ld+json" in t.lower()):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
            _push_node(parsed)
        except Exception:
            continue
    return objects


def extract_address_from_jsonld(json_ld: List[Dict[str, Any]]) -> Optional[str]:
    """Extracts a clean street address from JSON-LD structured data."""
    for obj in json_ld:
        addr = obj.get("address")
        if not addr:
            continue
        if isinstance(addr, str):
            clean = " ".join(addr.split()).strip()
            if 6 <= len(clean) <= 220:
                return clean
        elif isinstance(addr, dict):
            parts: List[str] = []
            for key in ("streetAddress", "addressLocality", "addressRegion", "postalCode", "addressCountry"):
                val = addr.get(key)
                txt = ""
                if isinstance(val, str):
                    txt = " ".join(val.split()).strip()
                elif isinstance(val, dict) and isinstance(val.get("name"), str):
                    txt = " ".join(val["name"].split()).strip()
                if txt and not any(p.lower() == txt.lower() for p in parts):
                    parts.append(txt)
            if len(parts) >= 2:
                return ", ".join(parts)[:220]
    return None


def clean_candidate_phone(raw: str) -> Optional[str]:
    """Validates and normalizes a candidate phone string, rejecting fake sequences and dates."""
    if not raw:
        return None
    cleaned = re.sub(r"[^\d+()\-\s.]", "", raw)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    digits = re.sub(r"\D", "", cleaned)
    if len(digits) < 7 or len(digits) > 15:
        return None
    if re.match(r"^(\d)\1{6,}$", digits):
        return None
    if re.match(r"^(?:19|20)\d{2}[-./](?:0[1-9]|1[0-2])[-./](?:0[1-9]|[12]\d|3[01])$", cleaned):
        return None
    if digits in ("1234567890", "0123456789"):
        return None
    return cleaned


def extract_phone_from_html(
    soup: BeautifulSoup,
    json_ld: Optional[List[Dict[str, Any]]] = None,
    country_code: str = "bd",
) -> Optional[str]:
    """
    Extracts business phone number from website if Google Maps phone was missing.
    Prioritizes tel: links, JSON-LD telephone, itemprop="telephone", and visible page text.
    """
    # 1. tel: links
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.lower().startswith("tel:"):
            raw_phone = unquote(href.split(":", 1)[1].split("?")[0]).strip()
            candidate = clean_candidate_phone(raw_phone)
            if candidate:
                return clean_phone_number(candidate, country_code=country_code) or candidate

    # 2. JSON-LD telephone field
    if json_ld:
        for obj in json_ld:
            tel = obj.get("telephone")
            if isinstance(tel, str):
                candidate = clean_candidate_phone(tel)
                if candidate:
                    return clean_phone_number(candidate, country_code=country_code) or candidate

    # 3. itemprop="telephone"
    el = soup.find(attrs={"itemprop": "telephone"})
    if el:
        text = el.get_text(strip=True)
        candidate = clean_candidate_phone(text)
        if candidate:
            return clean_phone_number(candidate, country_code=country_code) or candidate

    # 4. Visible page text (excluding scripts/styles/svgs/noscript/template)
    visible_chunks = [
        t.strip()
        for t in soup.find_all(string=True)
        if t.parent and t.parent.name not in ("script", "style", "noscript", "svg", "template") and t.strip()
    ]
    visible_text = " ".join(visible_chunks)[:100000]
    phone_re = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)[\s.-]?|\d{2,4}[\s.-])\d{3,4}[\s.-]\d{3,4}\b")
    for m in phone_re.findall(visible_text):
        candidate = clean_candidate_phone(m)
        if candidate:
            return clean_phone_number(candidate, country_code=country_code) or candidate

    return None


def extract_phone_from_soup(soup: BeautifulSoup, country_code: str = "bd") -> Optional[str]:
    """Backward-compatible wrapper around extract_phone_from_html."""
    return extract_phone_from_html(soup, json_ld=None, country_code=country_code)


def detect_cms(html_text: str, headers: Optional[Dict[str, str]] = None) -> Optional[str]:
    """
    Detects content management systems and website builders from HTML signatures and HTTP headers.
    Covers WordPress (Elementor, Divi, WooCommerce), Shopify, Webflow, Framer, Next.js,
    Wix, Squarespace, GoDaddy Website Builder, Duda, Weebly, HubSpot, Joomla, and Drupal.
    """
    if headers:
        for k, v in headers.items():
            k_low = k.lower()
            v_low = str(v).lower()
            if k_low in ("x-powered-by", "x-generator", "server"):
                if "next.js" in v_low:
                    return "Next.js"
                if "webflow" in v_low:
                    return "Webflow"
                if "wp engine" in v_low or "wordpress" in v_low:
                    return "WordPress"
                if "shopify" in v_low:
                    return "Shopify"
                if "drupal" in v_low:
                    return "Drupal"

    if not html_text:
        return None

    lower = html_text.lower()

    # 1. WordPress & Page Builders
    is_wp = "wp-content" in lower or "wp-includes" in lower or "wp-json" in lower
    if is_wp:
        if "elementor" in lower or "elementor-kit" in lower:
            return "WordPress (Elementor)"
        elif "et_builder" in lower or "et_divi" in lower or "divi-style" in lower:
            return "WordPress (Divi)"
        elif "woocommerce" in lower or "wc-block" in lower:
            return "WordPress (WooCommerce)"
        return "WordPress"

    # Check Elementor standalone signature (sometimes without wp-content in minify)
    if "elementor-kit" in lower or "elementor-section" in lower:
        return "WordPress (Elementor)"

    # 2. Webflow
    if "data-wf-page" in lower or "data-wf-site" in lower or "assets.website-files.com" in lower or "webflow.com" in lower:
        return "Webflow"

    # 3. Framer
    if "data-framer-name" in lower or "__framer__" in lower or "framer.com" in lower:
        return "Framer"

    # 4. Next.js
    if "/_next" in lower or "__next" in lower or "next-head-count" in lower or "nextjs" in lower:
        return "Next.js"

    # 5. Shopify
    if "cdn.shopify.com" in lower or "shopify.com" in lower or "myshopify.com" in lower or "shopify-section" in lower:
        return "Shopify"

    # 6. Wix
    if "wix.com" in lower or "static.wixstatic.com" in lower or "_wix" in lower or "wix-warmup-data" in lower:
        return "Wix"

    # 7. Squarespace
    if "squarespace.com" in lower or "static1.squarespace.com" in lower or "sqs-slide" in lower:
        return "Squarespace"

    # 8. GoDaddy Website Builder
    if "websites.godaddy.com" in lower or "secureserver.net" in lower or "godaddy.com" in lower or "gd-button" in lower:
        return "GoDaddy Website Builder"

    # 9. Duda
    if "duda.co" in lower or "dudaone.com" in lower or "duda-website" in lower or "dm-website" in lower:
        return "Duda"

    # 10. Weebly
    if "weebly.com" in lower or "editmysite.com" in lower or "weebly-content" in lower:
        return "Weebly"

    # 11. HubSpot
    if "hs-scripts.com" in lower or "hubspot.com" in lower:
        return "HubSpot"

    # 12. Joomla & Drupal
    if "joomla" in lower or "option=com_content" in lower:
        return "Joomla"
    if "drupal.js" in lower or "sites/all/themes" in lower or "sites/default/files" in lower:
        return "Drupal"

    return None


def discover_target_subpages(soup: BeautifulSoup, base_url: str, max_subpages: int = 5) -> List[str]:
    """
    Discovers and ranks relevant internal subpages on the website homepage
    (Contact, Contact Us, About, About Us, Leadership, Team, Locations, etc.)
    """
    base_domain = extract_domain(base_url)
    normalized_base = base_url
    try:
        u = urlparse(base_url)
        normalized_base = f"{u.scheme}://{u.netloc}{u.path.rstrip('/') or '/'}"
    except Exception:
        pass

    scored_map: Dict[str, int] = {}

    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        label = " ".join((a.get_text() or "").split()).strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            continue
        try:
            resolved_str = urljoin(base_url, href).split("#")[0]
            resolved = urlparse(resolved_str)
            if resolved.scheme.lower() not in ("http", "https"):
                continue
            if base_domain and extract_domain(resolved_str) != base_domain:
                continue
            canonical = f"{resolved.scheme}://{resolved.netloc}{resolved.path.rstrip('/') or '/'}"
            if canonical == normalized_base:
                continue
            if SKIP_SUBPAGE_PATTERNS.search(resolved.path) or SKIP_SUBPAGE_PATHS.search(resolved.path):
                continue

            target_text = f"{re.sub(r'[-_/]+', ' ', resolved.path)} {label}".lower()
            best_score = 0
            for pattern, score in SUBPAGE_PRIORITIES:
                if pattern.search(target_text) and score > best_score:
                    best_score = score
            if best_score > 0:
                prev = scored_map.get(canonical, 0)
                if best_score > prev:
                    scored_map[canonical] = best_score
        except Exception:
            continue

    return [
        u for u, _ in sorted(scored_map.items(), key=lambda kv: kv[1], reverse=True)[:max_subpages]
    ]


def has_domain_email(emails: Set[str], website_url: str) -> bool:
    """Returns True if any extracted email matches the business website's domain."""
    site_domain = extract_domain(website_url)
    if not site_domain:
        return len(emails) > 0
    for em in emails:
        if "@" not in em:
            continue
        d = em.split("@", 1)[1].lower()
        if d == site_domain or d.endswith("." + site_domain):
            return True
    return False


def has_any_social(socials: SocialLinks) -> bool:
    """Returns True if at least one social link has been extracted."""
    return bool(socials.facebook or socials.instagram or socials.linkedin or socials.whatsapp)


def is_info_complete(
    lead: LeadItem,
    all_emails: Set[str],
    website_url: str,
    extract_emails: bool = True,
    extract_socials: bool = True,
) -> bool:
    """
    Returns True when all requested contact fields (domain email, phone, and social links)
    are satisfied so subpage crawling can stop early.
    """
    email_done = (not extract_emails) or has_domain_email(all_emails, website_url)
    phone_done = bool(lead.phone and str(lead.phone).strip())
    social_done = (not extract_socials) or has_any_social(lead.social_links)
    return email_done and phone_done and social_done


def discover_target_pages(soup: BeautifulSoup, base_url: str, max_pages: int = 3) -> List[str]:
    """
    Discovers candidate subpages to crawl when Homepage does not have an email:
    Prioritizes canonical /contact, /contact-us, /about plus internal links on the homepage.
    Returns up to max_pages URLs.
    """
    parsed_base = urlparse(base_url)
    base_domain = parsed_base.netloc.lower().replace("www.", "")
    base_normalized = f"{parsed_base.scheme}://{parsed_base.netloc}".rstrip("/")

    target_queue: List[str] = []
    seen: Set[str] = {base_normalized, f"{base_normalized}/"}

    # 1. Discover internal candidate subpages from actual HTML links on homepage first
    candidates: Dict[str, int] = {}
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:", "data:")):
            continue

        full_url = urljoin(base_url, href).split("#")[0].split("?")[0].rstrip("/")
        if full_url in seen:
            continue

        parsed_target = urlparse(full_url)
        target_domain = parsed_target.netloc.lower().replace("www.", "")

        if target_domain != base_domain and not target_domain.endswith("." + base_domain):
            continue

        if not parsed_target.path or parsed_target.path in ("/", ""):
            continue

        path_lower = parsed_target.path.lower()
        text_lower = a.get_text(strip=True).lower()
        combined = f"{path_lower} {text_lower}"

        best_score = 0
        for pattern, score in SUBPAGE_PATTERNS:
            if pattern.search(combined):
                if score > best_score:
                    best_score = score

        if best_score > 0:
            candidates[full_url] = max(candidates.get(full_url, 0), best_score)

    sorted_discovered = sorted(candidates.keys(), key=lambda u: candidates[u], reverse=True)
    for u in sorted_discovered:
        if u not in seen:
            seen.add(u)
            target_queue.append(u)

    # 2. Add canonical targets if not already discovered
    for path in CANONICAL_TARGETS:
        full = urljoin(base_normalized, path)
        norm = full.rstrip("/")
        if norm not in seen:
            seen.add(norm)
            target_queue.append(full)

    return target_queue[:max_pages]


_LEGACY_SSL_CTX = ssl.create_default_context()
_LEGACY_SSL_CTX.check_hostname = False
_LEGACY_SSL_CTX.verify_mode = ssl.CERT_NONE
_LEGACY_SSL_CTX.options |= getattr(ssl, "OP_LEGACY_SERVER_CONNECT", 0x4)


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """URLLib redirect handler that enforces SSRF guard and caps redirects at 4 hops."""

    def __init__(self, max_hops: int = 4):
        super().__init__()
        self.max_hops = max_hops
        self.hops = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if self.hops >= self.max_hops or not is_safe_public_url(newurl):
            raise urllib.error.HTTPError(newurl, code, "Blocked unsafe or excessive redirect", headers, fp)
        self.hops += 1
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _fetch_with_safe_redirects(
    url: str,
    timeout: float,
    proxy_kwargs: Dict[str, Any],
) -> Optional[Any]:
    """Performs curl_cffi GET with manual redirect following (up to 4 hops) and SSRF checks."""
    current_url = url
    if not is_safe_public_url(current_url):
        return None
    response = requests.get(
        current_url,
        impersonate=DEFAULT_IMPERSONATE,
        timeout=timeout,
        verify=False,
        allow_redirects=False,
        **proxy_kwargs,
    )
    hops = 0
    while 300 <= getattr(response, "status_code", 0) < 400 and hops < 4:
        location = response.headers.get("location") if getattr(response, "headers", None) else None
        if not location:
            break
        next_url = urljoin(current_url, location)
        if not is_safe_public_url(next_url):
            return None
        current_url = next_url
        hops += 1
        response = requests.get(
            current_url,
            impersonate=DEFAULT_IMPERSONATE,
            timeout=timeout,
            verify=False,
            allow_redirects=False,
            **proxy_kwargs,
        )
    return response


def _is_bot_challenge_html(html: str) -> bool:
    if not html or len(html) > 45000:
        return False
    low = html.lower()
    return any(
        sig in low
        for sig in (
            "<title>one moment, please...</title>",
            "<title>just a moment...</title>",
            "cf-browser-verification",
            "checking your browser before accessing",
            "enable javascript and cookies to continue",
        )
    )


def _normalize_headers(raw_headers: Any) -> Dict[str, str]:
    if not raw_headers:
        return {}
    out: Dict[str, str] = {}
    try:
        items = raw_headers.items() if hasattr(raw_headers, "items") else []
        for k, v in items:
            out[str(k).lower()] = str(v)
    except Exception:
        pass
    return out


def fetch_html_with_headers(url: str, timeout: float = 5.0) -> Tuple[Optional[str], Dict[str, str]]:
    """
    Fetches HTML content and response headers with curl_cffi using chrome124 TLS fingerprint.
    Enforces SSRF guard (is_safe_public_url) on initial URL and every redirect hop (up to 4).
    Falls back to Python urllib with legacy TLS renegotiation support when servers
    reset HTTP/2 streams (curl error 92/56).
    """
    if not url:
        return None, {}

    clean_url = clean_website_url(url) or url
    if not is_safe_public_url(clean_url):
        return None, {}

    # 1. Primary: curl_cffi with native chrome124 browser profile (no conflicting manual headers).
    proxy_manager = get_proxy_manager()
    attempts = 3 if proxy_manager.count else 1
    for attempt in range(attempts):
        endpoint, proxy_kwargs = proxy_manager.request_kwargs()
        try:
            response = _fetch_with_safe_redirects(clean_url, timeout=timeout, proxy_kwargs=proxy_kwargs)
            if response is None:
                return None, {}
        except Exception as exc:
            if endpoint:
                proxy_manager.mark_failed(endpoint, "network/timeout error")
                print(
                    f"[Proxy] Web fetch via {endpoint.label} failed on attempt {attempt + 1}/{attempts}: "
                    f"{redact_proxy_text(exc)}",
                    flush=True,
                )
            continue

        status = getattr(response, "status_code", None)
        if status == 200 and response.text:
            if _is_bot_challenge_html(response.text):
                continue
            proxy_manager.mark_success(endpoint)
            return response.text, _normalize_headers(getattr(response, "headers", None))
        if status in (429, 403, 503):
            if endpoint:
                proxy_manager.mark_failed(endpoint, f"HTTP {status}")
                print(
                    f"[Proxy] Web fetch HTTP {status} via {endpoint.label}; rotating on next attempt.",
                    flush=True,
                )
            continue
        break

    # Direct curl_cffi attempt if proxies hit bot-challenge or failed
    if proxy_manager.count:
        try:
            direct_resp = _fetch_with_safe_redirects(clean_url, timeout=timeout, proxy_kwargs={})
            if direct_resp is not None and getattr(direct_resp, "status_code", None) == 200 and direct_resp.text:
                if not _is_bot_challenge_html(direct_resp.text):
                    return direct_resp.text, _normalize_headers(getattr(direct_resp, "headers", None))
        except Exception:
            pass

    # 2. Secondary fallback: Python urllib with legacy server connect & Chrome UA
    try:
        opener = urllib.request.build_opener(
            _SafeRedirectHandler(max_hops=4),
            urllib.request.HTTPSHandler(context=_LEGACY_SSL_CTX),
        )
        req = urllib.request.Request(
            clean_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )
        with opener.open(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            if resp.status == 200 and text:
                return text, _normalize_headers(resp.headers)
    except Exception:
        pass

    # 3. Simple UA fallback
    try:
        opener = urllib.request.build_opener(
            _SafeRedirectHandler(max_hops=4),
            urllib.request.HTTPSHandler(context=_LEGACY_SSL_CTX),
        )
        req = urllib.request.Request(clean_url, headers={"User-Agent": "Mozilla/5.0"})
        with opener.open(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            if resp.status == 200 and text:
                return text, _normalize_headers(resp.headers)
    except Exception:
        pass

    # 4. HTTP scheme fallback if HTTPS had TLS error
    if clean_url.startswith("https://"):
        http_url = clean_url.replace("https://", "http://", 1)
        if is_safe_public_url(http_url):
            fallback_endpoint, fallback_proxy_kwargs = proxy_manager.request_kwargs()
            try:
                response = _fetch_with_safe_redirects(http_url, timeout=2.0, proxy_kwargs=fallback_proxy_kwargs)
                if response is not None and response.status_code == 200 and response.text:
                    proxy_manager.mark_success(fallback_endpoint)
                    return response.text, _normalize_headers(getattr(response, "headers", None))
                if response is not None and response.status_code in (429, 403) and fallback_endpoint:
                    proxy_manager.mark_failed(fallback_endpoint, f"HTTP {response.status_code}")
            except Exception as exc:
                if fallback_endpoint:
                    proxy_manager.mark_failed(fallback_endpoint, "network/timeout error")
                    print(f"[Proxy] HTTP fallback via {fallback_endpoint.label} failed: {redact_proxy_text(exc)}", flush=True)

    return None, {}


def _default_fetch_html(url: str, timeout: float = 5.0) -> Optional[str]:
    html_text, _ = fetch_html_with_headers(url, timeout=timeout)
    return html_text


fetch_html = _default_fetch_html


def enrich_single_lead(
    lead: LeadItem,
    country_code: str = "bd",
    extract_email_opt: bool = True,
    extract_social_opt: bool = True,
    detect_cms_opt: bool = True,
    audit_seo_opt: bool = False,
    seo_run_pagespeed: bool = False,
    seo_run_open_pagerank: bool = False,
    max_pages: int = 1,
    default_target_city: Optional[str] = None,
    stop_event: Optional[Any] = None,
    website_intel_hook: Optional[Callable[[LeadItem, Optional[str], Dict[str, str]], str]] = None,
    intel_outcomes_out: Optional[Dict[str, str]] = None,
    intel_outcomes_lock: Optional[threading.Lock] = None,
) -> LeadItem:
    """
    High-Speed website deep-scraper for a single business:
    1. Fetches Homepage ('/') with 2.5s timeout.
    2. Extracts CMS, socials, phone, and emails.
    3. In-Flight Local SEO Audit: If audit_seo_opt is True, runs 11 SEO checks on the cached homepage HTML.
    4. EARLY STOPPING: If Homepage contains a verified domain email, subpage crawling is skipped.
    5. If no email on Homepage, checks AT MOST 1 contact page with 1.8s timeout.
    6. Saves strictly ONE single highest-ranking authentic email.
    7. Respects stop_event at every step for instantaneous cancellation.
    """
    if stop_event and stop_event.is_set():
        return lead

    if lead.website_status != "Has Own Website" or not lead.website_url:
        return lead

    clean_url = clean_website_url(lead.website_url) or lead.website_url
    lead.website_url = clean_url

    def _record_intel_outcome(val: str) -> None:
        if intel_outcomes_out is None:
            return
        if intel_outcomes_lock is not None:
            with intel_outcomes_lock:
                intel_outcomes_out[lead.place_id] = val
        else:
            intel_outcomes_out[lead.place_id] = val

    # Directory / Aggregator / Franchise subpage detection
    if is_directory_or_franchise_subpage(clean_url, business_name=lead.name):
        logger.info("Lead '%s' (%s) detected as Directory / Franchise Subpage. Discarding corporate data.", lead.name, clean_url)
        lead.website_status = "Directory / Franchise Subpage"
        lead.emails = []
        lead.social_links = SocialLinks()
        if website_intel_hook is not None:
            _record_intel_outcome("discarded")
        return lead

    if stop_event and stop_event.is_set():
        return lead

    try:
        # 1. Fetch Homepage ONCE (3.5s max) returning both HTML and headers
        start_time = time.perf_counter()
        if fetch_html is not _default_fetch_html:
            html_home = fetch_html(clean_url, timeout=3.5)
            headers_home: Dict[str, str] = {}
        else:
            html_home, headers_home = fetch_html_with_headers(clean_url, timeout=3.5)
        elapsed_seconds = round(time.perf_counter() - start_time, 2)

        if stop_event and stop_event.is_set():
            return lead

        if not html_home:
            lead.website_status = "Dead / Unreachable Website"
            if website_intel_hook is not None:
                try:
                    outcome = website_intel_hook(lead, None, {})
                    _record_intel_outcome(outcome)
                except Exception as intel_err:
                    logger.warning("Website intel hook failed on unreachable %s: %s", clean_url, intel_err)
                    _record_intel_outcome("discarded")
            if audit_seo_opt and not (stop_event and stop_event.is_set()):
                try:
                    from backend.seo_audit.models import AuditInput
                    from backend.seo_audit.auditor import audit_single_business
                    audit_in = AuditInput(
                        url=clean_url,
                        business_name=lead.name,
                        category=lead.category,
                        city=lead.neighborhood or default_target_city,
                        target_city=default_target_city,
                        phone=lead.phone,
                        address=lead.address,
                        rating=lead.rating,
                        reviews_count=lead.reviews_count,
                        place_id=lead.place_id,
                        run_pagespeed=seo_run_pagespeed,
                        run_open_pagerank=seo_run_open_pagerank,
                    )
                    seo_rep = audit_single_business(
                        audit_in,
                        cached_html="",
                        elapsed_seconds=elapsed_seconds,
                        run_pagespeed=seo_run_pagespeed,
                        run_open_pagerank=seo_run_open_pagerank,
                    )
                    lead.seo_report = seo_rep.model_dump(mode="json")
                except Exception as seo_err:
                    logger.warning("In-flight SEO audit failed on unreachable %s: %s", clean_url, seo_err)
            return lead

        soup_home = BeautifulSoup(html_home, "lxml")
        home_jsonld = extract_jsonld_objects(soup_home)

        if stop_event and stop_event.is_set():
            return lead

        # Extract CMS from homepage
        if detect_cms_opt and not lead.cms_tech:
            lead.cms_tech = detect_cms(html_home, headers=headers_home)

        # Extract Socials from homepage
        if extract_social_opt:
            lead.social_links = extract_socials(soup_home, lead.social_links)

        # Extract Phone from website if missing from Google Maps
        if not lead.phone:
            lead.phone = extract_phone_from_html(soup_home, home_jsonld, country_code=country_code)

        # Extract Address from JSON-LD if missing
        if not lead.address:
            lead.address = extract_address_from_jsonld(home_jsonld)

        # Extract Emails from homepage
        all_emails: Set[str] = set()
        if extract_email_opt:
            all_emails.update(extract_emails_from_page(soup_home, html_home))

        # 2. Website Intelligence evaluation FIRST (reuses already-fetched html_home + headers_home)
        # Running Website Intel before SEO Audit avoids wasting deep crawls on discarded leads.
        intel_outcome: Optional[str] = None
        if website_intel_hook is not None and not (stop_event and stop_event.is_set()):
            try:
                intel_outcome = website_intel_hook(lead, html_home, headers_home)
                _record_intel_outcome(intel_outcome)
            except Exception as intel_err:
                logger.warning("Website intel hook failed for %s: %s", clean_url, intel_err)
                intel_outcome = "discarded"
                _record_intel_outcome("discarded")

        # 3. In-Flight Open-SEO Audit (tiered 6-page / 6s bulk crawl; skipped on discarded leads)
        if audit_seo_opt and intel_outcome != "discarded" and not (stop_event and stop_event.is_set()):
            try:
                from backend.seo_audit.models import AuditInput
                from backend.seo_audit.auditor import audit_single_business
                audit_in = AuditInput(
                    url=clean_url,
                    business_name=lead.name,
                    category=lead.category,
                    city=lead.neighborhood or default_target_city,
                    target_city=default_target_city,
                    phone=lead.phone,
                    address=lead.address,
                    rating=lead.rating,
                    reviews_count=lead.reviews_count,
                    place_id=lead.place_id,
                    run_pagespeed=seo_run_pagespeed,
                    run_open_pagerank=seo_run_open_pagerank,
                    max_pages=6,
                )
                hp_signals = (lead.website_intel or {}).get("signals") if isinstance(lead.website_intel, dict) else None
                seo_rep = audit_single_business(
                    audit_in,
                    cached_html=html_home,
                    cached_headers=headers_home,
                    homepage_signals=hp_signals,
                    elapsed_seconds=elapsed_seconds,
                    run_pagespeed=seo_run_pagespeed,
                    run_open_pagerank=seo_run_open_pagerank,
                    max_pages=6,
                    crawl_budget_sec=6.0,
                    stop_event=stop_event,
                    deep_crawl=(fetch_html is _default_fetch_html),
                )
                lead.seo_report = seo_rep.model_dump(mode="json")
            except Exception as seo_err:
                logger.warning("In-flight SEO audit failed for %s: %s", clean_url, seo_err)

        # 2. Smart Early Stop: Crawl up to 5 prioritized subpages until all requested info is complete
        max_sub = max(max_pages or 5, 5) if max_pages != 0 else 0
        if (
            max_sub > 0
            and not is_info_complete(
                lead,
                all_emails,
                clean_url,
                extract_emails=extract_email_opt,
                extract_socials=extract_social_opt,
            )
            and not (stop_event and stop_event.is_set())
        ):
            subpage_urls = discover_target_subpages(soup_home, clean_url, max_subpages=max_sub)
            for contact_url in subpage_urls:
                if stop_event and stop_event.is_set():
                    break
                if is_info_complete(
                    lead,
                    all_emails,
                    clean_url,
                    extract_emails=extract_email_opt,
                    extract_socials=extract_social_opt,
                ):
                    break

                html_sub = fetch_html(contact_url, timeout=2.5)
                if not html_sub or (stop_event and stop_event.is_set()):
                    continue

                soup_sub = BeautifulSoup(html_sub, "lxml")
                sub_jsonld = extract_jsonld_objects(soup_sub)
                if extract_email_opt:
                    all_emails.update(extract_emails_from_page(soup_sub, html_sub))
                if extract_social_opt:
                    lead.social_links = extract_socials(soup_sub, lead.social_links)
                if not lead.phone:
                    lead.phone = extract_phone_from_html(soup_sub, sub_jsonld, country_code=country_code)
                if not lead.address:
                    lead.address = extract_address_from_jsonld(sub_jsonld)
                if detect_cms_opt and not lead.cms_tech:
                    lead.cms_tech = detect_cms(html_sub)
                try:
                    soup_sub.decompose()
                except Exception:
                    pass
                soup_sub = None

        # 3. Select strictly ONE single best email (no junk, no placeholders, no agency footers)
        if extract_email_opt and not (stop_event and stop_event.is_set()):
            lead.emails = select_best_single_email(all_emails, clean_url, business_name=lead.name)
            if lead.emails:
                primary_email = lead.emails[0]
                lead.email_type = classify_email_type(primary_email, clean_url)
                lead.email_verification_status = verify_email_mx(primary_email)

        # Explicitly free lxml C-tree memory
        try:
            if 'soup_sub' in locals() and soup_sub:
                soup_sub.decompose()
            if 'soup_home' in locals() and soup_home:
                soup_home.decompose()
        except Exception:
            pass

    except Exception:
        pass

    return lead


def enrich_leads_concurrently(
    leads: List[LeadItem],
    country_code: str = "bd",
    max_workers: int = MAX_ENRICHMENT_WORKERS,
    extract_email_opt: bool = True,
    extract_social_opt: bool = True,
    detect_cms_opt: bool = True,
    audit_seo_opt: bool = False,
    seo_run_pagespeed: bool = False,
    seo_run_open_pagerank: bool = False,
    max_pages_per_site: int = 2,
    stop_event: Optional[Any] = None,
    on_lead_completed: Optional[Callable[[LeadItem], None]] = None,
    default_target_city: Optional[str] = None,
    website_intel_hook: Optional[Callable[[LeadItem, Optional[str], Dict[str, str]], str]] = None,
) -> List[LeadItem]:
    """
    Enriches multiple leads in parallel using ThreadPoolExecutor.
    Bounded concurrency (MAX_ENRICHMENT_WORKERS) ensures memory stability on Render containers.
    Supports real-time per-lead callback (on_lead_completed) as each individual site finishes.
    Supports in-flight Local SEO audit using cached homepage HTML.
    Supports graceful cancellation via stop_event.
    """
    leads_to_enrich = [l for l in leads if l.website_status == "Has Own Website" and l.website_url]
    if not leads_to_enrich:
        if on_lead_completed:
            for l in leads:
                if stop_event and stop_event.is_set():
                    break
                on_lead_completed(l)
        return leads

    lead_map = {l.place_id: l for l in leads}
    intel_outcomes: Dict[str, str] = {}
    intel_outcomes_lock = threading.Lock()

    bounded_workers = min(max_workers or MAX_ENRICHMENT_WORKERS, MAX_ENRICHMENT_WORKERS)
    executor = ThreadPoolExecutor(max_workers=bounded_workers)
    try:
        future_to_pid = {}
        for lead in leads_to_enrich:
            if stop_event and stop_event.is_set():
                break
            future = executor.submit(
                enrich_single_lead,
                lead=lead,
                country_code=country_code,
                extract_email_opt=extract_email_opt,
                extract_social_opt=extract_social_opt,
                detect_cms_opt=detect_cms_opt,
                audit_seo_opt=audit_seo_opt,
                seo_run_pagespeed=seo_run_pagespeed,
                seo_run_open_pagerank=seo_run_open_pagerank,
                max_pages=max_pages_per_site,
                default_target_city=default_target_city,
                stop_event=stop_event,
                website_intel_hook=website_intel_hook,
                intel_outcomes_out=intel_outcomes,
                intel_outcomes_lock=intel_outcomes_lock,
            )
            future_to_pid[future] = lead.place_id

        pending = set(future_to_pid.keys())
        while pending:
            if stop_event and stop_event.is_set():
                for f in pending:
                    f.cancel()
                break
            done, pending = wait(pending, timeout=0.4, return_when=FIRST_COMPLETED)
            for future in done:
                if stop_event and stop_event.is_set():
                    for f in pending:
                        f.cancel()
                    pending = set()
                    break
                pid = future_to_pid[future]
                try:
                    enriched_lead = future.result()
                    lead_map[pid] = enriched_lead
                    if on_lead_completed:
                        with intel_outcomes_lock:
                            outcome = intel_outcomes.get(pid)
                        if website_intel_hook is not None:
                            if outcome in ("matched", "bonus"):
                                on_lead_completed(enriched_lead)
                        elif outcome not in ("discarded", "queued_layer3"):
                            on_lead_completed(enriched_lead)
                except Exception as e:
                    print(f"[Warning] Error enriching lead {pid}: {e}")
                    if on_lead_completed and pid in lead_map and website_intel_hook is None:
                        on_lead_completed(lead_map[pid])
    finally:
        if stop_event and stop_event.is_set():
            # Instant non-blocking shutdown without waiting for running HTTP threads
            try:
                executor.shutdown(wait=False, cancel_futures=True)
            except TypeError:
                executor.shutdown(wait=False)
        else:
            executor.shutdown(wait=True)

    return [lead_map[l.place_id] for l in leads]
