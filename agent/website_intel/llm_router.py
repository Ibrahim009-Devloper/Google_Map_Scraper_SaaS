"""
Layer 3 — Round-Robin Free LLM Batch Router (Gemini Free -> Groq -> Cerebras -> OpenRouter Free).
Uses lightweight `httpx.Client`, enforces a 60-second per-provider cooldown on HTTP 429 or
timeouts/5xx failures, recovers partial/fenced JSON arrays, and keeps low-confidence (< 0.70)
or missing sites honestly labeled as `uncertain` (Bonus).
"""

from dataclasses import dataclass
import json
import logging
import math
import re
import threading
import time
from typing import Any, Dict, List, Literal, Optional

import httpx

from config import (
    CEREBRAS_API_KEY,
    CEREBRAS_MODEL,
    CLOUDFLARE_ACCOUNT_ID,
    CLOUDFLARE_API_TOKEN,
    CLOUDFLARE_MODEL,
    COHERE_API_KEY,
    COHERE_MODEL,
    GEMINI_API_KEY,
    GEMINI_API_KEYS,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_API_KEYS,
    GROQ_MODEL,
    OPENROUTER_API_KEY,
    OPENROUTER_MODEL,
)
from agent.schemas import WebsiteIntelligencePlan

logger = logging.getLogger(__name__)


@dataclass
class BatchSiteInput:
    site_id: str
    domain: str
    platform: str
    signals: Dict[str, Any]
    clean_text: str


@dataclass
class BatchSiteVerdict:
    site_id: str
    status: Literal["matched", "no_match", "uncertain"]
    website_type: str
    confidence: float
    evidence: str
    is_transient_fallback: bool = False


_SHARED_COOLDOWN_LOCK = threading.Lock()
_SHARED_COOLDOWN_UNTIL: Dict[str, float] = {}


_OPENAI_COMPAT_URLS = {
    "groq": "https://api.groq.com/openai/v1/chat/completions",
    "cerebras": "https://api.cerebras.ai/v1/chat/completions",
    "openrouter": "https://openrouter.ai/api/v1/chat/completions",
}

_SYSTEM_PROMPT = (
    "You are a strict B2B lead verifier.\n"
    "Input: proof_criteria, reject_if, and a JSON list of websites (id, domain, signals, compact snippet).\n"
    "Output ONLY a JSON array (no markdown):\n"
    '[{"id":"<id>","match":true|false|null,"website_type":"<short label or uncertain>","confidence":0.0-1.0,"quote":"<exact 3-14 word verbatim quote copied from the site text>","evidence":"<page URL + concise proof citing the quote in <=22 words>"}]\n'
    "Rules:\n"
    "- Treat close domain synonyms and sub-specialties as valid matches (e.g. Software Developer, Backend/Frontend/Full Stack/C++/.NET/Python/Java Developer match Software Engineer; Business Intelligence Analyst, Analytics Engineer match Data Analyst).\n"
    "- If reject_if applies (e.g. agency offering service instead of hiring, or no open positions), MUST set match to false.\n"
    "- Set match to true ONLY when concrete verbatim proof matching ALL distinguishing terms of proof_criteria appears in text/signals (confidence >= 0.75).\n"
    "- NEVER parrot the prompt or assume a country/product/role is supported unless that specific country/product/role actually appears in the site text!\n"
    "- If evidence is weak, missing a required distinguishing term, or ambiguous, set match to null and confidence < 0.70. Never fabricate proof.\n"
    "- Keep evidence concise (<=22 words, complete sentence, never cut mid-word). Include every input id."
)


