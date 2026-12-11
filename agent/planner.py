"""
AI Planner Module for Autonomous Google Maps Lead Generation Agent.
Converts natural language user requests into a strict JSON ActionPlan.
"""

import os
import json
import re
import math
import time
import threading
import asyncio
import datetime
import urllib.request
import urllib.parse
from typing import Optional, List, Dict, Any, Tuple

_PLANNER_KEY_COOLDOWN: Dict[str, float] = {}
_PLANNER_COOLDOWN_LOCK = threading.Lock()


def _is_key_cooling_down(key: str) -> bool:
    with _PLANNER_COOLDOWN_LOCK:
        return time.time() < _PLANNER_KEY_COOLDOWN.get(key, 0.0)


def _mark_key_cooldown(key: str, error_msg: str) -> None:
    low = (error_msg or "").lower()
    if "tokens per day" in low or "tpd" in low:
        secs = 600.0
    elif "429" in low or "rate_limit" in low or "resource_exhausted" in low or "quota" in low:
        secs = 45.0
    else:
        return
    with _PLANNER_COOLDOWN_LOCK:
        _PLANNER_KEY_COOLDOWN[key] = time.time() + secs

from config import (
    CLOUDFLARE_ACCOUNT_ID,
    CLOUDFLARE_API_TOKEN,
    CLOUDFLARE_MODEL,
    COHERE_API_KEY,
    COHERE_MODEL,
    GEMINI_API_KEY,
    GEMINI_API_KEYS,
    GROQ_API_KEY,
    GROQ_API_KEYS,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
    DEFAULT_LLM_PROVIDER,
    GEMINI_MODEL,
    GROQ_MODEL,
    PLANS_DIR,
)
from agent.schemas import ActionPlan, SubLocation, FilterConfig, EnrichmentConfig, WebsiteIntelligencePlan
from agent.website_intel.schemas import SUPPORTED_SIGNALS, SUPPORTED_SIGNAL_SET

PLANNER_SYSTEM_PROMPT = """You are an expert B2B Lead Generation Strategist and Geographic Data Planner.
Your job is to convert a user's natural language lead request into a strict JSON execution plan.

RULES:
1. KEYWORDS (STRICT FIDELITY - PRESERVE EXACT REQUESTED CATEGORY):
   - Extract ONLY the exact business category or keyword explicitly requested by the user.
   - If the user specifies ONE category (e.g. "Wealth Management Firms in Little Rock", "Dentists in Miami", "Plumbers in Chicago"), return an array with ONLY THAT 1 EXACT KEYWORD: e.g. ["Wealth Management"] or ["Wealth Management Firms"].
   - CRITICAL: DO NOT invent, generate, or add other related/variant categories (do NOT add "Financial Planner", "Investment Advisor", etc.) because searching for different categories dilutes lead qualification!
   - NEVER return overly generic single words like ["Shop"], ["Shops"], ["Store"], ["Online Store"], or ["Agency"] when the user specifies a product or service! Always map them to the specific Google Maps business category (e.g. "shops that sell avocado fruit" -> ["Greengrocer"], "shops selling jamdani sarees" -> ["Saree Shop"], "online stores selling vintage furniture" -> ["Vintage Furniture Store"], "shops selling coffee beans" -> ["Coffee Roasters"], "shops selling skincare" -> ["Cosmetics Store"], "UK visa processing agencies" -> ["Visa Consultant"]).
   - ONLY return multiple keywords if the user EXPLICITLY requested multiple different categories in their prompt (e.g., "cafes and restaurants in Dhaka" -> ["Restaurant", "Cafe"]). Otherwise, always return EXACTLY 1 keyword matching the user's intent.
2. GEO-SPLITTING & SUB-LOCATIONS (CRITICAL - MUST NEVER BE EMPTY):
   - "sub_locations" MUST NEVER BE EMPTY! Return at least 5 to 20 sub-locations with valid center Latitude (`lat`), Longitude (`lon`), and `radius` in meters (usually 2500 to 4000).
   - If the user specifies a city or neighborhood (e.g. "Dhaka", "Banani", "London", "New York", "Mumbai"), break it down into smaller neighborhoods/sub-areas.
   - If the user specifies a country or nationality (e.g. "India", "Indian", "USA", "American", "Canada", "UK", "Bangladesh") without a specific city, generate sub-locations covering major metropolitan commercial hubs across that country.
   - If the user specifies NO location at all, infer the country from the query context or default to Bangladesh (Dhaka: Dhanmondi, Gulshan, Banani, Uttara, Mirpur, etc.).
   - UNDER NO CIRCUMSTANCES should "sub_locations" be an empty array `[]`!
3. TARGET LEADS (CRITICAL):
   - If the user specifies an exact quantity of leads in natural language (e.g., "50 ta lead", "50টি রেস্টুরেন্ট", "10,000 restaurants", "10k leads", "500000 companies"), extract this integer into "target_leads" (e.g. 10000 or 500000).
   - If no specific number is mentioned, set "target_leads": null.
4. WEBSITE FILTER:
   - Set "website_requirement": "no_website" if the user wants leads without websites (or businesses that only have Facebook/Instagram pages).
   - Set "website_requirement": "has_real_website" if the user explicitly asks for businesses with real websites.
   - Set "website_requirement": "any" if the user wants all leads regardless of website status.
5. PROMPT-DRIVEN WEBSITE ENRICHMENT, LOCAL SEO AUDIT & WEBSITE INTELLIGENCE:
   - Everything is 100% prompt-driven (there are NO manual UI toggles).
   - Google Maps ONLY provides: business name, category, address, phone, rating, reviews count, and whether a website exists.
   - Set "enrichment.enabled": false and "website_intelligence.enabled": false ONLY when the user purely wants basic Google Maps listings (e.g. "Plumbers in Dallas", "50 dentists in Manchester", or "no_website" leads).
   - If the user asks for ANYTHING that cannot be verified from Google Maps alone — EVEN WITHOUT saying the word "website" — you MUST enable FULL website enrichment ("enabled": true, "extract_emails": true, "extract_socials": true, "detect_cms": true). This includes:
     * Any contact/social/tech request (emails, social media links like Facebook/Instagram/LinkedIn/WhatsApp, CMS/Shopify/WordPress).
     * Any hiring/recruiting intent (e.g. "who are looking for software engineers", "hiring nurses", "job openings") -> set "website_intelligence.enabled": true, "signals_required": {"has_careers": true}, "niche_labels": ["<role> hiring"].
     * Any custom product, service, or website feature condition (e.g. "selling avocados", "online food delivery", "no table booking", "selling brass fittings", "has live chat") -> set "website_intelligence.enabled": true with matching "signals_required" and/or "niche_labels".
     * Any SEO, website audit, weaknesses, weak/outdated/bad website, or speed request -> set "audit_seo": true. For "weak website" / "bad website" / "poor website", set "filters.max_seo_score": 55 and "filters.website_requirement": "has_real_website" — do NOT put "weak website" in niche_labels and do NOT chain multiple False signals in signals_required. (Keep "seo_run_pagespeed": false and "seo_run_open_pagerank": false on bulk scrapes.)
   - Set "filters.must_have_email": true ONLY if the user specifically asks for leads with email / verified email / only email leads. NEVER put "has_email": true in "website_intelligence.signals_required" (emails are extracted across contact pages by the enricher, not homepage-only signals).
   - When "website_intelligence.enabled" is true:
     - "signals_required": map ONLY from these allowed boolean keys: has_cart, has_checkout, has_online_order, has_delivery_partner, has_pricing_page, has_booking, has_contact_form, has_quote_form, has_live_chat, has_newsletter, has_phone, has_social_links, has_ssl, has_privacy_policy, has_ga4, has_gtm, has_meta_pixel, has_google_ads, has_tiktok_pixel, has_schema_org, has_blog, has_careers, has_reviews_widget, has_recent_copyright.
     - NEVER invent unrequested signals (like has_contact_form/has_phone/has_email) and NEVER AND together redundant e-commerce/delivery signals (do NOT require has_online_order + has_delivery_partner together, and do NOT require has_cart + has_checkout + has_online_order together — for "sells <product> online", leave signals_required: {} and verify via niche_labels + target_paths).
     - "niche_labels": concise product/service/hiring labels to verify on websites (e.g. ["avocados"], ["software engineer hiring"]). Leave [] if purely signal-based.
     - "target_paths": list of 3-8 URL path or ATS/store domain keywords where the proof lives on a website (e.g. for hiring: ["careers", "jobs", "hiring", "join-us", "greenhouse.io", "lever.co", "workable.com", "ashbyhq.com"]; for products/food/medicine: ["shop", "products", "store", "menu", "catalog"]; for pricing: ["pricing", "plans"]).
     - "proof_criteria": 1 concise sentence stating what concrete evidence MUST appear on the website/target page to qualify.
     - "reject_if": 1 concise sentence stating the main false-positive trap to REJECT (e.g. for hiring: "Reject outsourcing/staffing agencies that only provide engineers as a service, or careers pages with no active matching job opening"). Leave "" if there is no semantic trap.
     - "verifiable_on_website": set false ONLY if the user asks for private off-website data that cannot be verified on public websites (e.g. private revenue, owner age, personal credit score). Otherwise true.
     - "is_complex_logic": true ONLY if the condition uses compound OR / exception / multi-clause logic that simple AND signals + labels cannot express.
     - "raw_condition": concise natural-language summary of what to verify on each website.
6. RATING & REVIEWS FILTERS:
   - "min_rating": float (default 0.0). If user says e.g. "rating 3.5 to 3.99" or "above 4 star", min_rating = 3.5 (or 4.0).
   - "max_rating": float or null. For STRICT bounds ("rating below 4", "under 4", "less than 4"), set max_rating = 3.99 (subtract 0.01 so 4.0 is excluded). For inclusive bounds ("up to 4.0", "max 4.0"), set 4.0. Otherwise null.
   - "min_reviews": integer (default 0). If user says e.g. "review 5-30" or "at least 10 reviews", min_reviews = 5 (or 10).
   - "max_reviews": integer or null. If user specifies an upper review bound (e.g. "review 5-30", "under 50 reviews"), max_reviews = 30 (or 50). Otherwise null.
7. COUNTRY & LANGUAGE:
   - Infer the country code (e.g., "bd" for Bangladesh, "us" for USA, "gb" for UK) from the requested location.
   - Default language is "en".
8. PAGINATION & SPEED:
   - Set "max_pages_per_search": 6 (fetching all 6 pagination offsets for up to 120 leads per zone) to maximize yield per location.
9. OUTPUT: Respond ONLY with valid JSON matching the exact schema. No markdown fences or extra conversational text.

Output JSON Schema:
{
  "user_prompt": string,
  "keywords": [string, ...],
  "country_code": string,
  "language": string,
  "target_leads": integer | null,
  "sub_locations": [
    {
      "area_name": string,
      "lat": float,
      "lon": float,
      "radius": float
    }
  ],
  "filters": {
    "website_requirement": "no_website" | "has_real_website" | "any",
    "must_have_phone": boolean,
    "must_have_email": boolean,
    "min_rating": float,
    "max_rating": float | null,
    "min_reviews": integer,
    "max_reviews": integer | null,
    "max_seo_score": integer | null,
    "max_pages_per_search": integer
  },
  "enrichment": {
    "enabled": boolean,
    "extract_emails": boolean,
    "extract_socials": boolean,
    "detect_cms": boolean,
    "audit_seo": boolean,
    "seo_run_pagespeed": boolean,
    "seo_run_open_pagerank": boolean
  },
  "website_intelligence": {
    "enabled": boolean,
    "signals_required": { "signal_key": boolean },
    "niche_labels": [string, ...],
    "target_paths": [string, ...],
    "proof_criteria": string,
    "reject_if": string,
    "verifiable_on_website": boolean,
    "is_complex_logic": boolean,
    "raw_condition": string
  }
}
"""


def clean_json_response(raw_text: str) -> str:
    """Removes markdown code fences and extraneous text from LLM response."""
    text = raw_text.strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    if match:
        return match.group(1).strip()
    return text


def plan_with_gemini(user_prompt: str, api_key: str) -> ActionPlan:
    """Generates execution plan using Google GenAI SDK."""
    from google import genai

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=user_prompt,
        config=dict(
            system_instruction=PLANNER_SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_schema=ActionPlan,
            temperature=0.2,
        ),
    )
    raw_text = response.text or ""
    data = json.loads(clean_json_response(raw_text))
    return ActionPlan.model_validate(data)


def plan_with_groq(user_prompt: str, api_key: str) -> ActionPlan:
    """Generates execution plan using Groq SDK."""
    from groq import Groq

    client = Groq(api_key=api_key)
    chat_completion = client.chat.completions.create(
        model=GROQ_MODEL,
        messages=[
            {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.2,
        response_format={"type": "json_object"},
    )
    raw_text = chat_completion.choices[0].message.content or ""
    data = json.loads(clean_json_response(raw_text))
    return ActionPlan.model_validate(data)


def _parse_target_leads_num(raw_str: str) -> Optional[int]:
    """Helper to parse numeric strings, handling commas, underscores, and 'k'/'m' suffixes."""
    if not raw_str:
        return None
    clean = raw_str.lower().replace(",", "").replace("_", "").strip()
    if clean.endswith("k"):
        try:
            val = float(clean[:-1]) * 1000
            return int(val)
        except ValueError:
            return None
    elif clean.endswith("m"):
        try:
            val = float(clean[:-1]) * 1000000
            return int(val)
        except ValueError:
            return None
    try:
        val = int(clean)
        return val
    except ValueError:
        return None


def normalize_bengali_digits(text: str) -> str:
    """Normalizes Bengali numerals (০-৯) to ASCII digits (0-9)."""
    if not text:
        return ""
    bengali_digits = "০১২৩৪৫৬৭৮৯"
    out = text
    for i, b_char in enumerate(bengali_digits):
        out = out.replace(b_char, str(i))
    return out


def strip_filter_phrases(text: str) -> str:
    """
    Strips rating, review, lead count, website, and contact filter modifiers
    from a natural language prompt so only clean business category + location remain.
    """
    out = normalize_bengali_digits(text)
    out = re.sub(r"\b(?:with\s+)?(?:a\s+)?rating\s+(?:between\s+)?\d(?:\.\d+)?\s*(?:to|and|-)\s*\d(?:\.\d+)?(?:\s*stars?)?\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:between\s+)?\d(?:\.\d+)?\s*(?:to|-)\s*\d(?:\.\d+)?\s*(?:stars?|rating)\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:below|under|less\s+than|lower\s+than|max(?:imum)?|up\s+to|<=|<)\s*\d(?:\.\d+)?\s*(?:stars?|rating)\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:above|over|more\s+than|higher\s+than|min(?:imum)?|at\s+least|>=|>)\s*\d(?:\.\d+)?\s*(?:stars?|rating)\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:rating\s+(?:below|under|less\s+than|above|over|min|max|<=|>=|<|>)\s*\d(?:\.\d+)?)\b", " ", out, flags=re.I)
    out = re.sub(r"\b\d(?:\.\d+)?\+?\s*(?:stars?)\s*(?:or\s*(?:less|lower|below|more|higher)|and\s*(?:below|under|up|above))?\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:very\s+)?(?:low|poor|poorly|bad|weak|worst|negative|struggling|terrible|subpar|high|top|best|great|excellent|highest)[\s-]+(?:rated|ratings?|stars?|score)\b", " ", out, flags=re.I)
    out = re.sub(r"কম\s*রেটিং|ভালো\s*রেটিং", " ", out)
    out = re.sub(r"\breviews?\s*(?:between\s*)?\d+\s*(?:to|and|-)\s*\d+\b", " ", out, flags=re.I)
    out = re.sub(r"\b\d+\s*(?:to|-)\s*\d+\s*reviews?\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:under|below|less\s+than|fewer\s+than|max(?:imum)?|up\s+to|at\s+least|min(?:imum)?|over|above|more\s+than|<=|>=|<|>)\s*\d+\s*reviews?\b", " ", out, flags=re.I)
    out = re.sub(r"\b\d+\+\s*reviews?\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:low|few|little|minimal|less|high|many)\s+reviews?\b", " ", out, flags=re.I)
    out = re.sub(r"\b\d[\d,._]*[km]?\s*(?:leads?|results?|ta|ti|টি|টা)\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:without|with|no|must\s+have|has|have|only\s+with)\s+(?:an?\s+|their\s+own\s+)?(?:real\s+)?websites?\b", " ", out, flags=re.I)
    out = re.sub(r"\bwebsite\s+chara\b|ওয়েবসাইট\s*(?:নেই|ছাড়া)", " ", out, flags=re.I)
    out = re.sub(r"\b(?:with|must\s+have|has|have|only\s+with)\s+(?:an?\s+|verified\s+)?emails?(?:\s+address(?:es)?)?\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:with|must\s+have|has|have|only\s+with)\s+(?:a\s+)?phones?(?:\s+numbers?)?\b", " ", out, flags=re.I)
    out = re.sub(r"\b(?:with|and|plus)?\s*(?:basic\s+)?(?:local\s+)?seo\s*audits?(?:\s+and\s+(?:pagespeed|pagerank))?\b", " ", out, flags=re.I)
    out = re.sub(
        r"\b(?:analy[sz]e\s+(?:their\s+)?websites?|identify\s+weaknesses?(?:\s+or\s+missing\s+features?)?|missing\s+features?|check\s+for\s+seo\s+issues?|full\s+seo\s+report)\b(?:\s+and\s+(?:identify\s+weaknesses?|missing\s+features?|check\s+for\s+seo\s+issues?))*",
        " ",
        out,
        flags=re.I,
    )
    out = re.sub(
        r"\b(?:selling|that\s+sell|who\s+sell|offering|specializing\s+in|specialising\s+in|providing|supplying)\s+[^,.]+?(?=\s+\b(?:in|at|near|around|within)\b|[,.;]|$)",
        " ",
        out,
        flags=re.I,
    )
    out = re.sub(
        r"\b(?:with|without|having|that\s+have|who\s+have)\s+(?:online\s+(?:food\s+)?delivery|online\s+order(?:ing)?|table\s+booking|online\s+booking|appointment\s+booking|shopping\s+cart|live\s+chat|contact\s+form|quote\s+form|meta\s+pixel|facebook\s+pixel|google\s+analytics|ga4|gtm|pricing\s+page|blog)[^,.]*?(?=\s+\b(?:in|at|near|around|within)\b|[,.;]|$)",
        " ",
        out,
        flags=re.I,
    )
    out = re.sub(
        r"\b(?:(?:who|that)\s+are\s+looking\s+for|looking\s+to\s+hire|currently\s+hiring|actively\s+hiring|\bhiring|\brecruiting)\s+[^,.]+?(?=\s+\b(?:in|at|near|around|within)\b|[,.;]|$)",
        " ",
        out,
        flags=re.I,
    )
    return re.sub(r"\s+", " ", out).strip()


_INTEL_SIGNAL_PATTERNS: List[Tuple[str, str]] = [
    ("has_online_order", r"(?:online\s+(?:food\s+)?delivery|food\s+delivery|online\s+order(?:ing)?|order\s+online|takeaway\s+order(?:ing)?|অনলাইন\s*(?:ফুড\s*)?(?:ডেলিভারি|অর্ডার))"),
    ("has_delivery_partner", r"(?:deliveroo|ubereats|uber\s+eats|doordash|just\s*eat|grubhub|foodpanda)"),
    ("has_booking", r"(?:table\s+booking|online\s+booking|table\s+reservation|appointment\s+booking|book\s+online|calendly|opentable|অনলাইন\s*বুকিং|টেবিল\s*বুকিং)"),
    ("has_cart", r"(?:shopping\s+cart|add\s+to\s+cart|e-?commerce\s+cart|online\s+store\s+cart|কার্ট)"),
    ("has_checkout", r"(?:online\s+checkout|checkout\s+page|চেকআউট)"),
    ("has_pricing_page", r"(?:pricing\s+page|transparent\s+pricing)"),
    ("has_contact_form", r"(?:contact\s+form|কন্টাক্ট\s*ফর্ম)"),
    ("has_quote_form", r"(?:quote\s+form|free\s+quote|request\s+a\s+quote|estimate\s+form)"),
    ("has_live_chat", r"(?:live\s+chat|chat\s+widget|whatsapp\s+chat|চ্যাট\s*উইজেট)"),
    ("has_newsletter", r"(?:newsletter|email\s+signup)"),
    ("has_ga4", r"(?:google\s+analytics|ga4)"),
    ("has_gtm", r"(?:google\s+tag\s+manager|\bgtm\b)"),
    ("has_meta_pixel", r"(?:meta\s+pixel|facebook\s+pixel|fb\s+pixel)"),
    ("has_google_ads", r"(?:google\s+ads\s+tag|google\s+ads\s+pixel|adwords)"),
    ("has_tiktok_pixel", r"(?:tiktok\s+pixel)"),
    ("has_schema_org", r"(?:schema\.org|structured\s+data|json-?ld)"),
    ("has_blog", r"(?:\bblog\b|articles?\s+section)"),
    ("has_careers", r"(?:careers?\s+page|hiring\s+page|jobs?\s+page|\bhiring\b|\brecruiting\b|job\s+openings?|open\s+positions?|vacancies|(?:who|that)\s+are\s+(?:looking\s+for|hiring|recruiting)\b|looking\s+to\s+hire\b)"),
    ("has_reviews_widget", r"(?:reviews?\s+widget|trustpilot|testimonials?\s+widget)"),
    ("has_privacy_policy", r"(?:privacy\s+policy)"),
    ("has_ssl", r"(?:\bssl\b|\bhttps\b)"),
]

_NEGATION_PREFIX_RE = re.compile(
    r"(?:^|[\s,;])(?:no|not|without|don'?t\s+have|do\s+not\s+have|doesn'?t\s+have|lacking|missing|excluding|but\s+no|and\s+no|নেই|ছাড়া)\s*$",
    re.I,
)
_NEGATION_SUFFIX_RE = re.compile(r"^\s*(?:নেই|না|ছাড়া)", re.I)


def compile_website_intelligence_plan(user_prompt: str) -> WebsiteIntelligencePlan:
    """
    Deterministically compiles website-level signal requirements and niche product/service
    labels from a natural-language prompt (used both offline and as a safeguard on LLM plans).
    """
    raw = (user_prompt or "").strip()
    if not raw:
        return WebsiteIntelligencePlan()

    low = raw.lower()
    # Explicit "no website" searches do not run Website Intelligence
    if re.search(r"no website|without website|without a website|website chara|ওয়েবসাইট নেই|ওয়েবসাইট ছাড়া", low):
        return WebsiteIntelligencePlan()

    signals_required: Dict[str, bool] = {}
    for sig_key, pat in _INTEL_SIGNAL_PATTERNS:
        m = re.search(pat, raw, flags=re.I)
        if not m:
            continue
        before = raw[max(0, m.start() - 28):m.start()]
        after = raw[m.end():min(len(raw), m.end() + 18)]
        is_negated = bool(_NEGATION_PREFIX_RE.search(before) or _NEGATION_SUFFIX_RE.search(after))
        signals_required[sig_key] = not is_negated

    niche_labels: List[str] = []
    # Match custom product/service/hiring phrases like "selling brass fittings", "who are looking for software engineers", "avocado bikri kore"
    niche_patterns = [
        r"\b(?:selling|that\s+sell|who\s+sell|sells|offering|that\s+offer|specializing\s+in|specialising\s+in|providing|supplying|that\s+do|who\s+do|that\s+handle|that\s+process|that\s+help|who\s+help|that\s+bring|who\s+bring)\s+([a-zA-Z0-9\s&/\-]{3,80}?)(?=\s+(?:in|at|near|around|within|with|without|but|and\s+no|on\s+(?:their|its|the)?\s*websites?)\b|[,.;]|$)",
        r"\b(?:(?:who|that)\s+are\s+looking\s+for|looking\s+to\s+hire|currently\s+hiring|actively\s+hiring|\bhiring|\brecruiting)\s+([a-zA-Z0-9\s&/\-]{3,60}?)(?=\s+(?:in|at|near|around|within|with|without|but)\b|[,.;]|$)",
        r"([^\s,.;]+(?:\s+[^\s,.;]+){0,5})\s+(?:বিক্রি\s+করে|সাপ্লাই\s+করে|সার্ভিস\s+দেয়|bikri\s+kore|sell\s+kore)",
    ]
    for npat in niche_patterns:
        for m in re.finditer(npat, raw, flags=re.I):
            cand = re.sub(r"\s+", " ", (m.group(1) or "").strip(" ,.;:-"))
            cand = re.sub(r"\b(?:on\s+(?:their|its|the)?\s*websites?|website\s*e|ওয়েবসাইটে|ওয়েবসাইটে)\b", "", cand, flags=re.I).strip(" ,.;:-")
            if cand and len(cand) >= 3 and cand.lower() not in {x.lower() for x in niche_labels}:
                # Skip generic contact/SEO words
                if not re.fullmatch(r"(?:emails?|phones?|websites?|seo|seo\s+audit|social\s+links?)", cand, flags=re.I):
                    niche_labels.append(cand)

    is_complex_logic = bool(
        re.search(r"\b(?:either\b.*\bor\b|\bunless\b|\bexcept\b|\bneither\b)", low)
        or (len(niche_labels) >= 1 and any(v is False for v in signals_required.values()))
    )

    enabled = bool(signals_required or niche_labels)
    raw_cond_parts: List[str] = []
    for k, v in signals_required.items():
        raw_cond_parts.append(f"{k}={'yes' if v else 'no'}")
    raw_cond_parts.extend(niche_labels)

    target_paths: List[str] = []
    proof_criteria = ""
    reject_if = ""
    if signals_required.get("has_careers") is True:
        target_paths = [
            "careers", "jobs", "hiring", "join-us", "work-with-us", "open-positions",
            "greenhouse.io", "lever.co", "workable.com", "ashbyhq.com", "bamboohr.com", "teamtailor.com",
        ]
        role_hint = ", ".join(niche_labels) if niche_labels else "open roles"
        proof_criteria = f"Website or careers/ATS page must show an active job opening for {role_hint}."
        reject_if = "Reject outsourcing/staffing agencies that only provide talent as a service, or pages with no active matching job opening."
    elif niche_labels:
        target_paths = ["shop", "products", "store", "menu", "services", "catalog"]
        proof_criteria = f"Website or target page must show clear evidence of offering/selling {', '.join(niche_labels)}."

    return WebsiteIntelligencePlan(
        enabled=enabled,
        signals_required=signals_required,
        niche_labels=niche_labels,
        is_complex_logic=is_complex_logic,
        raw_condition=", ".join(raw_cond_parts) if enabled else "",
        target_paths=target_paths,
        proof_criteria=proof_criteria,
        reject_if=reject_if,
    )


def has_website_related_intent(user_prompt: str, intel_plan: Optional[WebsiteIntelligencePlan] = None) -> bool:
    """
    Returns True if the prompt asks for ANY website-derived data or condition
    (emails, socials, CMS/platform, SEO audit, website check, or Website Intelligence),
    even if the literal word 'website' is omitted.
    """
    low = (user_prompt or "").lower()
    if re.search(r"no website|without website|without a website|website chara|ওয়েবসাইট নেই|ওয়েবসাইট ছাড়া", low):
        return False
    if intel_plan and intel_plan.enabled:
        return True
    website_intent_re = re.compile(
        r"\b(?:emails?|e-?mail|contact\s+info|contact\s+details|socials?|facebook|instagram|linkedin|whatsapp|"
        r"cms|shopify|wordpress|woocommerce|wix|squarespace|webflow|magento|tech\s*stack|platform|"
        r"seo|audit|page\s*score|pagespeed|pagerank|website\s+review|technical\s+analysis|"
        r"with\s+(?:a\s+|their\s+own\s+)?(?:real\s+)?websites?|website\s+enriched|enrich\s+website|scrape\s+website)\b|"
        r"ইমেইল|ওয়েবসাইট|ওয়েবসাইট|এসইও|অডিট",
        re.I,
    )
    return bool(website_intent_re.search(user_prompt or ""))


def extract_target_count(prompt: str) -> Optional[int]:
    """
    Intelligently extracts the requested target leads count from natural language prompts.
    Handles Bengali numerals ('৫০ টা', '১০০০০টি', '৫০০০০০'), English markers ('50 leads', '10,000 restaurants', '500k leads'),
    and 'k' suffixes ('10k', '50k', '500k') up to 1,000,000 leads.
    """
    if not prompt:
        return None

    text = normalize_bengali_digits(prompt)

    # 1. Match explicit quantity indicators with units (e.g., "10,000 leads", "500k ta", "500000 companies")
    match = re.search(
        r'(?:top\s+|find\s+|get\s+|scrape\s+|need\s+|lagbe\s+)?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?k|\d{1,7})\s*(?:ta|ti|টি|টা|leads?|লিড|entities|businesses|companies|restaurants?|রেস্টুরেন্ট|hotels?|shops?|দোকান|items?)',
        text,
        re.IGNORECASE,
    )
    if match:
        val = _parse_target_leads_num(match.group(1))
        if val and 1 <= val <= 1000000:
            return val

    # 2. Match patterns like "50টি", "10000টা", "500kটি" anywhere
    match = re.search(r'(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?k|\d{1,7})\s*(?:ta|ti|টি|টা)', text, re.IGNORECASE)
    if match:
        val = _parse_target_leads_num(match.group(1))
        if val and 1 <= val <= 1000000:
            return val

    # 3. Match "top 50", "scrape 10000", "need 500k" without unit suffix
    match = re.search(r'\b(?:top|scrape|extract|collect|need|give\s+me)\s+(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?k|\d{1,7})\b', text, re.IGNORECASE)
    if match:
        val = _parse_target_leads_num(match.group(1))
        if val and 1 <= val <= 1000000:
            return val

    # 4. Match general number followed by noun, avoiding "sector 4", "road 12", etc.
    for m in re.finditer(r'\b(\d{1,3}(?:,\d{3})+|\d{2,7})\b', text):
        val = _parse_target_leads_num(m.group(1))
        if not val or not (5 <= val <= 1000000):
            continue
        start = m.start()
        prefix = text[max(0, start - 15):start].lower()
        if any(w in prefix for w in ["sector", "road", "plot", "house", "block", "ward", "st", "ave", "lane"]):
            continue
        return val

    return None


def extract_rating_range(prompt: str) -> tuple[Optional[float], Optional[float]]:
    """
    Extracts min_rating and max_rating from natural language queries.
    Handles 'rating 3.5 to 3.99', 'ratting 3.5-4.0', 'between 3.5 and 4.0 rating',
    'rating under 4.0', 'rating above 4.2', '4+ star', Bengali numbers, etc.
    """
    if not prompt:
        return None, None

    text = normalize_bengali_digits(prompt)
    text_lower = text.lower()

    # 1. Two-sided range: "ratting/rating/star 3.5 to 3.99", "3.5 - 3.99 star/rating", "between 3.5 and 3.99"
    patterns_two_sided = [
        r'(?:rat+ings?|stars?)\s*(?:of|is|between)?\s*([0-5](?:\.\d{1,2})?)\s*(?:to|-|and|থেকে|হতে)\s*([0-5](?:\.\d{1,2})?)',
        r'(?:between\s+)?([0-5](?:\.\d{1,2})?)\s*(?:to|-|and|থেকে|হতে)\s*([0-5](?:\.\d{1,2})?)\s*(?:rat+ings?|stars?|স্টার|রেটিং)',
    ]
    for pattern in patterns_two_sided:
        m = re.search(pattern, text_lower)
        if m:
            try:
                v1 = float(m.group(1))
                v2 = float(m.group(2))
                return min(v1, v2), max(v1, v2)
            except ValueError:
                pass

    # 2. Upper bound only: strict ("under 4", "below 4", "less than 4") -> v - 0.01; inclusive ("up to 4", "max 4") -> v
    patterns_upper_strict = [
        r'(?:rat+ings?|stars?)\s*(?:under|below|less than|<|নিচে)\s*([0-5](?:\.\d{1,2})?)',
        r'(?:under|below|less than|<)\s*([0-5](?:\.\d{1,2})?)\s*(?:rat+ings?|stars?|স্টার|রেটিং)',
    ]
    for pattern in patterns_upper_strict:
        m = re.search(pattern, text_lower)
        if m:
            try:
                v = float(m.group(1))
                return 0.0, round(max(0.0, v - 0.01), 2)
            except ValueError:
                pass

    patterns_upper_inclusive = [
        r'(?:rat+ings?|stars?)\s*(?:up to|maximum|max|সর্বোচ্চ)\s*([0-5](?:\.\d{1,2})?)',
        r'(?:up to|maximum|max|সর্বোচ্চ)\s*([0-5](?:\.\d{1,2})?)\s*(?:rat+ings?|stars?|স্টার|রেটিং)',
    ]
    for pattern in patterns_upper_inclusive:
        m = re.search(pattern, text_lower)
        if m:
            try:
                v = float(m.group(1))
                return 0.0, v
            except ValueError:
                pass

    # 3. Lower bound only: "rating above 4", "rating over 3.5", "rating > 4", "min rating 4", "4+ star"
    patterns_lower = [
        r'(?:rat+ings?|stars?)\s*(?:above|over|greater than|at least|minimum|min|উপরে|নূন্যতম|\>)\s*([0-5](?:\.\d{1,2})?)',
        r'(?:above|over|greater than|at least|minimum|min|নূন্যতম)\s*([0-5](?:\.\d{1,2})?)\s*(?:rat+ings?|stars?|স্টার|রেটিং)',
        r'([0-5](?:\.\d{1,2})?)\s*\+\s*(?:rat+ings?|stars?|স্টার|রেটিং)',
        r'([0-5](?:\.\d{1,2})?)\s*(?:stars?|স্টার|রেটিং)\s*(?:and above|or higher|or more|বা তার বেশি)',
    ]
    for pattern in patterns_lower:
        m = re.search(pattern, text_lower)
        if m:
            try:
                v = float(m.group(1))
                return v, None
            except ValueError:
                pass

    # 4. Qualitative Low/High Rating
    if re.search(r"\b(?:very\s+)?(?:low|poor|poorly|bad|weak|worst|negative|struggling|terrible|subpar)[\s-]+(?:rated|ratings?|stars?|score)\b|কম\s*রেটিং", text_lower):
        return 0.0, 4.0
    if re.search(r"\b(?:high|top|best|great|excellent|highest)[\s-]+(?:rated|ratings?|stars?)\b|ভালো\s*রেটিং", text_lower):
        return 4.5, None

    return None, None


def extract_review_range(prompt: str) -> tuple[Optional[int], Optional[int]]:
    """
    Extracts min_reviews and max_reviews from natural language queries.
    Handles 'review 5-30', '5 to 30 reviews', 'under 50 reviews', '100+ reviews', Bengali numbers, etc.
    """
    if not prompt:
        return None, None

    text = normalize_bengali_digits(prompt)
    text_lower = text.lower()

    # 1. Two-sided range: "review(s) 5-30", "5 to 30 reviews", "between 5 and 30 reviews"
    patterns_two_sided = [
        r'(?:reviews?|রিভিউ)\s*(?:of|is|between)?\s*(\d+)\s*(?:to|-|and|থেকে|হতে)\s*(\d+)',
        r'(?:between\s+)?(\d+)\s*(?:to|-|and|থেকে|হতে)\s*(\d+)\s*(?:reviews?|রিভিউ)',
    ]
    for pattern in patterns_two_sided:
        m = re.search(pattern, text_lower)
        if m:
            try:
                v1 = int(m.group(1))
                v2 = int(m.group(2))
                return min(v1, v2), max(v1, v2)
            except ValueError:
                pass

    # 2. Upper bound only: "under 30 reviews", "reviews under 30", "max 30 reviews"
    patterns_upper = [
        r'(?:reviews?|রিভিউ)\s*(?:under|below|less than|up to|maximum|max|সর্বোচ্চ|নিচে)\s*(\d+)',
        r'(?:under|below|less than|up to|maximum|max|সর্বোচ্চ)\s*(\d+)\s*(?:reviews?|রিভিউ)',
    ]
    for pattern in patterns_upper:
        m = re.search(pattern, text_lower)
        if m:
            try:
                v = int(m.group(1))
                return 0, v
            except ValueError:
                pass

    # 3. Lower bound only: "100+ reviews", "at least 50 reviews", "min 50 reviews", "reviews above 50"
    patterns_lower = [
        r'(?:reviews?|রিভিউ)\s*(?:above|over|greater than|at least|minimum|min|উপরে|নূন্যতম|\>)\s*(\d+)',
        r'(?:above|over|greater than|at least|minimum|min|নূন্যতম)\s*(\d+)\s*(?:reviews?|রিভিউ)',
        r'(\d+)\s*\+\s*(?:reviews?|রিভিউ)',
        r'(\d+)\s*(?:reviews?|রিভিউ)\s*(?:and above|or higher|or more|বা তার বেশি)',
    ]
    for pattern in patterns_lower:
        m = re.search(pattern, text_lower)
        if m:
            try:
                v = int(m.group(1))
                return v, None
            except ValueError:
                pass

    # 4. Qualitative Low Reviews
    if re.search(r"\b(?:low|few|little|minimal|less)\s+reviews?\b", text_lower):
        return 0, 20

    return None, None


def get_default_sub_locations(country_code: str = "bd") -> List[SubLocation]:
    """
    Returns verified, high-precision metropolitan micro-locations for a given country code.
    Guarantees that sub_locations is never empty under any circumstance.
    """
    code = (country_code or "bd").lower().strip()
    if code in ("in", "ind", "india"):
        return [
            SubLocation(area_name="Connaught Place, New Delhi", lat=28.6315, lon=77.2167, radius=3500.0),
            SubLocation(area_name="Bandra West, Mumbai", lat=19.0596, lon=72.8295, radius=3500.0),
            SubLocation(area_name="Indiranagar, Bangalore", lat=12.9784, lon=77.6408, radius=3500.0),
            SubLocation(area_name="Koramangala, Bangalore", lat=12.9352, lon=77.6245, radius=3500.0),
            SubLocation(area_name="Banjara Hills, Hyderabad", lat=17.4156, lon=78.4357, radius=3500.0),
            SubLocation(area_name="T. Nagar, Chennai", lat=13.0418, lon=80.2341, radius=3500.0),
            SubLocation(area_name="Park Street, Kolkata", lat=22.5519, lon=88.3516, radius=3500.0),
            SubLocation(area_name="Koregaon Park, Pune", lat=18.5362, lon=73.8940, radius=3500.0),
            SubLocation(area_name="SG Highway, Ahmedabad", lat=23.0525, lon=72.5086, radius=3500.0),
            SubLocation(area_name="C Scheme, Jaipur", lat=26.9089, lon=75.8016, radius=3500.0),
        ]
    elif code in ("us", "usa"):
        return [
            SubLocation(area_name="Midtown Manhattan, New York, NY", lat=40.7580, lon=-73.9855, radius=3500.0),
            SubLocation(area_name="Williamsburg, Brooklyn, NY", lat=40.7081, lon=-73.9571, radius=3500.0),
            SubLocation(area_name="Downtown Los Angeles, CA", lat=34.0407, lon=-118.2468, radius=3500.0),
            SubLocation(area_name="Chicago Loop, IL", lat=41.8781, lon=-87.6298, radius=3500.0),
            SubLocation(area_name="Downtown Houston, TX", lat=29.7604, lon=-95.3698, radius=3500.0),
            SubLocation(area_name="Brickell, Miami, FL", lat=25.7617, lon=-80.1918, radius=3500.0),
            SubLocation(area_name="Downtown Dallas, TX", lat=32.7767, lon=-96.7970, radius=3500.0),
            SubLocation(area_name="SoMa, San Francisco, CA", lat=37.7785, lon=-122.4056, radius=3500.0),
        ]
    elif code in ("gb", "uk"):
        return [
            SubLocation(area_name="Central London, UK", lat=51.5074, lon=-0.1278, radius=3500.0),
            SubLocation(area_name="Westminster, London, UK", lat=51.4975, lon=-0.1357, radius=3000.0),
            SubLocation(area_name="Camden, London, UK", lat=51.5455, lon=-0.1417, radius=3000.0),
            SubLocation(area_name="Soho, London, UK", lat=51.5136, lon=-0.1365, radius=2500.0),
            SubLocation(area_name="Manchester City Centre, UK", lat=53.4808, lon=-2.2426, radius=3500.0),
            SubLocation(area_name="Birmingham City Centre, UK", lat=52.4862, lon=-1.8904, radius=3500.0),
        ]
    elif code in ("ca", "can", "canada"):
        return [
            SubLocation(area_name="Downtown Toronto, ON", lat=43.6532, lon=-79.3832, radius=3500.0),
            SubLocation(area_name="North York, Toronto, ON", lat=43.7615, lon=-79.4111, radius=3500.0),
            SubLocation(area_name="Scarborough, Toronto, ON", lat=43.7764, lon=-79.2318, radius=3500.0),
            SubLocation(area_name="Mississauga, ON", lat=43.5890, lon=-79.6441, radius=4000.0),
            SubLocation(area_name="Downtown Vancouver, BC", lat=49.2827, lon=-123.1207, radius=3500.0),
            SubLocation(area_name="Downtown Montreal, QC", lat=45.5017, lon=-73.5673, radius=3500.0),
            SubLocation(area_name="Downtown Calgary, AB", lat=51.0447, lon=-114.0719, radius=3500.0),
        ]
    elif code in ("au", "aus", "australia"):
        return [
            SubLocation(area_name="Sydney CBD, NSW", lat=-33.8688, lon=151.2093, radius=3500.0),
            SubLocation(area_name="Melbourne CBD, VIC", lat=-37.8136, lon=144.9631, radius=3500.0),
            SubLocation(area_name="Brisbane City, QLD", lat=-27.4698, lon=153.0251, radius=3500.0),
            SubLocation(area_name="Perth CBD, WA", lat=-31.9505, lon=115.8605, radius=3500.0),
        ]
    elif code in ("ae", "uae", "dubai"):
        return [
            SubLocation(area_name="Downtown Dubai, UAE", lat=25.1972, lon=55.2744, radius=3500.0),
            SubLocation(area_name="Dubai Marina, UAE", lat=25.0805, lon=55.1403, radius=3500.0),
            SubLocation(area_name="Deira, Dubai, UAE", lat=25.2697, lon=55.3095, radius=3500.0),
            SubLocation(area_name="Abu Dhabi Downtown, UAE", lat=24.4539, lon=54.3773, radius=4000.0),
        ]
    else:
        # Default: Bangladesh major commercial hubs
        return [
            SubLocation(area_name="Dhanmondi, Dhaka", lat=23.7461, lon=90.3742, radius=3000.0),
            SubLocation(area_name="Gulshan, Dhaka", lat=23.7925, lon=90.4078, radius=3500.0),
            SubLocation(area_name="Banani, Dhaka", lat=23.7937, lon=90.4047, radius=3000.0),
            SubLocation(area_name="Uttara, Dhaka", lat=23.8759, lon=90.3795, radius=3500.0),
            SubLocation(area_name="Mirpur, Dhaka", lat=23.8070, lon=90.3686, radius=3500.0),
            SubLocation(area_name="Mohammadpur, Dhaka", lat=23.7658, lon=90.3584, radius=3000.0),
            SubLocation(area_name="Khilgaon, Dhaka", lat=23.7516, lon=90.4239, radius=3000.0),
            SubLocation(area_name="Badda, Dhaka", lat=23.7805, lon=90.4267, radius=3000.0),
            SubLocation(area_name="Motijheel, Dhaka", lat=23.7330, lon=90.4172, radius=3000.0),
            SubLocation(area_name="Agrabad, Chittagong", lat=22.3278, lon=91.8123, radius=3500.0),
        ]


def get_comprehensive_country_hubs(country_code: str = "bd") -> List[SubLocation]:
    """
    Returns extensive national and metropolitan commercial hubs for multi-location scaling.
    Covers major divisional hubs, commercial districts, and urban economic centers.
    """
    code = (country_code or "bd").lower().strip()
    if code in ("bd", "bangladesh"):
        return [
            # Dhaka Metro Commercial Hubs
            SubLocation(area_name="Dhanmondi, Dhaka", lat=23.7461, lon=90.3742, radius=3000.0),
            SubLocation(area_name="Gulshan-1 & 2, Dhaka", lat=23.7925, lon=90.4078, radius=3500.0),
            SubLocation(area_name="Banani & Kemal Ataturk, Dhaka", lat=23.7937, lon=90.4047, radius=3000.0),
            SubLocation(area_name="Uttara Sectors 1-14, Dhaka", lat=23.8759, lon=90.3795, radius=3500.0),
            SubLocation(area_name="Mirpur 1, 2 & 10, Dhaka", lat=23.8070, lon=90.3686, radius=3500.0),
            SubLocation(area_name="Mohammadpur & Ring Road, Dhaka", lat=23.7658, lon=90.3584, radius=3000.0),
            SubLocation(area_name="Khilgaon & Malibagh, Dhaka", lat=23.7516, lon=90.4239, radius=3000.0),
            SubLocation(area_name="Badda & Rampura, Dhaka", lat=23.7805, lon=90.4267, radius=3000.0),
            SubLocation(area_name="Motijheel & Dilkusha, Dhaka", lat=23.7330, lon=90.4172, radius=3000.0),
            SubLocation(area_name="Tejgaon Commercial Area, Dhaka", lat=23.7639, lon=90.3986, radius=3000.0),
            SubLocation(area_name="Bashundhara R/A & Kuril, Dhaka", lat=23.8151, lon=90.4255, radius=3500.0),
            SubLocation(area_name="Old Dhaka & Lalbagh, Dhaka", lat=23.7196, lon=90.3884, radius=3000.0),
            SubLocation(area_name="Paltan & Shantinagar, Dhaka", lat=23.7381, lon=90.4132, radius=3000.0),
            SubLocation(area_name="Wari & Sutrapur, Dhaka", lat=23.7180, lon=90.4190, radius=3000.0),
            SubLocation(area_name="Jatrabari & Sayedabad, Dhaka", lat=23.7118, lon=90.4344, radius=3500.0),
            SubLocation(area_name="Farmgate & Panthapath, Dhaka", lat=23.7533, lon=90.3889, radius=2500.0),
            SubLocation(area_name="Elephant Road & New Market, Dhaka", lat=23.7402, lon=90.3854, radius=2500.0),
            SubLocation(area_name="Savar Commercial Hub, Dhaka", lat=23.8442, lon=90.2592, radius=4000.0),
            SubLocation(area_name="Tongi Commercial Zone, Gazipur", lat=23.8967, lon=90.4005, radius=4000.0),
            SubLocation(area_name="Chashara & Narayanganj Sadar", lat=23.6238, lon=90.4990, radius=4000.0),
            SubLocation(area_name="Gazipur Chowrasta, Gazipur", lat=23.9999, lon=90.3795, radius=4000.0),
            # Chittagong Division
            SubLocation(area_name="Agrabad Commercial Area, Chittagong", lat=22.3278, lon=91.8123, radius=3500.0),
            SubLocation(area_name="GEC Circle & Nasirabad, Chittagong", lat=22.3592, lon=91.8215, radius=3500.0),
            SubLocation(area_name="Halishahar & Bandar, Chittagong", lat=22.3338, lon=91.7778, radius=4000.0),
            SubLocation(area_name="Panchlaish & Chawkbazar, Chittagong", lat=22.3601, lon=91.8385, radius=3500.0),
            SubLocation(area_name="Jhautola & Sugandha, Cox's Bazar", lat=21.4385, lon=91.9796, radius=4000.0),
            SubLocation(area_name="Kandirpar & Badurtala, Comilla", lat=23.4607, lon=91.1809, radius=3500.0),
            SubLocation(area_name="SSK Road, Feni", lat=23.0159, lon=91.3976, radius=3500.0),
            SubLocation(area_name="Court Road, Brahmanbaria", lat=23.9608, lon=91.1115, radius=3500.0),
            # Sylhet Division
            SubLocation(area_name="Zindabazar & Bandar Bazar, Sylhet", lat=24.8949, lon=91.8687, radius=3500.0),
            SubLocation(area_name="Shibganj & Tilagarh, Sylhet", lat=24.8973, lon=91.8920, radius=3500.0),
            SubLocation(area_name="Ambarkhana & Chourhatta, Sylhet", lat=24.9042, lon=91.8708, radius=3500.0),
            # Rajshahi & Rangpur Divisions
            SubLocation(area_name="Shaheb Bazar & Boalia, Rajshahi", lat=24.3636, lon=88.6042, radius=3500.0),
            SubLocation(area_name="Satmatha & Joleshworitola, Bogra", lat=24.8465, lon=89.3777, radius=3500.0),
            SubLocation(area_name="Jahaj Company Mor & Dhap, Rangpur", lat=25.7439, lon=89.2752, radius=3500.0),
            SubLocation(area_name="Dinajpur Sadar Commercial Area", lat=25.6217, lon=88.6355, radius=3500.0),
            # Khulna & Barisal Divisions
            SubLocation(area_name="Shibbari Mor & Daulatpur, Khulna", lat=22.8200, lon=89.5500, radius=4000.0),
            SubLocation(area_name="Garibshah Road, Jessore", lat=23.1664, lon=89.2081, radius=3500.0),
            SubLocation(area_name="Sadar Road & C&B Road, Barisal", lat=22.7010, lon=90.3535, radius=3500.0),
            SubLocation(area_name="Ganginarpar & Charpara, Mymensingh", lat=24.7471, lon=90.4203, radius=3500.0),
            SubLocation(area_name="NS Road, Kushtia", lat=23.9013, lon=89.1205, radius=3500.0),
        ]
    return get_default_sub_locations(country_code)


def has_explicit_multiple_categories(user_prompt: str) -> bool:
    """
    Detects if the user explicitly requested multiple distinct business categories in natural language.
    e.g. 'restaurants and cafes', 'plumbers & electricians', 'hotels or motels'.
    Does NOT trigger on location commas like 'Little Rock, Arkansas' or 'Miami, FL'.
    """
    clean = user_prompt.strip()
    # Split on location prepositions
    parts = re.split(r'\b(?:in|at|near|around|of)\b', clean, flags=re.I, maxsplit=1)
    category_part = parts[0] if parts else clean
    multi_regex = r'\b(?:and|or|plus|as well as|both)\b|[&]|(?:\b(?:এবং|ও|বা|কিংবা)\b)'
    return bool(re.search(multi_regex, category_part, re.IGNORECASE))


def extract_raw_keyword_from_prompt(user_prompt: str) -> Optional[str]:
    """
    Extracts the exact raw category string from a natural language prompt.
    e.g. 'Wealth Management Firms in Little Rock, Arkansas 100 lead' -> 'Wealth Management Firms'.
    """
    if not user_prompt:
        return None
    clean = user_prompt.strip()
    lead_in_re = re.compile(
        r'^(?:please\s+)?(?:can\s+you\s+)?(?:i(?:\'m|\s+am)?\s+)?'
        r'(?:looking\s+for|find(?:\s+me)?|get(?:\s+me)?|give(?:\s+me)?|search(?:\s+for)?|'
        r'scrape|extract|collect|fetch|show(?:\s+me)?|list(?:\s+of)?|i\s+need|i\s+want|need|want|top)\s+',
        re.I,
    )
    for _ in range(3):
        nxt = lead_in_re.sub('', clean).strip()
        if nxt == clean:
            break
        clean = nxt
    match = re.search(r'^(.+?)\s+\b(?:in|at|near|around|within|of)\b', clean, re.I)
    if match:
        cand = match.group(1).strip()
        cand = re.sub(r'^\d+\s*(?:ta|ti|leads?|entities|companies)?\s*', '', cand, flags=re.I).strip()
        if cand and 3 <= len(cand) <= 50:
            return cand.title()
    return None


def detect_and_preserve_core_keyword(user_prompt: str, generated_keywords: List[str]) -> List[str]:
    """
    CRITICAL RULE ENFORCER:
    Ensures that the user's explicit requested business category is strictly honored.
    If the user specified ONE business category (e.g. 'Wealth Management Firms in Little Rock'),
    returns an array with ONLY THAT 1 KEYWORD so that lead qualification is never diluted by unwanted synonym/variant searches.
    Only returns multiple keywords if the user explicitly requested multiple categories (e.g. 'restaurants and cafes').
    """
    if not generated_keywords:
        generated_keywords = ["Business"]

    p_lower = user_prompt.lower()
    core_kw: Optional[str] = None

    # Detect user's core business category from natural language
    if any(w in p_lower for w in ["restaurant", "restaurants", "resturent", "restaurent", "resturant", "restorant", "রেস্টুরেন্ট", "খাবার", "food", "dining", "diner"]):
        core_kw = "Restaurant"
    elif any(w in p_lower for w in ["software", "tech", "it company", "it companies", "আইটি", "software company"]):
        core_kw = "Software company"
    elif any(w in p_lower for w in ["dentist", "dental", "dentists", "ডেন্টাল"]):
        core_kw = "Dentist"
    elif any(w in p_lower for w in ["hotel", "hotels", "resort", "motel", "হোটেল"]):
        core_kw = "Hotel"
    elif any(w in p_lower for w in ["cafe", "coffee", "cafes", "ক্যাফে"]):
        core_kw = "Cafe"
    elif any(w in p_lower for w in ["gym", "fitness", "workout", "জিম"]):
        core_kw = "Gym"
    elif any(w in p_lower for w in ["clothing", "boutique", "fashion", "garments", "দোকান", "shop", "store"]):
        core_kw = "Clothing store" if "clothing" in p_lower or "fashion" in p_lower else "Store"
    elif any(w in p_lower for w in ["hospital", "clinic", "medical", "হাসপাতাল"]):
        core_kw = "Hospital"
    elif any(w in p_lower for w in ["school", "college", "university", "coaching", "স্কুল"]):
        core_kw = "School"
    elif any(w in p_lower for w in ["real estate", "property", "developer", "বিল্ডার"]):
        core_kw = "Real estate agency"
    elif any(w in p_lower for w in ["lawyer", "attorney", "law firm", "আইনজীবী"]):
        core_kw = "Law firm"
    elif any(w in p_lower for w in ["electrician", "electricians", "electrical"]):
        core_kw = "Electrician"
    elif any(w in p_lower for w in ["plumber", "plumbers", "plumbing"]):
        core_kw = "Plumber"
    elif any(w in p_lower for w in ["wealth management", "wealth manager", "financial advisory", "asset management"]):
        core_kw = "Wealth Management"
    elif any(w in p_lower for w in ["spiritual", "spirituality", "life coach", "mindset coach"]):
        core_kw = "Spiritual coach"

    # If not matched in known categories, try extracting directly from prompt
    if not core_kw:
        raw_extracted = extract_raw_keyword_from_prompt(user_prompt)
        if raw_extracted:
            core_kw = raw_extracted

    # Single Category Mode (Default): User gave 1 keyword -> search with ONLY that 1 keyword
    if not has_explicit_multiple_categories(user_prompt):
        primary = core_kw or generated_keywords[0]
        return [primary]

    # Multi-Category Mode: User explicitly asked for multiple categories (e.g. 'restaurants and cafes')
    final_keywords: List[str] = []
    if core_kw:
        final_keywords.append(core_kw)

    for kw in generated_keywords:
        cleaned = kw.strip()
        if cleaned and not any(cleaned.lower() == existing.lower() for existing in final_keywords):
            final_keywords.append(cleaned)
        if len(final_keywords) >= 4:
            break

    return final_keywords if final_keywords else generated_keywords[:1]


def is_strict_filter_active(
    filters: FilterConfig,
    website_intelligence: Optional[WebsiteIntelligencePlan] = None,
) -> bool:
    """Returns True when strict filters or Website Intelligence reduce per-zone yield and require broader geo-expansion."""
    return bool(
        filters.max_rating is not None
        or filters.min_rating >= 4.5
        or filters.must_have_email
        or filters.website_requirement == "no_website"
        or filters.max_reviews is not None
        or (website_intelligence is not None and website_intelligence.enabled)
    )


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Returns great-circle distance in kilometers between two WGS84 points."""
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2.0) ** 2
    )
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def expand_sub_locations_for_target(
    base_sub_locations: List[SubLocation],
    target_leads: Optional[int],
    keywords: List[str],
    country_code: str = "bd",
    min_additional_locations: int = 0,
    strict_filter: bool = False,
    allow_country_hubs: bool = False,
    anchor_locations: Optional[List[SubLocation]] = None,
) -> List[SubLocation]:
    """
    Dynamically scales sub-locations to ensure sufficient geographic coverage
    for large lead targets (e.g. 5,000, 10,000, 50,000, 500,000 leads)
    or when additional exploration zones are required to satisfy strict filters
    (expanding to 12-18+ zones when strict filters are active).
    """
    if not base_sub_locations:
        base_sub_locations = get_default_sub_locations(country_code)

    if (not target_leads or target_leads <= 100) and min_additional_locations <= 0 and not strict_filter:
        return base_sub_locations

    num_keywords = max(1, len(keywords))
    avg_yield_per_search = 10.0 if strict_filter else 70.0
    needed_searches = max(1, math.ceil((target_leads or 100) / avg_yield_per_search))
    min_strict_zones = min(18, max(len(base_sub_locations), 12)) if strict_filter else len(base_sub_locations)
    needed_locations = max(
        len(base_sub_locations) + min_additional_locations,
        min_strict_zones,
        math.ceil(needed_searches / num_keywords),
    )

    if len(base_sub_locations) >= needed_locations:
        return base_sub_locations

    expanded: List[SubLocation] = list(base_sub_locations)
    existing_coords = {(round(loc.lat, 3), round(loc.lon, 3)) for loc in expanded}

    # Step 1: Incorporate additional regional hubs ONLY for country-wide searches (never pollute city searches like Nome, Alaska with NY/CA)
    if allow_country_hubs:
        regional_pool = get_comprehensive_country_hubs(country_code)
        for hub in regional_pool:
            if len(expanded) >= needed_locations:
                break
            coord_key = (round(hub.lat, 3), round(hub.lon, 3))
            if coord_key not in existing_coords:
                existing_coords.add(coord_key)
                expanded.append(hub)

    if len(expanded) >= needed_locations:
        return expanded

    # Step 2: Geometric radial grid expansion (Hexagonal spatial rings matching 3500m radius)
    anchors = list(anchor_locations) if anchor_locations else list(base_sub_locations)
    max_ring_km: Optional[float] = None
    if not allow_country_hubs and anchors:
        c_lat = sum(s.lat for s in anchors) / len(anchors)
        c_lon = sum(s.lon for s in anchors) / len(anchors)
        spread_km = max(haversine_km(c_lat, c_lon, s.lat, s.lon) for s in anchors)
        if spread_km <= 60.0:
            max_ring_km = 18.0 if spread_km <= 20.0 else 25.0

    ring = 1
    base_seeds = list(anchors)
    while len(expanded) < needed_locations and ring <= 35:
        step_lat = 0.030 * ring
        step_lon = 0.033 * ring
        num_points = 6 * ring
        angle_step = 360.0 / num_points
        added_this_ring = 0

        for seed in base_seeds:
            if len(expanded) >= needed_locations:
                break
            for i in range(num_points):
                if len(expanded) >= needed_locations:
                    break
                rad = math.radians(i * angle_step)
                d_lat = step_lat * math.cos(rad)
                d_lon = step_lon * math.sin(rad)
                new_lat = round(seed.lat + d_lat, 5)
                new_lon = round(seed.lon + d_lon, 5)

                if max_ring_km is not None:
                    min_anchor_km = min(haversine_km(new_lat, new_lon, a.lat, a.lon) for a in anchors)
                    if min_anchor_km > max_ring_km:
                        continue

                coord_key = (round(new_lat, 3), round(new_lon, 3))
                if coord_key not in existing_coords:
                    existing_coords.add(coord_key)
                    added_this_ring += 1
                    base_name = seed.area_name.split(",")[0].strip()
                    parent_city = seed.area_name.split(",")[-1].strip() if "," in seed.area_name else ""
                    city_suffix = f", {parent_city}" if parent_city else ""
                    expanded.append(
                        SubLocation(
                            area_name=f"{base_name} Sector {ring}-{i+1}{city_suffix}",
                            lat=new_lat,
                            lon=new_lon,
                            radius=3500.0,
                        )
                    )
        if max_ring_km is not None and added_this_ring == 0:
            break
        ring += 1

    return expanded


def create_offline_fallback_plan(user_prompt: str, target_leads: Optional[int] = None) -> ActionPlan:
    """Provides a deterministic fallback plan if no API key is provided."""
    prompt_lower = user_prompt.lower()
    
    # Check if user wants no website
    is_no_website = any(w in prompt_lower for w in ["no website", "ওয়েবসাইট নেই", "without website", "website chara"])

    # Determine Country & Micro-zones
    if any(w in prompt_lower for w in ["india", "indian", "delhi", "mumbai", "bangalore", "bengaluru", "hyderabad", "chennai", "kolkata", "pune", "ahmedabad", "jaipur"]):
        country_code = "in"
    elif any(w in prompt_lower for w in ["canada", "toronto", "vancouver", "montreal", "calgary", "ottawa", "ontario", "quebec", "alberta"]):
        country_code = "ca"
    elif any(w in prompt_lower for w in ["usa", "united states", "new york", "los angeles", "chicago", "miami", "houston", "austin", "dallas", "seattle", "boston", "denver", "atlanta", "texas", "california", "florida", "alaska", "nome", "arkansas"]) or _STATE_ABBR_PATTERN.search(user_prompt):
        country_code = "us"
    elif any(w in prompt_lower for w in ["uk", "united kingdom", "london", "manchester", "birmingham", "england"]):
        country_code = "gb"
    elif any(w in prompt_lower for w in ["australia", "sydney", "melbourne", "brisbane", "perth"]):
        country_code = "au"
    elif any(w in prompt_lower for w in ["uae", "dubai", "abu dhabi", "sharjah"]):
        country_code = "ae"
    else:
        country_code = "bd"

_KNOWN_CITY_PATTERN = re.compile(
    r"\b(?:dhaka|chittagong|chattogram|sylhet|rajshahi|khulna|barisal|rangpur|gazipur|narayanganj|"
    r"miami|little\s+rock|chicago|new\s+york|nyc|manhattan|brooklyn|queens|bronx|austin|seattle|boston|denver|atlanta|phoenix|orlando|tampa|"
    r"los\s+angeles|houston|dallas|san\s+francisco|san\s+diego|las\s+vegas|portland|detroit|charlotte|nashville|"
    r"london|manchester|birmingham|leeds|glasgow|liverpool|bristol|edinburgh|"
    r"toronto|vancouver|montreal|calgary|ottawa|edmonton|"
    r"sydney|melbourne|brisbane|perth|adelaide|"
    r"dubai|abu\s+dhabi|sharjah|riyadh|jeddah|doha|"
    r"delhi|new\s+delhi|mumbai|bangalore|bengaluru|hyderabad|chennai|kolkata|pune|ahmedabad|jaipur|"
    r"bangladesh|india|usa|united\s+states|america|uk|united\s+kingdom|england|canada|australia|uae|"
    r"texas|california|florida|arkansas|illinois|arizona|georgia|washington|colorado|nevada|ohio|michigan|pennsylvania|virginia)\b",
    re.I,
)

_STATE_ABBR_PATTERN = re.compile(
    r",\s*(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|ON|QC|BC|AB)\b"
)

_BENGALI_LOCATION_PATTERN = re.compile(
    r"(?:ঢাকা|চট্টগ্রাম|সিলেট|রাজশাহী|খুলনা|বরিশাল|রংপুর|গাজীপুর|বাংলাদেশ|আমেরিকা|লন্ডন|দুবাই)"
)

_GIBBERISH_FILLER_WORDS = {
    "hi", "hello", "hey", "test", "testing", "asdf", "asdfghjkl", "qwerty", "qwertyuiop",
    "zxcvbnm", "abc", "abcd", "xyz", "foo", "bar", "baz", "nothing", "none", "ok", "okay",
    "how are you", "what is this", "altu faltu", "kisu na",
}


def has_explicit_location(prompt: str) -> bool:
    """Returns True only if the prompt explicitly specifies a city, state, country, or location phrase."""
    text = (prompt or "").strip()
    if not text:
        return False
    if _KNOWN_CITY_PATTERN.search(text) or _STATE_ABBR_PATTERN.search(text) or _BENGALI_LOCATION_PATTERN.search(text):
        return True
    loc_phrase = extract_location_phrase(text)
    if loc_phrase and len(loc_phrase) >= 2:
        # Reject meaningless preposition targets like "in 100" or "in english"
        if not re.fullmatch(r"\d+", loc_phrase) and loc_phrase.lower() not in {"english", "bengali", "bangla", "all", "world"}:
            return True
    return False


def validate_search_prompt(prompt: str) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Validates that the user prompt is not gibberish/empty and explicitly includes a target location.
    Returns (is_valid, error_code, error_message).
    """
    raw = (prompt or "").strip()
    if len(raw) < 3:
        return False, "INVALID_PROMPT", "Search prompt is too short. Please enter a business type and location (e.g. 'Plumbers in Miami, FL')."

    # Reject pure numbers or punctuation
    if re.fullmatch(r"[\d\W_]+", raw):
        return False, "INVALID_PROMPT", "Please enter a valid business category and location (e.g. 'Dentists in Austin, TX')."

    low = raw.lower()
    if low in _GIBBERISH_FILLER_WORDS:
        return False, "INVALID_PROMPT", "Please enter a real business category and location (e.g. 'Roofing Contractors in Dallas, TX')."

    # Reject obvious keyboard-mash gibberish (check the core keyword part before any 'in <location>')
    kw_part = re.sub(r"\b(?:in|near|at|around|within)\s+[a-zA-Z0-9\s,.-]+$", " ", low, flags=re.I).strip()
    _GENERIC_PROMPT_NOUNS = {
        "business", "businesses", "company", "companies", "shop", "shops",
        "store", "stores", "place", "places", "agency", "agencies",
        "firm", "firms", "service", "services", "lead", "leads", "find",
        "get", "give", "me", "looking", "for", "need", "want", "best", "top",
    }
    kw_words = [w for w in re.findall(r"[a-zA-Z]+", kw_part or low) if w not in _GENERIC_PROMPT_NOUNS]
    def _is_gibberish_word(w: str) -> bool:
        if any(seq in w for seq in ("qwerty", "asdf", "zxcv", "qazwsx", "poiuy", "lkjh", "mnbv")):
            return True
        if re.search(r"[bcdfghjklmnpqrstvwxyz]{5,}", w):
            return True
        if re.search(r"(.)\1{2,}", w):  # e.g. zzz, aaa
            return True
        if len(w) >= 4 and not re.search(r"[aeiouy]", w):
            return True
        return False
    if kw_words and all(_is_gibberish_word(w) for w in kw_words):
        return False, "INVALID_PROMPT", "Unrecognized search text. Please enter a valid business category and location."

    # Also reject gibberish or obviously fictional location names after 'in <location>'
    loc_match = re.search(r"\b(?:in|near|at|around|within)\s+([a-zA-Z0-9\s,.-]{2,60})$", low, flags=re.I)
    if loc_match:
        loc_words = re.findall(r"[a-zA-Z]+", loc_match.group(1))
        _FAKE_LOCS = {"nowhereville", "nowhere", "fakecity", "fakesville", "nonexistent", "madeupcity", "testcity", "xyzcity"}
        if loc_words and (any(w in _FAKE_LOCS for w in loc_words) or all(_is_gibberish_word(w) for w in loc_words)):
            return False, "INVALID_LOCATION", "Unrecognized location. Please enter a real city, area, or country."

    if not has_explicit_location(raw):
        return (
            False,
            "MISSING_LOCATION",
            "Location is required! Please include a city, area, or country in your prompt (e.g. 'Plumbers in Miami, FL'). Scraping cannot run without a location.",
        )

    return True, None, None

_GEOCODE_CACHE: Dict[str, Optional[Dict[str, Any]]] = {}


def extract_location_phrase(prompt: str) -> Optional[str]:
    """Extracts the trailing geographic location phrase after prepositions like 'in', 'near', 'at'."""
    cleaned = strip_filter_phrases(prompt)
    cleaned = re.sub(r"\b(?:and|or|that|which|having)\s*$", "", cleaned, flags=re.I).strip()
    match = re.search(r"\b(?:in|near|at|around|within)\s+([a-zA-Z0-9\s,.-]{2,60})$", cleaned, flags=re.I)
    if not match:
        return None
    return match.group(1).strip().rstrip(",.")


def geocode_location_phrase(place: str) -> Optional[Dict[str, Any]]:
    """Synchronous Nominatim geocoding fallback for unknown cities/regions (3s timeout, cached)."""
    key = (place or "").strip().lower()
    if not key:
        return None
    if key in _GEOCODE_CACHE:
        return _GEOCODE_CACHE[key]

    try:
        url = (
            "https://nominatim.openstreetmap.org/search"
            f"?q={urllib.parse.quote(place)}&format=json&addressdetails=1&limit=1"
        )
        req = urllib.request.Request(url, headers={"User-Agent": "LeadPulseHarvester/1.0"})
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            if getattr(resp, "status", 200) != 200:
                _GEOCODE_CACHE[key] = None
                return None
            rows = json.loads(resp.read().decode("utf-8", errors="replace"))
            if not isinstance(rows, list) or not rows:
                _GEOCODE_CACHE[key] = None
                return None
            first = rows[0]
            lat = float(first.get("lat"))
            lon = float(first.get("lon"))
            if not (math.isfinite(lat) and math.isfinite(lon)):
                _GEOCODE_CACHE[key] = None
                return None
            addr = first.get("address") or {}
            result = {
                "lat": lat,
                "lon": lon,
                "country_code": str(addr.get("country_code") or "us").lower(),
                "display_name": place,
            }
            _GEOCODE_CACHE[key] = result
            return result
    except Exception:
        return None


async def geocode_location_phrase_async(place: str) -> Optional[Dict[str, Any]]:
    """Async Nominatim geocoding fallback for unknown cities/regions."""
    return await asyncio.to_thread(geocode_location_phrase, place)


def build_radial_sub_locations(area_label: str, lat: float, lon: float) -> List[SubLocation]:
    """Builds 5 radial sub-locations (center + N/S/E/W) around a geocoded city center."""
    return [
        SubLocation(area_name=area_label, lat=round(lat, 5), lon=round(lon, 5), radius=4000.0),
        SubLocation(area_name=f"North {area_label}", lat=round(lat + 0.035, 5), lon=round(lon, 5), radius=3500.0),
        SubLocation(area_name=f"South {area_label}", lat=round(lat - 0.035, 5), lon=round(lon, 5), radius=3500.0),
        SubLocation(area_name=f"East {area_label}", lat=round(lat, 5), lon=round(lon + 0.035, 5), radius=3500.0),
        SubLocation(area_name=f"West {area_label}", lat=round(lat, 5), lon=round(lon - 0.035, 5), radius=3500.0),
    ]


_BUILTIN_CITY_CENTERS: Dict[str, tuple] = {
    "dallas": ("Dallas, TX", 32.7767, -96.7970, "us"),
    "austin": ("Austin, TX", 30.2672, -97.7431, "us"),
    "houston": ("Houston, TX", 29.7604, -95.3698, "us"),
    "miami": ("Miami, FL", 25.7617, -80.1918, "us"),
    "chicago": ("Chicago, IL", 41.8781, -87.6298, "us"),
    "new york": ("New York, NY", 40.7128, -74.0060, "us"),
    "los angeles": ("Los Angeles, CA", 34.0522, -118.2437, "us"),
    "san francisco": ("San Francisco, CA", 37.7749, -122.4194, "us"),
    "seattle": ("Seattle, WA", 47.6062, -122.3321, "us"),
    "boston": ("Boston, MA", 42.3601, -71.0589, "us"),
    "atlanta": ("Atlanta, GA", 33.7490, -84.3880, "us"),
    "denver": ("Denver, CO", 39.7392, -104.9903, "us"),
    "london": ("London, UK", 51.5074, -0.1278, "gb"),
    "dhaka": ("Dhaka, Bangladesh", 23.8103, 90.4125, "bd"),
    "dubai": ("Dubai, UAE", 25.2048, 55.2708, "ae"),
    "toronto": ("Toronto, ON", 43.6532, -79.3832, "ca"),
}


def _pin_sub_locations_to_prompt_city(
    user_prompt: str,
    sub_locations: List[SubLocation],
    country_code: str,
    skip_geocode: bool = False,
) -> tuple:
    """Ensures sub_locations are centered on an explicitly named city in user_prompt."""
    city_match = _KNOWN_CITY_PATTERN.search(user_prompt)
    if not city_match:
        return sub_locations, country_code

    expected_city = city_match.group(0).strip().lower()
    ref_info = _BUILTIN_CITY_CENTERS.get(expected_city)
    if not ref_info and not skip_geocode:
        geo = geocode_location_phrase(expected_city)
        if geo:
            ref_info = (
                expected_city.title(),
                geo["lat"],
                geo["lon"],
                geo.get("country_code") or country_code,
            )
    if not ref_info:
        return sub_locations, country_code

    label, ref_lat, ref_lon, ref_cc = ref_info
    matching = [
        sl for sl in sub_locations
        if expected_city in (sl.area_name or "").lower()
        or ((sl.lat - ref_lat) ** 2 + (sl.lon - ref_lon) ** 2) <= 2.5
    ]
    if matching and len(matching) == len(sub_locations):
        return sub_locations, ref_cc
    if len(matching) >= 3:
        return matching, ref_cc
    print(f"[Planner Guard] Sub-locations drifted from '{expected_city}'. Restoring radial zones.", flush=True)
    return build_radial_sub_locations(label, ref_lat, ref_lon), ref_cc


def extract_core_keyword(prompt: str) -> str:
    """Strips filter phrases, trailing location phrases, and conversational lead-ins."""
    cleaned = strip_filter_phrases(prompt)
    cleaned = re.sub(r"\b(?:in|near|at|around|within)\s+[a-zA-Z0-9\s,.-]+$", " ", cleaned, flags=re.I).strip()
    lead_in_re = re.compile(
        r"^(?:please\s+)?(?:i(?:'m|\s+am)?\s+)?(?:looking\s+for|find(?:\s+me)?|get(?:\s+me)?|give(?:\s+me)?|"
        r"search(?:\s+for)?|scrape|extract|collect|fetch|show(?:\s+me)?|list(?:\s+of)?|i\s+need|i\s+want|need|want)\s+",
        re.I,
    )
    for _ in range(3):
        nxt = lead_in_re.sub("", cleaned).strip()
        if nxt == cleaned:
            break
        cleaned = nxt

    cleaned = re.sub(r"^(?:a|an|the|some|all|any|only)\s+", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s+(?:with|and|or|that|which|having|who\s+have)$", "", cleaned, flags=re.I)
    cleaned = re.sub(r"^[,.\-–—:;]+|[,.\-–—:;]+$", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or prompt.strip()[:60]


def create_offline_fallback_plan(
    user_prompt: str,
    target_leads: Optional[int] = None,
    skip_geocode: bool = False,
) -> ActionPlan:
    """Provides a deterministic fallback plan if no API key is provided."""
    prompt_lower = user_prompt.lower()

    # Check if user wants no website / has website / phone / email / seo audit / website intelligence
    is_no_website = bool(re.search(r"no website|without website|without a website|website chara|ওয়েবসাইট নেই|ওয়েবসাইট ছাড়া", prompt_lower))
    is_has_website = bool(re.search(r"\bwith\s+(?:a\s+|their\s+own\s+)?(?:real\s+)?websites?\b", prompt_lower)) and not is_no_website
    must_have_phone = bool(re.search(r"\b(?:with|must\s+have|has|have|only\s+with)\s+(?:a\s+)?phones?(?:\s+numbers?)?\b", prompt_lower))
    must_have_email = bool(
        re.search(
            r"\b(?:with|must\s+have|has|have|only\s+with|only|and|&)\s+(?:an?\s+|verified\s+|valid\s+|public\s+)?emails?(?:\s+(?:address(?:es)?|leads?))?\b|\bverified\s+emails?\b",
            prompt_lower,
        )
    )
    is_weak_website = bool(
        re.search(
            r"\b(?:weak|bad|poor|outdated|slow|broken|low[\s-]*seo)\s+(?:web)?sites?\b|\bwebsite\s+(?:weakness|weaknesses|issues?)\b",
            prompt_lower,
        )
    )
    is_seo_audit = is_weak_website or any(
        w in prompt_lower
        for w in [
            "seo",
            "audit",
            "page score",
            "website review",
            "technical analysis",
            "analyse website",
            "analyze website",
            "analyse their website",
            "analyze their website",
            "weakness",
            "weaknesses",
            "missing feature",
            "full report",
        ]
    )
    # Revision #1: NEVER auto-run PageSpeed or Open PageRank during bulk scrapes (on-demand only via Full SEO PDF)
    seo_run_pagespeed = False
    seo_run_open_pagerank = False
    intel_plan = compile_website_intelligence_plan(user_prompt)
    if is_no_website:
        intel_plan = WebsiteIntelligencePlan()
    needs_web_enrichment = (not is_no_website) and (
        must_have_email or is_seo_audit or is_has_website or has_website_related_intent(user_prompt, intel_plan)
    )

    # Determine Country & Micro-zones
    if any(w in prompt_lower for w in ["india", "indian", "delhi", "mumbai", "bangalore", "bengaluru", "hyderabad", "chennai", "kolkata", "pune", "ahmedabad", "jaipur"]):
        country_code = "in"
    elif any(w in prompt_lower for w in ["canada", "toronto", "vancouver", "montreal", "calgary", "ottawa", "ontario", "quebec", "alberta"]):
        country_code = "ca"
    elif any(w in prompt_lower for w in ["usa", "united states", "new york", "los angeles", "chicago", "miami", "houston", "austin", "dallas", "seattle", "boston", "denver", "atlanta", "texas", "california", "florida", "alaska", "nome", "arkansas"]) or _STATE_ABBR_PATTERN.search(user_prompt):
        country_code = "us"
    elif any(w in prompt_lower for w in ["uk", "united kingdom", "london", "manchester", "birmingham", "england"]):
        country_code = "gb"
    elif any(w in prompt_lower for w in ["australia", "sydney", "melbourne", "brisbane", "perth"]):
        country_code = "au"
    elif any(w in prompt_lower for w in ["uae", "dubai", "abu dhabi", "sharjah"]):
        country_code = "ae"
    else:
        country_code = "bd"

    sub_locations = get_default_sub_locations(country_code)
    sub_locations, country_code = _pin_sub_locations_to_prompt_city(
        user_prompt, sub_locations, country_code, skip_geocode=skip_geocode
    )

    # Nominatim geocoding fallback for unknown cities not in built-in hubs
    if not skip_geocode and not _KNOWN_CITY_PATTERN.search(user_prompt):
        loc_phrase = extract_location_phrase(user_prompt)
        if loc_phrase:
            geo = geocode_location_phrase(loc_phrase)
            if geo:
                country_code = geo.get("country_code") or country_code
                sub_locations = build_radial_sub_locations(
                    geo["display_name"], geo["lat"], geo["lon"]
                )

    # Dynamic Keywords based on query (strip filter/intel clauses first so conditions don't pollute Maps query)
    clean_prompt_for_kw = strip_filter_phrases(user_prompt)
    raw_extracted_kw = extract_raw_keyword_from_prompt(clean_prompt_for_kw) or extract_raw_keyword_from_prompt(user_prompt)
    if raw_extracted_kw:
        keywords = [raw_extracted_kw]
    elif any(w in prompt_lower for w in ["dentist", "dental", "clinic"]):
        keywords = ["Dentist"]
    elif any(w in prompt_lower for w in ["hotel", "motel", "resort"]):
        keywords = ["Hotel"]
    elif any(w in prompt_lower for w in ["software", "tech", "it"]):
        keywords = ["Software company"]
    elif any(w in prompt_lower for w in ["cafe", "coffee"]):
        keywords = ["Cafe"]
    else:
        keywords = ["Restaurant"]

    # Preserve compound phrases like "Plumbing Supply Stores" instead of collapsing to generic "Store"
    if raw_extracted_kw and len(raw_extracted_kw.split()) >= 2:
        keywords = [raw_extracted_kw]
    else:
        keywords = detect_and_preserve_core_keyword(clean_prompt_for_kw or user_prompt, keywords)
    final_target = target_leads or extract_target_count(user_prompt)

    fb_min_r, fb_max_r = extract_rating_range(user_prompt)
    fb_min_rev, fb_max_rev = extract_review_range(user_prompt)

    filters = FilterConfig(
        website_requirement="no_website" if is_no_website else ("has_real_website" if (is_has_website or is_weak_website or intel_plan.enabled) else "any"),
        must_have_phone=must_have_phone,
        must_have_email=must_have_email,
        min_rating=fb_min_r if fb_min_r is not None else 0.0,
        max_rating=fb_max_r,
        min_reviews=fb_min_rev if fb_min_rev is not None else 0,
        max_reviews=fb_max_rev,
        max_seo_score=55 if is_weak_website else None,
        max_pages_per_search=6 if (final_target and final_target >= 100) else 3,
    )

    strict_active = is_strict_filter_active(filters, intel_plan)
    if (final_target and final_target > 100) or strict_active:
        sub_locations = expand_sub_locations_for_target(
            sub_locations,
            final_target,
            keywords,
            country_code,
            strict_filter=strict_active,
        )

    return ActionPlan(
        user_prompt=user_prompt,
        keywords=keywords,
        country_code=country_code,
        language="en",
        target_leads=final_target,
        sub_locations=sub_locations,
        filters=filters,
        enrichment=EnrichmentConfig(
            enabled=needs_web_enrichment,
            extract_emails=needs_web_enrichment,
            extract_socials=needs_web_enrichment,
            detect_cms=needs_web_enrichment,
            audit_seo=is_seo_audit,
            seo_run_pagespeed=seo_run_pagespeed,
            seo_run_open_pagerank=seo_run_open_pagerank,
        ),
        website_intelligence=intel_plan,
    )


async def create_offline_fallback_plan_async(
    user_prompt: str,
    target_leads: Optional[int] = None,
) -> ActionPlan:
    """Async variant of offline fallback plan using non-blocking Nominatim geocoding."""
    plan = create_offline_fallback_plan(user_prompt, target_leads=target_leads, skip_geocode=True)
    if not _KNOWN_CITY_PATTERN.search(user_prompt):
        loc_phrase = extract_location_phrase(user_prompt)
        if loc_phrase:
            geo = await geocode_location_phrase_async(loc_phrase)
            if geo:
                plan.country_code = geo.get("country_code") or plan.country_code
                radial = build_radial_sub_locations(geo["display_name"], geo["lat"], geo["lon"])
                plan.sub_locations = expand_sub_locations_for_target(
                    radial,
                    plan.target_leads,
                    plan.keywords,
                    plan.country_code,
                    strict_filter=is_strict_filter_active(plan.filters),
                )
    return plan


def apply_deterministic_safeguards(plan: ActionPlan, user_prompt: str) -> ActionPlan:
    """
    Merges deterministic filters so explicit or qualitative prompt criteria are never lost,
    and sanitizes LLM-generated keywords if conversational lead-ins or filter modifiers leaked in.
    Preserves audit_seo.
    """
    det = create_offline_fallback_plan(user_prompt, target_leads=plan.target_leads, skip_geocode=True)

    if det.filters.max_rating is not None:
        if plan.filters.max_rating is None or (
            det.filters.max_rating < plan.filters.max_rating
            and (plan.filters.max_rating - det.filters.max_rating) <= 0.05
        ):
            plan.filters.max_rating = det.filters.max_rating
    if det.filters.min_rating > 0 and (not plan.filters.min_rating or plan.filters.min_rating == 0):
        plan.filters.min_rating = det.filters.min_rating
    if det.filters.max_reviews is not None and plan.filters.max_reviews is None:
        plan.filters.max_reviews = det.filters.max_reviews
    if det.filters.min_reviews > 0 and (not plan.filters.min_reviews or plan.filters.min_reviews == 0):
        plan.filters.min_reviews = det.filters.min_reviews
    if det.filters.max_seo_score is not None:
        if plan.filters.max_seo_score is None or plan.filters.max_seo_score > det.filters.max_seo_score:
            plan.filters.max_seo_score = det.filters.max_seo_score
    if det.filters.must_have_phone:
        plan.filters.must_have_phone = True
    if det.filters.must_have_email:
        plan.filters.must_have_email = True
    if det.filters.website_requirement != "any" and plan.filters.website_requirement == "any":
        plan.filters.website_requirement = det.filters.website_requirement
    if det.enrichment.audit_seo:
        plan.enrichment.audit_seo = True
    # Revision #1: bulk scrapes never auto-run quota-limited PageSpeed / Open PageRank
    plan.enrichment.seo_run_pagespeed = False
    plan.enrichment.seo_run_open_pagerank = False

    # Sanitize & merge Website Intelligence plan (only allow known SUPPORTED_SIGNALS keys)
    prompt_low = (user_prompt or "").lower()
    if plan.website_intelligence is None:
        plan.website_intelligence = WebsiteIntelligencePlan()
    sanitized_sigs = {
        k: bool(v)
        for k, v in (plan.website_intelligence.signals_required or {}).items()
        if k in SUPPORTED_SIGNAL_SET
    }
    if det.website_intelligence.enabled:
        for k, v in det.website_intelligence.signals_required.items():
            if k in SUPPORTED_SIGNAL_SET and k not in sanitized_sigs:
                sanitized_sigs[k] = bool(v)
        merged_labels = list(plan.website_intelligence.niche_labels or [])
        existing_low = {x.lower() for x in merged_labels}
        for lbl in det.website_intelligence.niche_labels:
            if lbl.lower() not in existing_low:
                merged_labels.append(lbl)
                existing_low.add(lbl.lower())
        plan.website_intelligence.enabled = True
        plan.website_intelligence.niche_labels = merged_labels
        plan.website_intelligence.is_complex_logic = bool(
            plan.website_intelligence.is_complex_logic or det.website_intelligence.is_complex_logic
        )
        if not plan.website_intelligence.raw_condition:
            plan.website_intelligence.raw_condition = det.website_intelligence.raw_condition
        if not plan.website_intelligence.target_paths and det.website_intelligence.target_paths:
            plan.website_intelligence.target_paths = list(det.website_intelligence.target_paths)
        if not plan.website_intelligence.proof_criteria and det.website_intelligence.proof_criteria:
            plan.website_intelligence.proof_criteria = det.website_intelligence.proof_criteria
        if not plan.website_intelligence.reject_if and det.website_intelligence.reject_if:
            plan.website_intelligence.reject_if = det.website_intelligence.reject_if

    # Safeguard 1: NEVER require homepage-only `has_email` in WI signals; email is handled by web_enricher + must_have_email
    sanitized_sigs.pop("has_email", None)
    # Strip unrequested contact_form / phone signals unless explicitly mentioned in prompt
    if sanitized_sigs.get("has_contact_form") is True and not re.search(r"\bcontact\s*form\b|\bform\b", prompt_low):
        sanitized_sigs.pop("has_contact_form", None)
    if sanitized_sigs.get("has_phone") is True and not re.search(r"\bphone\b|\bcall\b|\btelephone\b", prompt_low):
        sanitized_sigs.pop("has_phone", None)

    # Safeguard 2: "weak website" uses real SEO Audit score (max_seo_score=65), not impossible 4-False-signal ANDs or GLiClass
    if plan.filters.max_seo_score is not None:
        plan.enrichment.audit_seo = True
        plan.website_intelligence.niche_labels = [
            lbl for lbl in (plan.website_intelligence.niche_labels or [])
            if not re.search(r"\b(?:weak|bad|poor|outdated|slow|broken)\s+(?:web)?sites?\b", lbl.lower())
        ]
        false_sigs = [k for k, v in sanitized_sigs.items() if v is False]
        if len(false_sigs) >= 2 and not re.search(r"\bno\s+(?:ssl|https|contact\s+form|live\s+chat|booking|table\s+booking|social)\b", prompt_low):
            for k in false_sigs:
                sanitized_sigs.pop(k, None)

    # Safeguard 3: Avoid over-constrained ANDs on delivery / e-commerce product queries
    if sanitized_sigs.get("has_online_order") is True and sanitized_sigs.get("has_delivery_partner") is True:
        sanitized_sigs.pop("has_online_order", None)
        sanitized_sigs.pop("has_delivery_partner", None)
        if not plan.website_intelligence.niche_labels:
            plan.website_intelligence.niche_labels = ["online food delivery"]
    if plan.website_intelligence.niche_labels and (
        (sanitized_sigs.get("has_cart") is True and (sanitized_sigs.get("has_checkout") is True or sanitized_sigs.get("has_online_order") is True))
        or (sanitized_sigs.get("has_cart") is True and re.search(r"\b(?:sell|selling|sells|online\s+sales)\b", prompt_low))
    ):
        sanitized_sigs.pop("has_cart", None)
        sanitized_sigs.pop("has_checkout", None)
        sanitized_sigs.pop("has_online_order", None)

    plan.website_intelligence.signals_required = sanitized_sigs
    if plan.filters.website_requirement == "no_website":
        plan.website_intelligence = WebsiteIntelligencePlan()
    elif plan.website_intelligence.enabled and not (plan.website_intelligence.signals_required or plan.website_intelligence.niche_labels or plan.website_intelligence.is_complex_logic):
        plan.website_intelligence.enabled = False

    # Prompt-driven enrichment alignment:
    # Any website-related prompt enables full multi-page website crawling (email, phone, socials, CMS).
    if plan.filters.website_requirement == "no_website":
        plan.enrichment.enabled = False
        plan.enrichment.extract_emails = False
        plan.enrichment.extract_socials = False
        plan.enrichment.detect_cms = False
        plan.enrichment.audit_seo = False
    elif (
        plan.enrichment.enabled
        or plan.enrichment.audit_seo
        or plan.filters.must_have_email
        or plan.website_intelligence.enabled
        or has_website_related_intent(user_prompt, plan.website_intelligence)
    ):
        plan.enrichment.enabled = True
        plan.enrichment.extract_emails = True
        plan.enrichment.extract_socials = True
        plan.enrichment.detect_cms = True
        if plan.website_intelligence.enabled and plan.filters.website_requirement == "any":
            plan.filters.website_requirement = "has_real_website"

    cleaned_kws: List[str] = []
    for kw in (plan.keywords or []):
        trimmed = str(kw or "").strip()
        if not trimmed:
            continue
        if (
            re.match(r"^(?:looking\s+for|find\s+me|give\s+me|search\s+for|i\s+need|i\s+want)\b", trimmed, re.I)
            or re.search(
                r"\b(?:low|poor|bad|high|top)[\s-]+(?:rated|ratings?|stars?)\b|"
                r"\b(?:under|below|above)\s+\d(?:\.\d+)?\s*(?:stars?|rating)\b|"
                r"\b(?:selling|offering|with\s+online\s+(?:food\s+)?delivery|no\s+table\s+booking)\b",
                trimmed,
                re.I,
            )
        ):
            cleaned_kws.append(extract_core_keyword(trimmed))
        else:
            cleaned_kws.append(trimmed)

    plan.keywords = [k for k in cleaned_kws if k] or det.keywords

    # Safeguard 4: Upgrade overly generic Maps keywords ("Shop", "Shops", "Online Store", "Agency")
    # using specific product/service context from the prompt or niche_labels so Maps returns relevant candidates.
    _GENERIC_KWS = {"shop", "shops", "store", "stores", "online store", "online stores", "agency", "agencies"}
    if plan.keywords and all(k.strip().lower() in _GENERIC_KWS for k in plan.keywords):
        _SPECIFIC_MAP = [
            (r"\bvisa\b|\bimmigration\b", "Visa Consultant"),
            (r"\bavocado\b|\bfruit\b|\bvegetable\b|\bproduce\b", "Greengrocer"),
            (r"\bsaree\b|\bjamdani\b", "Saree Shop"),
            (r"\bvintage\s+furniture\b|\bfurniture\b", "Furniture Store"),
            (r"\bsoap\b", "Soap Shop"),
            (r"\bcoffee\s+beans?\b", "Coffee Roasters"),
            (r"\bskincare\b|\bcosmetic", "Cosmetics Store"),
            (r"\bhoney\b|\borganic\b", "Organic Food Store"),
            (r"\bpet\s+food\b", "Pet Store"),
            (r"\bbicycle\b|\bbike\b", "Bicycle Shop"),
            (r"\bbrass\s+fittings?\b|\bplumbing\b|\bhardware\b", "Hardware Store"),
            (r"\bsurfboard", "Surf Shop"),
        ]
        upgraded = None
        for pat, mapped_kw in _SPECIFIC_MAP:
            if re.search(pat, prompt_low):
                upgraded = mapped_kw
                break
        if not upgraded and plan.website_intelligence and plan.website_intelligence.niche_labels:
            first_lbl = re.sub(r"\s+online$", "", plan.website_intelligence.niche_labels[0].strip(), flags=re.I).strip()
            if first_lbl and len(first_lbl) <= 35:
                suffix = "Agency" if any(k.strip().lower() in ("agency", "agencies") for k in plan.keywords) else "Store"
                upgraded = f"{first_lbl.title()} {suffix}"
        if upgraded:
            plan.keywords = [upgraded]

    return plan


def build_plain_english_plan_steps(plan: ActionPlan) -> List[str]:
    """
    Produces 2-4 short, plain-English steps explaining what LeadPulse will do for this search.
    Strictly free of technical/engineering jargon so any end user understands the plan immediately.
    """
    steps: List[str] = []
    kw = (plan.keywords[0] if plan.keywords else "businesses").strip()
    loc_label = ""
    if plan.sub_locations:
        loc_label = plan.sub_locations[0].area_name.strip()
        if len(plan.sub_locations) > 1:
            loc_label = f"{loc_label} and nearby areas"
    target_str = f"up to {plan.target_leads}" if plan.target_leads else "matching"

    if loc_label:
        steps.append(f"Search Google Maps for {kw} in {loc_label}")
    else:
        steps.append(f"Search Google Maps for {kw}")

    if plan.filters.website_requirement == "no_website":
        steps.append(f"Filter for {target_str} businesses without a website and verify missing sites")
        return steps

    if plan.enrichment.enabled:
        if plan.filters.must_have_email:
            steps.append("Visit each business website to find verified emails, social links & contact info")
        else:
            steps.append("Visit each business website to collect emails, social links & platform details")
    else:
        steps.append(f"Collect {target_str} verified listings with phone numbers, ratings & addresses")

    if plan.website_intelligence and plan.website_intelligence.enabled:
        cond = (plan.website_intelligence.raw_condition or "").strip()
        if not cond and plan.website_intelligence.niche_labels:
            cond = ", ".join(plan.website_intelligence.niche_labels[:2])
        if cond:
            steps.append(f"Check each website for: {cond}")
        else:
            steps.append("Verify each website against your custom requirements")

    if plan.enrichment.audit_seo:
        steps.append("Run a website health & SEO audit on each qualified business")

    return steps


def generate_plan(
    user_prompt: str,
    provider: Optional[str] = None,
    target_leads: Optional[int] = None,
    save_to_disk: bool = True
) -> ActionPlan:
    """
    Main entry point for generating an ActionPlan.
    Tries configured LLM provider, falls back to alternative provider if key is available.
    Ensures user's core keywords are preserved and scales sub-locations dynamically to meet lead targets.
    """
    chosen_provider = (provider or DEFAULT_LLM_PROVIDER).lower().strip()
    plan: Optional[ActionPlan] = None
    used_ai = False

    gemini_pool = list(GEMINI_API_KEYS) if GEMINI_API_KEYS else ([GEMINI_API_KEY] if GEMINI_API_KEY else [])
    groq_pool = list(GROQ_API_KEYS) if GROQ_API_KEYS else ([GROQ_API_KEY] if GROQ_API_KEY else [])

    def _try_gemini_pool() -> Optional[ActionPlan]:
        for idx, g_key in enumerate(gemini_pool, 1):
            if _is_key_cooling_down(g_key):
                continue
            try:
                res = plan_with_gemini(user_prompt, g_key)
                if res:
                    return res
            except Exception as e:
                _mark_key_cooldown(g_key, str(e))
                print(f"[Warning] Gemini key #{idx} planning failed: {e}. Trying next fallback...")
        return None

    def _try_groq_pool() -> Optional[ActionPlan]:
        for idx, q_key in enumerate(groq_pool, 1):
            if _is_key_cooling_down(q_key):
                continue
            try:
                res = plan_with_groq(user_prompt, q_key)
                if res:
                    return res
            except Exception as e:
                _mark_key_cooldown(q_key, str(e))
                print(f"[Warning] Groq key #{idx} planning failed: {e}. Trying next fallback...")
        return None

    if chosen_provider == "gemini" and gemini_pool:
        plan = _try_gemini_pool()
        used_ai = bool(plan)

    if not plan and (chosen_provider == "groq" or groq_pool):
        if groq_pool:
            plan = _try_groq_pool()
            used_ai = bool(plan)

    if not plan and gemini_pool and chosen_provider != "gemini":
        plan = _try_gemini_pool()
        used_ai = bool(plan)

    # Secondary Free LLM Fallbacks: Cloudflare Workers AI -> Cohere -> OpenRouter
    if not plan:
        import httpx
        secondary_fallbacks = []
        if CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID:
            secondary_fallbacks.append((
                "cloudflare",
                CLOUDFLARE_API_TOKEN,
                f"https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/v1/chat/completions",
                CLOUDFLARE_MODEL,
            ))
        if COHERE_API_KEY:
            secondary_fallbacks.append(("cohere", COHERE_API_KEY, "https://api.cohere.com/v2/chat", COHERE_MODEL))
        if OPENROUTER_API_KEY:
            secondary_fallbacks.append(("openrouter", OPENROUTER_API_KEY, "https://openrouter.ai/api/v1/chat/completions", OPENROUTER_MODEL))

        for prov_name, prov_key, prov_url, prov_model in secondary_fallbacks:
            if _is_key_cooling_down(prov_key):
                continue
            try:
                hdrs = {"Authorization": f"Bearer {prov_key}", "Content-Type": "application/json"}
                if prov_name == "openrouter":
                    hdrs["HTTP-Referer"] = "https://leadpluseharvesterpro.devs.li"
                    hdrs["X-Title"] = "LeadPulse AI Planner"
                body = {
                    "model": prov_model,
                    "temperature": 0.1,
                    "messages": [
                        {"role": "system", "content": PLANNER_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                }
                with httpx.Client(timeout=25.0) as client:
                    resp = client.post(prov_url, headers=hdrs, json=body)
                if resp.status_code != 200:
                    raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:160]}")
                data = resp.json()
                if prov_name == "cohere":
                    content = (data.get("message") or {}).get("content") or []
                    raw_text = str(content[0].get("text") or "") if content else ""
                else:
                    choices = data.get("choices") or []
                    raw_text = str((choices[0].get("message") or {}).get("content") or "") if choices else ""
                if raw_text:
                    plan = ActionPlan(**json.loads(clean_json_response(raw_text)))
                    used_ai = True
                    break
            except Exception as e:
                _mark_key_cooldown(prov_key, str(e))
                print(f"[Warning] {prov_name} planning failed: {e}. Trying next fallback...")

    # If no API key or all providers failed, use intelligent fallback
    if not plan:
        print("[Info] No active LLM API key detected or API call failed. Using offline rule-based fallback planner.")
        plan = create_offline_fallback_plan(user_prompt, target_leads=target_leads)

    # Post-process plan to ensure target_leads, keywords preservation, deterministic safeguards, and multi-location scaling
    if plan:
        plan = apply_deterministic_safeguards(plan, user_prompt)
        effective_target = target_leads or plan.target_leads or extract_target_count(user_prompt)
        plan.target_leads = effective_target

        # Hybrid Keyword Preservation:
        # - When AI succeeded, trust its conversational-filler-stripped keyword(s) and enforce single-category mode unless user asked for multiple.
        # - When offline fallback was used, run deterministic core keyword extraction.
        if used_ai and plan.keywords:
            if not has_explicit_multiple_categories(user_prompt):
                plan.keywords = [plan.keywords[0].strip()]
            else:
                plan.keywords = [k.strip() for k in plan.keywords if k and k.strip()][:4]
        elif not (plan.keywords and len(plan.keywords) == 1 and len(plan.keywords[0].split()) >= 2):
            plan.keywords = detect_and_preserve_core_keyword(strip_filter_phrases(user_prompt) or user_prompt, plan.keywords)

        # Smart Enrichment: If user did NOT say "no website", enable website enrichment by default
        prompt_lower = user_prompt.lower()
        is_no_website = (
            "no website" in prompt_lower
            or "without website" in prompt_lower
            or "website chara" in prompt_lower
            or "ওয়েবসাইট নেই" in user_prompt
            or "ওয়েবসাইট ছাড়া" in user_prompt
        )
        # Country detection post-processing
        if any(w in prompt_lower for w in ["india", "indian", "delhi", "mumbai", "bangalore", "bengaluru", "hyderabad", "chennai", "kolkata"]):
            plan.country_code = "in"
        elif any(w in prompt_lower for w in ["canada", "toronto", "vancouver", "montreal", "calgary", "ottawa", "ontario", "quebec"]):
            plan.country_code = "ca"
        elif any(w in prompt_lower for w in ["usa", "united states", "new york", "los angeles", "chicago", "miami", "houston", "texas", "california", "florida"]):
            plan.country_code = "us"
        elif any(w in prompt_lower for w in ["uk", "united kingdom", "london", "manchester", "birmingham", "england"]):
            plan.country_code = "gb"
        elif any(w in prompt_lower for w in ["australia", "sydney", "melbourne", "brisbane", "perth"]):
            plan.country_code = "au"
        elif any(w in prompt_lower for w in ["uae", "dubai", "abu dhabi", "sharjah"]):
            plan.country_code = "ae"

        # CRITICAL SAFETY NET: sub_locations MUST NEVER BE EMPTY, and must match explicit city if prompt had injection text!
        if plan.sub_locations:
            plan.sub_locations, plan.country_code = _pin_sub_locations_to_prompt_city(
                user_prompt, plan.sub_locations, plan.country_code
            )

        if not plan.sub_locations or len(plan.sub_locations) == 0:
            print(f"[Warning] Plan returned 0 sub_locations for prompt '{user_prompt}'. Auto-generating major micro-zones for '{plan.country_code}'...", flush=True)
            plan.sub_locations = get_default_sub_locations(plan.country_code)

        # 2. DYNAMIC GEO-SCALING FOR LARGE TARGETS OR STRICT FILTERS (12-18+ zones)
        strict_active = is_strict_filter_active(plan.filters, plan.website_intelligence)
        if (plan.target_leads and plan.target_leads > 0) or strict_active:
            if plan.target_leads and plan.target_leads >= 100:
                plan.filters.max_pages_per_search = 6
            plan.sub_locations = expand_sub_locations_for_target(
                base_sub_locations=plan.sub_locations,
                target_leads=plan.target_leads,
                keywords=plan.keywords,
                country_code=plan.country_code or "bd",
                strict_filter=strict_active,
            )

        # Prompt-driven enrichment is already reconciled in apply_deterministic_safeguards;
        # only force-off when the prompt explicitly asks for "no website".
        if is_no_website or plan.filters.website_requirement == "no_website":
            plan.enrichment.enabled = False
            plan.enrichment.extract_emails = False
            plan.enrichment.extract_socials = False
            plan.enrichment.detect_cms = False
            plan.enrichment.audit_seo = False
            plan.website_intelligence = WebsiteIntelligencePlan()

        # Rating & Reviews filters extraction & strict enforcement
        r_min, r_max = extract_rating_range(user_prompt)
        if r_min is not None:
            plan.filters.min_rating = r_min
        if r_max is not None:
            plan.filters.max_rating = r_max

        rev_min, rev_max = extract_review_range(user_prompt)
        if rev_min is not None:
            plan.filters.min_reviews = rev_min
        if rev_max is not None:
            plan.filters.max_reviews = rev_max

    # Save generated plan to output/plans/
    if save_to_disk:
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = PLANS_DIR / f"plan_{timestamp}.json"
        with open(filename, "w", encoding="utf-8") as f:
            f.write(plan.model_dump_json(indent=2))
        print(f"[Success] Action plan saved to: {filename}")

    return plan