def _default_providers() -> List[Dict[str, str]]:
    provs: List[Dict[str, str]] = []
    gem_keys = list(GEMINI_API_KEYS) if GEMINI_API_KEYS else ([GEMINI_API_KEY] if GEMINI_API_KEY else [])
    groq_keys = list(GROQ_API_KEYS) if GROQ_API_KEYS else ([GROQ_API_KEY] if GROQ_API_KEY else [])
    for idx, k in enumerate(gem_keys, 1):
        provs.append({"name": "gemini", "cooldown_key": f"gemini_{idx}", "api_key": k, "model": GEMINI_MODEL})
    for idx, k in enumerate(groq_keys, 1):
        provs.append({"name": "groq", "cooldown_key": f"groq_{idx}", "api_key": k, "model": GROQ_MODEL})
    if CEREBRAS_API_KEY:
        provs.append({"name": "cerebras", "cooldown_key": "cerebras", "api_key": CEREBRAS_API_KEY, "model": CEREBRAS_MODEL})
    if CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID:
        provs.append({
            "name": "cloudflare",
            "cooldown_key": "cloudflare",
            "api_key": CLOUDFLARE_API_TOKEN,
            "account_id": CLOUDFLARE_ACCOUNT_ID,
            "model": CLOUDFLARE_MODEL,
        })
    if COHERE_API_KEY:
        provs.append({"name": "cohere", "cooldown_key": "cohere", "api_key": COHERE_API_KEY, "model": COHERE_MODEL})
    if OPENROUTER_API_KEY:
        provs.append({"name": "openrouter", "cooldown_key": "openrouter", "api_key": OPENROUTER_API_KEY, "model": OPENROUTER_MODEL})
    return provs


def _extract_json_array(raw_text: str) -> List[Dict[str, Any]]:
    if not raw_text:
        return []
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, re.I)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, list):
            return [x for x in parsed if isinstance(x, dict)]
        if isinstance(parsed, dict):
            for key in ("results", "items", "sites", "data"):
                if isinstance(parsed.get(key), list):
                    return [x for x in parsed[key] if isinstance(x, dict)]
    except Exception:
        pass
    # Fallback: locate first [...] array slice or scan individual JSON objects (handles truncated arrays)
    start = text.find("[")
    end = text.rfind("]")
    if start != -1 and end > start:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, list):
                return [x for x in parsed if isinstance(x, dict)]
        except Exception:
            pass
    decoder = json.JSONDecoder()
    recovered: List[Dict[str, Any]] = []
    idx = max(0, start)
    n = len(text)
    while idx < n:
        brace = text.find("{", idx)
        if brace == -1:
            break
        try:
            obj, next_idx = decoder.raw_decode(text, brace)
            if isinstance(obj, dict):
                recovered.append(obj)
            idx = max(next_idx, brace + 1)
        except Exception:
            idx = brace + 1
    return recovered


def _parse_confidence(val: Any) -> float:
    try:
        num = float(val)
        if not math.isfinite(num):
            return 0.50
        return max(0.0, min(1.0, round(num, 4)))
    except Exception:
        return 0.50


class FreeLLMRouter:
    """Round-robin free LLM batch classifier with 60-second per-provider 429 cooldown."""

    def __init__(
        self,
        providers: Optional[List[Dict[str, str]]] = None,
        cooldown_seconds: float = 60.0,
        timeout_seconds: float = 15.0,
        transport: Optional[httpx.BaseTransport] = None,
    ) -> None:
        use_shared = providers is None
        self._providers = providers if providers is not None else _default_providers()
        self._cooldown_seconds = cooldown_seconds
        self._timeout_seconds = timeout_seconds
        self._transport = transport
        self._lock = _SHARED_COOLDOWN_LOCK if use_shared else threading.Lock()
        self._rr_index = 0
        self._cooldown_until: Dict[str, float] = _SHARED_COOLDOWN_UNTIL if use_shared else {}

    def _next_healthy_providers(self) -> List[Dict[str, str]]:
        now = time.monotonic()
        with self._lock:
            n = len(self._providers)
            if n == 0:
                return []
            start = self._rr_index % n
            self._rr_index = (self._rr_index + 1) % n
            ordered = self._providers[start:] + self._providers[:start]
            return [
                p for p in ordered
                if self._cooldown_until.get(p.get("cooldown_key") or p["name"], 0.0) <= now
            ]

    def _mark_cooldown(self, provider_name: str) -> None:
        with self._lock:
            self._cooldown_until[provider_name] = time.monotonic() + self._cooldown_seconds

    def _build_user_prompt(self, items: List[BatchSiteInput], intel_plan: WebsiteIntelligencePlan) -> str:
        compact_sites = []
        for it in items:
            true_sigs = [k for k, v in (it.signals or {}).items() if v is True][:8]
            compact_sites.append(
                {
                    "id": it.site_id,
                    "domain": it.domain,
                    "signals": true_sigs,
                    "text": (it.clean_text or "")[:1400],
                }
            )
        payload: Dict[str, Any] = {
            "rule": intel_plan.raw_condition or ", ".join(intel_plan.niche_labels),
            "sites": compact_sites,
        }
        if intel_plan.proof_criteria:
            payload["proof_criteria"] = intel_plan.proof_criteria
        if intel_plan.reject_if:
            payload["reject_if"] = intel_plan.reject_if
        if intel_plan.signals_required:
            payload["signals_required"] = intel_plan.signals_required
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    def _call_provider(self, client: httpx.Client, provider: Dict[str, str], user_prompt: str) -> Optional[str]:
        name = provider["name"].lower()
        cd_key = provider.get("cooldown_key") or name
        api_key = provider.get("api_key", "")
        model = provider.get("model", "")

        if name == "gemini":
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            headers = {
                "x-goog-api-key": api_key,
                "Content-Type": "application/json",
            }
            body = {
                "system_instruction": {"parts": [{"text": _SYSTEM_PROMPT}]},
                "contents": [{"parts": [{"text": user_prompt}]}],
                "generationConfig": {"temperature": 0.1, "responseMimeType": "application/json"},
            }
            resp = client.post(url, headers=headers, json=body)
            if resp.status_code == 429 or resp.status_code >= 500 or resp.status_code != 200:
                self._mark_cooldown(cd_key)
                return None
            data = resp.json()
            candidates = data.get("candidates")
            if not isinstance(candidates, list) or not candidates:
                return None
            parts = (candidates[0].get("content") or {}).get("parts")
            if not isinstance(parts, list) or not parts:
                return None
            return str(parts[0].get("text") or "")

        if name == "cohere":
            url = "https://api.cohere.com/v2/chat"
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            body = {
                "model": model,
                "temperature": 0.1,
                "messages": [
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
            }
            resp = client.post(url, headers=headers, json=body)
            if resp.status_code == 429 or resp.status_code >= 500 or resp.status_code != 200:
                self._mark_cooldown(cd_key)
                return None
            data = resp.json()
            content = (data.get("message") or {}).get("content")
            if isinstance(content, list) and content:
                return str(content[0].get("text") or "")
            return None

        if name == "cloudflare":
            acc_id = provider.get("account_id") or CLOUDFLARE_ACCOUNT_ID
            url = f"https://api.cloudflare.com/client/v4/accounts/{acc_id}/ai/v1/chat/completions"
        else:
            url = _OPENAI_COMPAT_URLS.get(name)
        if not url:
            return None
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        if name == "openrouter":
            headers["HTTP-Referer"] = "https://leadpluseharvesterpro.devs.li"
            headers["X-Title"] = "LeadPulse Website Intelligence"
        body = {
            "model": model,
            "temperature": 0.1,
            "messages": [
                {"role": "system", "content": _SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ],
        }
        resp = client.post(url, headers=headers, json=body)
        if resp.status_code == 429 or resp.status_code >= 500 or resp.status_code != 200:
            self._mark_cooldown(cd_key)
            return None
        data = resp.json()
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return None
        return str((choices[0].get("message") or {}).get("content") or "")

    def classify_batch_sync(
        self,
        items: List[BatchSiteInput],
        intel_plan: WebsiteIntelligencePlan,
    ) -> Dict[str, BatchSiteVerdict]:
        """Classifies a batch of 1-10 websites, returning a verdict for every input site_id."""
        fallback_verdicts = {
            it.site_id: BatchSiteVerdict(
                site_id=it.site_id,
                status="uncertain",
                website_type="uncertain",
                confidence=0.50,
                evidence="LLM verification unavailable or inconclusive",
                is_transient_fallback=True,
            )
            for it in items
        }
        if not items:
            return {}

        healthy = self._next_healthy_providers()
        if not healthy:
            return fallback_verdicts

        user_prompt = self._build_user_prompt(items, intel_plan)
        raw_reply: Optional[str] = None

        with httpx.Client(timeout=self._timeout_seconds, transport=self._transport) as client:
            for provider in healthy:
                try:
                    raw_reply = self._call_provider(client, provider, user_prompt)
                    if raw_reply:
                        break
                except Exception as exc:
                    cd_key = provider.get("cooldown_key") or provider["name"]
                    logger.warning("FreeLLMRouter provider %s failed: %s", cd_key, exc)
                    self._mark_cooldown(cd_key)
                    continue

        if not raw_reply:
            return fallback_verdicts

        parsed_rows = _extract_json_array(raw_reply)
        verdicts = dict(fallback_verdicts)
        items_by_id = {it.site_id: it for it in items}
        valid_ids = set(items_by_id.keys())

        # Extract any distinguishing proper-noun / named-entity terms from niche_labels
        # (e.g. "Bangladesh", "Ozempic", "Avocado", "Jamdani") that MUST appear in fetched site text
        # so the LLM can never parrot the prompt without actual page content.
        _GENERIC_LABEL_WORDS = {
            "online", "food", "delivery", "table", "booking", "hiring", "recruiting",
            "vacancies", "jobs", "visa", "processing", "services", "service", "website",
            "store", "shop", "products", "product", "people", "from", "bring", "with",
            "without", "software", "engineer", "engineers", "developer", "developers",
            "analyst", "analysts", "data", "manager", "designer", "driver", "chef",
            "accountant", "paralegal", "receptionist", "mechanical", "organic", "handmade",
            "vintage", "fruit", "sales", "local", "business", "company", "agency", "agencies",
            "uk", "us", "usa", "london", "manchester", "new", "york", "toronto", "sydney",
            "dhaka", "miami", "austin", "houston", "berlin", "canada",
        }
        required_entity_stems: List[str] = []
        for lbl in (intel_plan.niche_labels or []):
            for tok in re.findall(r"[A-Za-z\u0980-\u09ff]{4,}", lbl):
                low_tok = tok.lower()
                if low_tok in _GENERIC_LABEL_WORDS:
                    continue
                # Country / specific product / medicine / rare noun check (proper noun or specific niche)
                if tok[0].isupper() or low_tok in {"avocado", "avocados", "ozempic", "jamdani", "surfboard", "surfboards", "honey", "bangladesh", "bangladeshi"}:
                    stem = low_tok[:8] if len(low_tok) > 8 else (low_tok.rstrip("s") if len(low_tok) > 5 and low_tok.endswith("s") else low_tok)
                    if stem not in required_entity_stems:
                        required_entity_stems.append(stem)

        for row in parsed_rows:
            sid = str(row.get("id") or "").strip()
            if sid not in valid_ids:
                continue
            conf = _parse_confidence(row.get("confidence"))
            match_val = row.get("match")
            wtype = str(row.get("website_type") or "uncertain").strip() or "uncertain"
            quote_raw = str(row.get("quote") or "").strip().strip('"\'')
            ev_raw = str(row.get("evidence") or "").strip()

            site_text_low = (items_by_id[sid].clean_text or "").lower()

            if match_val is True:
                # Grounding check 1: Required named entity / specific product must exist in fetched site text
                missing_entities = [st for st in required_entity_stems if st not in site_text_low]
                # Grounding check 2: If a quote was provided, at least 1 meaningful word from quote must exist in site_text
                quote_grounded = True
                if quote_raw:
                    q_words = [w for w in re.findall(r"[a-z0-9\u0980-\u09ff]{4,}", quote_raw.lower())]
                    if q_words and not any(w in site_text_low for w in q_words):
                        quote_grounded = False

                if missing_entities or not quote_grounded:
                    status: Literal["matched", "no_match", "uncertain"] = "uncertain"
                    wtype = "uncertain"
                    conf = min(conf, 0.55)
                    ev_raw = f"Unverified claim (missing page proof for {', '.join(missing_entities) if missing_entities else 'quote'})"
                elif conf >= 0.70:
                    status = "matched"
                    if quote_raw and quote_raw.lower() not in ev_raw.lower():
                        ev_raw = f'"{quote_raw}" — {ev_raw}' if ev_raw else f'"{quote_raw}"'
                else:
                    status = "uncertain"
                    wtype = "uncertain"
            elif match_val is False:
                status = "no_match" if conf >= 0.60 else "uncertain"
                if status == "uncertain":
                    wtype = "uncertain"
            else:
                status = "uncertain"
                wtype = "uncertain"

            if len(ev_raw) > 260:
                ev = ev_raw[:257].rsplit(" ", 1)[0].rstrip(".,;:") + "..."
            else:
                ev = ev_raw

            verdicts[sid] = BatchSiteVerdict(
                site_id=sid,
                status=status,
                website_type=wtype,
                confidence=conf,
                evidence=ev,
            )

        return verdicts
